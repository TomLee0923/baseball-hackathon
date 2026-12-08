"""H8 勝率模型驗證：以「比賽」為單位做 5 折交叉驗證，與常數基準、來源 homeWE 比較。

輸出 data/processed/wp_summary.json：
  - 樣本範圍與排除條件
  - 各方法的 Brier 分數與對數損失（越低越好），整體與分局段
  - 模型 vs homeWE 的 Brier 差，以比賽為單位 bootstrap 95% 區間
  - 校準表（預測勝率分組 vs 實際結果）
  - 幾個常見局面的模型值 vs 實際比例（樣本 ≥ 50）

目標值 y：主隊勝 = 1、和局 = 0.5、客隊勝 = 0；模型預測值 = P(主勝) + 0.5 × P(和)。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PROCESSED_DIR, atomic_write_json, state_label  # noqa: E402
import win_prob as wp  # noqa: E402

N_FOLDS = 5
N_BOOT = 1000
SEED = 20261207
EPS = 1e-4


def load_rows(processed: Path = PROCESSED_DIR) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    obs = pd.read_csv(processed / "re_observations.csv", keep_default_na=False, na_values=[""], low_memory=False)
    obs["valid_for_re"] = obs["valid_for_re"].astype(str).str.lower().eq("true")
    games = pd.read_csv(processed / "games.csv")
    pa = pd.read_csv(processed / "plate_appearances_all.csv", usecols=["game_id", "team_side", "pa_index", "src_homeWE"], low_memory=False)

    short = games[games["innings"] < 9]
    games = games[games["innings"] >= 9].copy()
    games["y"] = np.where(games["home_runs"] > games["away_runs"], 1.0, np.where(games["home_runs"] < games["away_runs"], 0.0, 0.5))

    rows = obs[obs["record_type"] == "plate_appearance"].merge(games[["game_id", "y"]], on="game_id")
    rows = rows.merge(pa, on=["game_id", "team_side", "pa_index"], how="left")
    rows["half"] = np.where(rows["team_side"] == "away", wp.TOP, wp.BOTTOM)
    rows["d_home"] = np.where(rows["team_side"] == "away", -rows["score_diff"], rows["score_diff"]).astype(int)
    scope = {
        "n_games": int(len(games)),
        "n_rows": int(len(rows)),
        "excluded_short_games": short[["game_id", "innings", "away_runs", "home_runs"]].to_dict("records"),
        "outcomes": {"home_win": int((games["y"] == 1).sum()), "away_win": int((games["y"] == 0).sum()), "tie": int((games["y"] == 0.5).sum())},
        "target": "主隊勝 = 1、和局 = 0.5、客隊勝 = 0；預測值 = P(主勝) + 0.5 × P(和)",
        "excluded_reason": "因雨提前結束（不足 9 局）的比賽不符合模型的完整比賽假設，不列入評估",
    }
    return rows, obs, scope


def predict(rows: pd.DataFrame, dists: dict, by_side: bool = True) -> pd.DataFrame:
    """對每一列預測 (P主勝, P和)，依賽季套用當年的延長賽規則。"""
    out_w = np.empty(len(rows))
    out_t = np.empty(len(rows))
    models = {}
    keys = rows[["season", "inning", "half", "outs", "bases", "d_home"]].astype(int).itertuples(index=False, name=None)
    cache: dict = {}
    for k, key in enumerate(keys):
        if key not in cache:
            season, inning, half, outs, bases, d = key
            r = wp.rules_for(season)
            if r not in models:
                models[r] = wp.WinProbModel(dists, r, by_side=by_side)
            cache[key] = models[r].from_state(inning, half, outs, bases, d)
        out_w[k], out_t[k] = cache[key]
    return pd.DataFrame({"p_home": out_w, "p_tie": out_t}, index=rows.index)


def folds(game_ids: np.ndarray) -> dict:
    rng = np.random.default_rng(SEED)
    ids = np.array(sorted(set(game_ids)))
    rng.shuffle(ids)
    return {g: i % N_FOLDS for i, g in enumerate(ids)}


def cross_validate(rows: pd.DataFrame, obs: pd.DataFrame, by_side: bool = True) -> pd.DataFrame:
    fmap = folds(rows["game_id"].values)
    rows = rows.assign(fold=rows["game_id"].map(fmap))
    obs_fold = obs["game_id"].map(fmap)
    preds = []
    for f in range(N_FOLDS):
        train = obs[(obs_fold != f) & obs["valid_for_re"]]
        dists = wp.run_distributions(train)
        test = rows[rows["fold"] == f]
        preds.append(predict(test, dists, by_side))
        base = rows.loc[rows["fold"] != f].drop_duplicates("game_id")["y"].mean()
        rows.loc[rows["fold"] == f, "p_const"] = base
    p = pd.concat(preds)
    rows = rows.join(p)
    rows["p_model"] = rows["p_home"] + 0.5 * rows["p_tie"]
    rows["p_src"] = rows["src_homeWE"].clip(0, 1)
    return rows


def brier(p, y) -> float:
    return float(np.mean((p - y) ** 2))


def logloss(p, y) -> float:
    p = np.clip(p, EPS, 1 - EPS)
    return float(np.mean(-(y * np.log(p) + (1 - y) * np.log(1 - p))))


def metrics(df: pd.DataFrame) -> dict:
    out = {}
    for name, col in [("model", "p_model"), ("source_homeWE", "p_src"), ("constant", "p_const")]:
        d = df.dropna(subset=[col])
        out[name] = {"brier": round(brier(d[col], d["y"]), 5), "logloss": round(logloss(d[col], d["y"]), 5), "n": int(len(d))}
    return out


def phase(inning: int) -> str:
    return "1–3 局" if inning <= 3 else "4–6 局" if inning <= 6 else "7–9 局" if inning <= 9 else "延長賽"


def bootstrap_diff(df: pd.DataFrame) -> dict:
    """模型 − homeWE 的 Brier 差，以比賽為單位重抽。負值代表模型較準。"""
    d = df.dropna(subset=["p_src"])
    g = d.assign(se_m=(d["p_model"] - d["y"]) ** 2, se_s=(d["p_src"] - d["y"]) ** 2).groupby("game_id")[["se_m", "se_s"]].agg(["sum", "count"])
    sm, ss, n = g[("se_m", "sum")].values, g[("se_s", "sum")].values, g[("se_m", "count")].values
    rng = np.random.default_rng(SEED)
    idx = rng.integers(0, len(n), size=(N_BOOT, len(n)))
    diffs = (sm[idx].sum(1) - ss[idx].sum(1)) / n[idx].sum(1)
    point = (sm.sum() - ss.sum()) / n.sum()
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    return {"brier_diff": round(float(point), 5), "ci_low": round(float(lo), 5), "ci_high": round(float(hi), 5),
            "n_games": int(len(n)), "definition": "模型 Brier − homeWE Brier；負值代表模型較準；以比賽為單位 bootstrap 1,000 次"}


def calibration(df: pd.DataFrame, col: str = "p_model", bins: int = 10) -> list[dict]:
    edges = np.linspace(0, 1, bins + 1)
    cut = pd.cut(df[col], edges, include_lowest=True)
    out = []
    for iv, grp in df.groupby(cut, observed=True):
        out.append({"bin": f"{iv.left:.1f}–{iv.right:.1f}", "pred": round(float(grp[col].mean()), 4),
                    "obs": round(float(grp["y"].mean()), 4), "n": int(len(grp)), "n_games": int(grp["game_id"].nunique())})
    return out


SPOT_STATES = [
    # (局數, 上下半, 出局, 壘況, 攻擊方分差)
    (1, wp.TOP, 0, 0, 0), (5, wp.TOP, 0, 0, 0), (7, wp.TOP, 0, 0, -1), (7, wp.BOTTOM, 0, 0, -1),
    (8, wp.TOP, 0, 0, -1), (8, wp.BOTTOM, 0, 0, -1), (8, wp.BOTTOM, 0, 0, 1), (9, wp.TOP, 0, 0, 0),
    (9, wp.TOP, 0, 0, -1), (9, wp.BOTTOM, 0, 0, 0), (9, wp.BOTTOM, 0, 0, -1), (9, wp.BOTTOM, 0, 0, -2),
    (6, wp.TOP, 0, 0, 2), (6, wp.TOP, 0, 0, -2),
]


def spot_checks(df: pd.DataFrame, min_n: int = 50) -> list[dict]:
    out = []
    for inning, half, outs, bases, sd in SPOT_STATES:
        d_home = -sd if half == wp.TOP else sd
        g = df[(df["inning"] == inning) & (df["half"] == half) & (df["outs"] == outs) & (df["bases"] == bases) & (df["d_home"] == d_home)]
        g = g.drop_duplicates("game_id")
        if len(g) < min_n:
            continue
        y_bat = g["y"] if half == wp.BOTTOM else 1 - g["y"]
        pm = g["p_model"] if half == wp.BOTTOM else 1 - g["p_model"]
        ps = g["p_src"] if half == wp.BOTTOM else 1 - g["p_src"]
        k = y_bat.values
        se = float(np.sqrt(k.var(ddof=1) / len(k)))
        out.append({
            "label": f"{inning} 局{wp.HALF_LABEL[half]}・{state_label(outs, bases)}・攻擊方{'同分' if sd == 0 else ('領先' if sd > 0 else '落後') + f' {abs(sd)} 分'}",
            "n_games": int(len(g)), "observed": round(float(k.mean()), 4), "se": round(se, 4),
            "model": round(float(pm.mean()), 4), "source_homeWE": round(float(ps.mean()), 4),
        })
    return out


def logit(p):
    p = np.clip(p, EPS, 1 - EPS)
    return np.log(p / (1 - p))


def fit_logistic(z: np.ndarray, y: np.ndarray, iters: int = 25) -> tuple[float, float]:
    """y ≈ sigmoid(a·z + b)，以 IRLS 擬合（y 可為 0 / 0.5 / 1）。"""
    a, b = 1.0, 0.0
    X = np.column_stack([z, np.ones_like(z)])
    for _ in range(iters):
        p = 1 / (1 + np.exp(-(a * z + b)))
        w = np.clip(p * (1 - p), 1e-6, None)
        g = X.T @ (y - p)
        H = (X * w[:, None]).T @ X
        a, b = np.array([a, b]) + np.linalg.solve(H, g)
    return float(a), float(b)


def recalibration_check(cv: pd.DataFrame) -> dict:
    """在 logit 尺度做一次線性校準（每一折用其他折的預測擬合）。斜率 > 1 代表模型把領先方的勝率估得太保守。"""
    z = logit(cv["p_model"].values)
    out = np.empty(len(cv))
    params = []
    for f in range(N_FOLDS):
        tr, te = (cv["fold"] != f).values, (cv["fold"] == f).values
        a, b = fit_logistic(z[tr], cv["y"].values[tr])
        params.append((a, b))
        out[te] = 1 / (1 + np.exp(-(a * z[te] + b)))
    slopes = [p[0] for p in params]
    return {
        "slope_mean": round(float(np.mean(slopes)), 3), "slope_range": [round(min(slopes), 3), round(max(slopes), 3)],
        "brier_raw": round(brier(cv["p_model"], cv["y"]), 5), "brier_recalibrated": round(brier(out, cv["y"]), 5),
        "reading": "斜率大於 1：實際上領先的一方贏得比模型說的多。較可能的原因是領先的通常是較強的球隊（模型假設兩隊都是聯盟平均）；"
                   "校準後 Brier 只小幅改善，戰術判讀仍採未校準的模型值（代表「一支平均球隊」在此局面的勝率）。",
    }


def run(processed: Path = PROCESSED_DIR) -> dict:
    rows, obs, scope = load_rows(processed)
    cv = cross_validate(rows, obs, by_side=True)
    cv_pooled = cross_validate(rows, obs, by_side=False)
    cv["phase"] = cv["inning"].map(phase)
    by_phase = {ph: metrics(g) for ph, g in cv.groupby("phase")}

    # 全資料擬合的模型：和局機率檢查
    games = pd.read_csv(processed / "games.csv")
    ties_12 = int(((games["innings"] >= 12) & (games["home_runs"] == games["away_runs"])).sum())
    full = wp.run_distributions(obs[obs["valid_for_re"]])
    pre = []
    for season, n in rows.drop_duplicates("game_id").groupby("season").size().items():
        m = wp.WinProbModel(full, wp.rules_for(int(season)))
        pre.append(n * m.start(1, wp.TOP, 0)[1])
    summary = {
        "method": {
            "name": "半局得分分布＋動態規劃",
            "steps": [
                "以 24 格局面的「半局剩餘得分」分布為基礎（主客分開估計，向四季合併分布收縮，強度 200 筆）",
                "依比賽規則逐半局往後推算：第 9 局起上半結束主隊領先即結束、下半超前即再見、12 局同分為和局",
                "2024 年起第 10 局開始採突破僵局（無人出局、二壘有人）；2023 年無",
                "勝率當量 = P(勝) + 0.5 × P(和)",
            ],
            "assumptions": [
                "半局之間得分獨立，只看局面、局數、上下半局、分差",
                "不分球隊、投手、打者強弱；不含換投、守備調度等因素",
                "全聯盟四季合併的得分環境（2025、2026 年得分環境較低）",
            ],
            "current_rules": wp.CURRENT_RULES.describe(),
        },
        "scope": scope,
        "validation": {
            "design": f"以比賽為單位 {N_FOLDS} 折交叉驗證：每一折用其他 4 折比賽估計得分分布，預測這一折每個打席前的勝率",
            "overall": metrics(cv),
            "pooled_side_overall": metrics(cv_pooled)["model"],
            "by_phase": by_phase,
            "model_vs_source": bootstrap_diff(cv),
            "calibration": calibration(cv),
            "calibration_source": calibration(cv.dropna(subset=["p_src"]), "p_src"),
            "spot_checks": spot_checks(cv),
            "recalibration_check": recalibration_check(cv),
            "ties": {"observed": scope["outcomes"]["tie"], "observed_after_12": ties_12,
                     "expected_pregame": round(float(sum(pre)), 2),
                     "note": "期望值為賽前模型和局機率加總；實際和局中只有打滿 12 局的才符合模型定義，其餘為延長賽中途或第 9 局後因故結束"},
        },
    }
    atomic_write_json(processed / "wp_summary.json", summary)
    return summary


def main(argv=None) -> None:
    s = run()
    v = s["validation"]
    print("整體：", v["overall"])
    print("主客合併分布的模型：", v["pooled_side_overall"])
    print("模型 vs homeWE：", v["model_vs_source"])
    print("和局：", v["ties"])
    for c in v["calibration"]:
        print(c)
    for c in v["spot_checks"]:
        print(c)


if __name__ == "__main__":
    main()
