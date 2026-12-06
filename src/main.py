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
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator

sys.path.insert(0, str(Path(__file__).resolve().parent))
import insights  # noqa: E402
import scenario as sc  # noqa: E402
import tactics  # noqa: E402
from common import FRONTEND_DIR, bases_code, state_label  # noqa: E402

app = FastAPI(
    title="戰術決策計算機 API",
    description="中職 2023–2025 例行賽 1,020 場｜得分期望值、情境分析與戰術比較。資料：Rebas 野球革命 Open Data（ODC-By）",
    version="1.0.0",
)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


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
    outs: int = Field(0, ge=0, le=2)
    runner_on_first: bool = True
    runner_on_second: bool = False
    runner_on_third: bool = False
    filters: FilterInput | None = None

    @model_validator(mode="after")
    def _check(self):
        f = self.filters
        if f and f.inning_min and f.inning_max and f.inning_min > f.inning_max:
            raise ValueError("inning_min 不可大於 inning_max")
        if f and f.diff_min is not None and f.diff_max is not None and f.diff_min > f.diff_max:
            raise ValueError("diff_min 不可大於 diff_max")
        return self

    @property
    def bases(self) -> int:
        return bases_code(self.runner_on_first, self.runner_on_second, self.runner_on_third)


def context(req: ScenarioRequest) -> dict:
    diff = req.score_diff
    diff_txt = "同分" if diff == 0 else (f"領先 {diff} 分" if diff > 0 else f"落後 {-diff} 分")
    return {
        "inning": req.inning,
        "score_diff": diff,
        "description": f"第 {req.inning} 局・{diff_txt}・{state_label(req.outs, req.bases)}",
        "used_in_calculation": False,
        "note": "局數與分差不參與 RE 主值計算；勾選「條件篩選」時只用於描述性子集合。",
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
    "RE 是半局平均得分，不是勝率；勝率模型尚未建立。",
    "標準誤假設觀察互相獨立；同半局打席彼此相關，實際不確定性可能更大。",
    "觸擊代碼只代表記錄到觸擊動作，不代表戰術意圖或成功。",
    "資料為 2023–2025 中職例行賽，不含季後賽；跨年度賽制略有差異。",
]


@lru_cache(maxsize=24)
def _scenario_cached(outs: int, bases: int) -> dict:
    return sc.analyze(outs, bases)


@lru_cache(maxsize=24)
def _tactics_cached(outs: int, bases: int) -> dict:
    return tactics.compare(outs, bases)


# ---------- API ----------
@app.get("/api/health", tags=["系統"])
def health():
    return {"status": "ok"}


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

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(FRONTEND_DIR / "index.html")
