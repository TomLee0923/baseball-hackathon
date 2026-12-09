"""步驟 D：FastAPI 服務入口，同時提供網站前端。

啟動：python -m uvicorn main:app --app-dir src
網站：http://127.0.0.1:8000/        API 文件：http://127.0.0.1:8000/docs
"""
from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator

sys.path.insert(0, str(Path(__file__).resolve().parent))
import insights  # noqa: E402
import players  # noqa: E402
import scenario as sc  # noqa: E402
import tactics  # noqa: E402
import win_prob as wp  # noqa: E402
import wp_tactics  # noqa: E402
from common import FRONTEND_DIR, bases_code, state_label  # noqa: E402

app = FastAPI(
    title="戰術決策計算機 API",
    description="中職 2023–2026 例行賽 1,380 場｜得分期望值、情境分析與戰術比較。資料：Rebas 野球革命 Open Data（ODC-By）",
    version="1.0.0",
)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def revalidate_frontend(request, call_next):
    """網站頁面與 assets 每次都向伺服器確認版本（有 ETag，沒更新時只回 304），避免更新後還看到舊版。"""
    response = await call_next(request)
    if not request.url.path.startswith("/api"):
        response.headers.setdefault("Cache-Control", "no-cache")
    return response


class FilterInput(BaseModel):
    inning_min: int | None = Field(None, ge=1, le=20)
    inning_max: int | None = Field(None, ge=1, le=20)
    diff_min: int | None = Field(None, ge=-30, le=30, description="進攻方分差下限（負值代表落後）")
    diff_max: int | None = Field(None, ge=-30, le=30)
    seasons: list[int] = Field(default_factory=list)

    def to_filters(self) -> sc.Filters:
        return sc.Filters(self.inning_min, self.inning_max, self.diff_min, self.diff_max, self.seasons)


class ScenarioRequest(BaseModel):
    inning: int = Field(8, ge=1, le=20, description="局數（目前只用於描述與選用的條件篩選）")
    score_diff: int = Field(-1, ge=-30, le=30, description="我方得分 − 對手得分；負值代表落後")
    half: str = Field("top", pattern="^(top|bottom)$", description="top = 上半（我方是客隊）、bottom = 下半（我方是主隊）；勝率模型使用")
    tiebreak: bool = Field(True, description="是否採第 10 局起突破僵局（2024 年起規則）；勝率模型使用")
    outs: int = Field(0, ge=0, le=2)
    runner_on_first: bool = True
    runner_on_second: bool = False
    runner_on_third: bool = False
    filters: FilterInput | None = None
    player: str | None = Field(None, description="特化模式的選手代號（目前只有 chen_chenwei）；不填＝通用模式")
    role: str = Field("batter", pattern="^(batter|runner)$", description="特化模式：選手在打擊區（batter）或是盜壘的跑者（runner）")
    pitcher_hand: str = Field("any", pattern="^(any|R|L)$", description="特化模式（打者）：對右投 R、對左投 L、不指定 any")

    @model_validator(mode="after")
    def _check(self):
        f = self.filters
        if f and f.inning_min and f.inning_max and f.inning_min > f.inning_max:
            raise ValueError("inning_min 不可大於 inning_max")
        if f and f.diff_min is not None and f.diff_max is not None and f.diff_min > f.diff_max:
            raise ValueError("diff_min 不可大於 diff_max")
        if self.inning > 12:
            raise ValueError("中職例行賽最多 12 局")
        if self.player is not None and self.player not in players.PLAYER_IDS:
            raise ValueError(f"沒有這位選手：{self.player}")
        return self

    @property
    def half_code(self) -> int:
        return wp.TOP if self.half == "top" else wp.BOTTOM

    @property
    def bases(self) -> int:
        return bases_code(self.runner_on_first, self.runner_on_second, self.runner_on_third)


def context(req: ScenarioRequest) -> dict:
    diff = req.score_diff
    diff_txt = "同分" if diff == 0 else (f"領先 {diff} 分" if diff > 0 else f"落後 {-diff} 分")
    return {
        "inning": req.inning,
        "score_diff": diff,
        "description": f"第 {req.inning} 局{wp.HALF_LABEL[req.half_code]}・{diff_txt}・{state_label(req.outs, req.bases)}",
        "half": req.half,
        "used_in_calculation": False,
        "note": "局數與分差不參與 RE 主值計算（只用於勝率模型）；勾選「條件篩選」時另外用於描述性子集合。",
    }


def interpretation(res: dict) -> list[str]:
    re_ = res["run_expectancy"]
    lines = [
        f"在 {res['state']['label']} 時，歷史上這個半局從現在到結束平均還能得到約 {re_['mean']:.2f} 分（{re_['n']:,} 次樣本，標準誤 {re_['se']:.3f}）。",
        f"這不是「{re_['mean']:.0%} 機率得分」，也不是每次都會得到 {re_['mean']:.2f} 分。",
    ]
    if res["outcomes"]:
        top = res["outcomes"][0]
        lines.append(f"最常見的結果是「{top['category']}」，占 {top['pct']:.1%}（{top['n']:,} 筆）。")
    bc = res["bunt_comparison"]
    if bc["diff"] is not None:
        lines.append(
            f"有觸擊代碼的打席平均 {bc['with_bunt_code']['mean']:.3f} 分，其他打席 {bc['without_bunt_code']['mean']:.3f} 分，差 {bc['diff']:+.3f}"
            f"（約 {abs(bc['z']):.1f} 個標準誤）。這是歷史描述，含選擇偏誤，不是短打的因果效果。"
        )
    return lines


CAVEATS = [
    "RE 是半局平均得分，不是勝率；勝率請看「勝率」區塊（另一個模型，假設兩隊都是聯盟平均）。",
    "標準誤假設觀察互相獨立；同半局打席彼此相關，實際不確定性可能更大。",
    "觸擊代碼只代表記錄到觸擊動作，不代表戰術意圖或成功。",
    "資料為 2023–2026 中職例行賽，不含季後賽；跨年度賽制略有差異（2023 年延長賽沒有突破僵局）。",
    "四季合併計算；各季得分環境不同（例如 0 出局一壘有人：2024 年 0.854 分、2025 年 0.749 分、2026 年 0.760 分），近兩年得分可能比四季平均低。",
    "88 個沒打滿三出局的半局（幾乎都是 9 局後的再見比賽）不納入，主隊晚局得分機會可能被稍微低估。",
    "短打門檻只用兩種結果算：成功＝打者出局、跑者各進一壘；失敗＝多一個出局、壘況不變（一壘或一、二壘有人時，前導跑者被封殺、打者上一壘也是這個局面）。安打、失誤這類更好的結果算進成功，雙殺沒有另外算；歷史比例來自有觸擊代碼的打席，含界外觸擊後改打。",
]


@lru_cache(maxsize=24)
def _scenario_cached(outs: int, bases: int) -> dict:
    return sc.analyze(outs, bases)


@lru_cache(maxsize=24)
def _tactics_cached(outs: int, bases: int) -> dict:
    return tactics.compare(outs, bases)


# ---------- API ----------
APP_BUILD = "2026-12-09b"  # 部署確認用：改版時更新，/api/health 與頁尾會顯示


@app.get("/api/health", tags=["系統"])
def health():
    return {"status": "ok", "build": APP_BUILD}


@app.get("/api/meta", tags=["資料"], summary="資料範圍、對帳漏斗與計算口徑")
def api_meta():
    return insights.meta()


@app.get("/api/re-table", tags=["RE"], summary="24 格 RE 主表（含各季）")
def api_re_table():
    return insights.re_table()


@app.post("/api/scenario", tags=["情境"], summary="輸入比賽情境，回傳 RE、結果分布、狀態轉移與觸擊比較")
def api_scenario(req: ScenarioRequest):
    f = req.filters.to_filters() if req.filters else None
    res = dict(sc.analyze(req.outs, req.bases, f) if f and f.active else _scenario_cached(req.outs, req.bases))
    res["context"] = context(req)
    res["interpretation"] = interpretation(res)
    res["caveats"] = CAVEATS
    return res


@app.post("/api/tactics", tags=["戰術比較"], summary="正常打擊／短打／盜壘在同一局面下的比較")
def api_tactics(req: ScenarioRequest):
    f = req.filters.to_filters() if req.filters else None
    res = dict(tactics.compare(req.outs, req.bases, f) if f and f.active else _tactics_cached(req.outs, req.bases))
    res["context"] = context(req)
    return res


@lru_cache(maxsize=2048)
def _wp_cached(inning: int, half: int, outs: int, bases: int, diff: int, tiebreak: bool,
               player: str | None = None, role: str = "batter", hand: str = "any") -> dict:
    return wp_tactics.compare(inning, half, outs, bases, diff, tiebreak, player, role, hand)


@app.post("/api/win-prob", tags=["勝率"], summary="輸入局數、上下半局、分差與局面，回傳勝／和／敗機率與戰術的勝率損益兩平")
def api_win_prob(req: ScenarioRequest):
    if req.half_code == wp.BOTTOM and req.inning >= 9 and req.score_diff > 0:
        raise HTTPException(422, "第 9 局起下半局主隊已領先，比賽已經結束")
    res = dict(_wp_cached(req.inning, req.half_code, req.outs, req.bases, req.score_diff, req.tiebreak,
                          req.player, req.role, req.pitcher_hand if req.player else "any"))
    res["description"] = context(req)["description"]
    return res


@app.get("/api/wp-table", tags=["勝率"], summary="指定局面下，各局數 × 分差的攻擊方勝率")
def api_wp_table(half: str = Query("top", pattern="^(top|bottom)$"), outs: int = Query(0, ge=0, le=2),
                 bases: int = Query(0, ge=0, le=7), tiebreak: bool = True):
    return _wp_table_cached(half, outs, bases, tiebreak)


@lru_cache(maxsize=96)
def _wp_table_cached(half: str, outs: int, bases: int, tiebreak: bool) -> dict:
    return wp.wp_grid(wp.TOP if half == "top" else wp.BOTTOM, outs, bases, tiebreak=tiebreak)


@app.get("/api/wp-steal-grid", tags=["勝率"], summary="一壘有人盜二壘：晚局各比分的勝率損益兩平 vs RE 損益兩平")
def api_wp_steal_grid():
    return _steal_grid_cached()


@lru_cache(maxsize=1)
def _steal_grid_cached() -> dict:
    return wp_tactics.steal_breakeven_grid()


@app.get("/api/wp-validation", tags=["勝率"], summary="勝率模型的方法、交叉驗證、校準與和局檢查")
def api_wp_validation():
    return insights.wp_summary()


@app.get("/api/players", tags=["特化"], summary="特化模式可選的選手、用到的個人資料與回測")
def api_players():
    return _players_cached()


@lru_cache(maxsize=1)
def _players_cached() -> dict:
    out = players.public_profiles()
    for p in out["players"]:
        p["backtest"] = wp_tactics.player_backtest(p["id"])
    return out


@app.get("/api/breakeven", tags=["戰術比較"], summary="任意狀態轉移的損益兩平成功率")
def api_breakeven(
    outs: int = Query(..., ge=0, le=2), bases: int = Query(..., ge=0, le=7),
    success_outs: int = Query(..., ge=0, le=3), success_bases: int = Query(..., ge=0, le=7), success_runs: int = Query(0, ge=0, le=4),
    fail_outs: int = Query(..., ge=0, le=3), fail_bases: int = Query(..., ge=0, le=7),
):
    lk = sc.re_lookup_all()
    v0 = tactics.re_value(lk, outs, bases)
    vs = tactics.re_value(lk, success_outs, success_bases) + success_runs
    vf = tactics.re_value(lk, fail_outs, fail_bases)
    if vs == vf:
        raise HTTPException(422, "成功與失敗狀態價值相同，無法計算門檻")
    return {"V0": round(v0, 4), "V_success": round(vs, 4), "V_fail": round(vf, 4), "p_star": round((v0 - vf) / (vs - vf), 4)}


@app.get("/api/steals", tags=["盜壘"], summary="盜壘事件重建結果與損益兩平比較")
def api_steals():
    return insights.steals()


@app.get("/api/bunts", tags=["短打"], summary="24 格狀態的觸擊代碼組 vs 其他打席")
def api_bunts():
    return insights.bunt_overview()


@app.get("/api/quality", tags=["資料"], summary="資料品質、來源 RE 對照與假說登記表")
def api_quality():
    return insights.quality()


# 與初審提案相容的舊端點
@app.get("/re-table", include_in_schema=False)
def legacy_re_table():
    return api_re_table()


@app.post("/scenario", include_in_schema=False)
def legacy_scenario(req: ScenarioRequest):
    return api_scenario(req)


# ---------- 前端 ----------
if FRONTEND_DIR.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIR / "assets"), name="assets")

    @lru_cache(maxsize=1)
    def _index_html() -> str:
        """在 assets 網址後面加上內容雜湊，內容一改網址就變，瀏覽器不會沿用舊檔。"""
        import hashlib
        html = (FRONTEND_DIR / "index.html").read_text(encoding="utf-8")
        for name in ("summary.js", "app.js", "styles.css"):
            h = hashlib.sha1((FRONTEND_DIR / "assets" / name).read_bytes()).hexdigest()[:10]
            html = html.replace(f"assets/{name}", f"assets/{name}?v={h}")
        return html

    @app.get("/", include_in_schema=False)
    def index():
        return HTMLResponse(_index_html(), headers={"Cache-Control": "no-cache"})
