"""步驟 B：重建半局、計算剩餘得分與 24 格 RE。

觀察值定義：每個「真實打席起點」為一筆觀察。
- 排除：突破僵局占位、純換人、事件只含 SUB 的紀錄
- 保留：被跑壘出局中斷的打席起點（baserunning_inning_end）

剩餘得分 R_i = F(半局最終得分) − S_i(打席開始前進攻方得分)
半局最終得分：優先用「下一個半局第一個真實打席」的打席前比分；全場最後半局才用最後一筆 end 比分。
RE 只納入完整半局（打滿三出局）且 R_i ≥ 0 的觀察。

輸出：re_observations.csv、re_table.csv、re_by_season.csv、re_summary.json
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import BASES_LABEL, PROCESSED_DIR, atomic_write_csv, atomic_write_json  # noqa: E402

LOW_SAMPLE = 100  # 樣本少於此值時提醒


def select_real_pa(pa: pd.DataFrame) -> pd.DataFrame:
    keep = pa["record_type"].isin(["plate_appearance", "baserunning_inning_end", "game_ended_mid_pa"])
    keep &= pa["n_non_sub_events"] > 0
    return pa[keep].copy()


def build_observations(pa: pd.DataFrame) -> pd.DataFrame:
    obs = select_real_pa(pa)
    obs = obs.sort_values(["game_id", "inning", "team_side", "pa_index"], key=None, kind="stable")
    # 比賽內的時間順序：每局先客(上半)後主(下半)
    obs["half_order"] = obs["inning"] * 2 + (obs["team_side"] == "home").astype(int)
    obs = obs.sort_values(["game_id", "half_order", "pa_index"], kind="stable").reset_index(drop=True)

    is_away = obs["team_side"] == "away"
    obs["bat_score"] = np.where(is_away, obs["away_score"], obs["home_score"])
    obs["fld_score"] = np.where(is_away, obs["home_score"], obs["away_score"])
    obs["bat_end_score"] = np.where(is_away, obs["end_away_score"], obs["end_home_score"])
    obs["score_diff"] = obs["bat_score"] - obs["fld_score"]  # 進攻方角度，負值代表落後
    obs["half_id"] = obs["game_id"] + "|" + obs["half_order"].astype(str)

    # 每個半局的第一筆與最後一筆
    g = obs.groupby("half_id", sort=False)
    first = g.head(1).set_index("half_id")
    last = g.tail(1).set_index("half_id")
    halves = pd.DataFrame(
        {
            "game_id": first["game_id"],
            "half_order": first["half_order"],
            "team_side": first["team_side"],
            "last_end_outs": last["end_outs"],
            "last_end_bat": last["bat_end_score"],
            "last_record_type": last["record_type"],
        }
    )
    # 下一個半局第一筆的打席前比分
    first_scores = first[["game_id", "half_order", "away_score", "home_score"]].reset_index()
    first_scores = first_scores.sort_values(["game_id", "half_order"])
    first_scores["next_away"] = first_scores.groupby("game_id")["away_score"].shift(-1)
    first_scores["next_home"] = first_scores.groupby("game_id")["home_score"].shift(-1)
    first_scores = first_scores.set_index("half_id")
    halves["next_bat_start"] = np.where(
        halves["team_side"] == "away", first_scores["next_away"], first_scores["next_home"]
    )
    halves["final_score"] = halves["next_bat_start"].fillna(halves["last_end_bat"])
    halves["final_source"] = np.where(halves["next_bat_start"].notna(), "next_half_start", "last_end_score")
    # 完整半局：最後一筆紀錄打完後出局數為 3
    halves["complete"] = (halves["last_end_outs"] == 3) & (halves["last_record_type"] != "game_ended_mid_pa")

    obs = obs.join(halves[["final_score", "final_source", "complete"]], on="half_id")
    obs["runs_remaining"] = obs["final_score"] - obs["bat_score"]

    # 下一個真實打席的狀態（同半局）
    obs["next_outs"] = g["outs"].shift(-1)
    obs["next_bases"] = g["bases"].shift(-1)
    next_bat_start = g["bat_score"].shift(-1)
    obs["next_is_half_end"] = obs["next_outs"].isna()
    obs["runs_after"] = np.where(obs["next_is_half_end"], 0, obs["final_score"] - next_bat_start)
    obs["runs_on_play"] = obs["runs_remaining"] - obs["runs_after"]
    obs["valid_for_re"] = obs["complete"] & (obs["runs_remaining"] >= 0)
    obs["next_state"] = np.where(
        obs["next_is_half_end"],
        "half_end",
        obs["next_outs"].fillna(-1).astype(int).astype(str) + "-" + obs["next_bases"].fillna(-1).astype(int).astype(str),
    )
    return obs


def _agg(df: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    t = (
        df.groupby(keys)["runs_remaining"]
        .agg(n="count", runs_sum="sum", RE="mean", sd="std")
        .reset_index()
    )
    t["se"] = t["sd"] / np.sqrt(t["n"])
    t["low_sample"] = t["n"] < LOW_SAMPLE
    return t


def compute_re_table(obs: pd.DataFrame) -> pd.DataFrame:
    valid = obs[obs["valid_for_re"]]
    t = _agg(valid, ["outs", "bases"])
    t["state"] = t.apply(lambda r: f"{int(r.outs)} 出局・{BASES_LABEL[int(r.bases)]}", axis=1)
    return t.sort_values(["bases", "outs"]).reset_index(drop=True)


def build_by_season_table(obs: pd.DataFrame) -> pd.DataFrame:
    valid = obs[obs["valid_for_re"]]
    return _agg(valid, ["season", "outs", "bases"]).sort_values(["season", "bases", "outs"]).reset_index(drop=True)


def build_source_reference(obs: pd.DataFrame, days: int = 90, min_n: int = 20) -> pd.DataFrame:
    """取資料最後 N 天的來源 RE 欄位平均，作為可追溯參考值（時間窗與本專案不同）。"""
    df = obs.copy()
    df["src_RE"] = pd.to_numeric(df["src_RE"], errors="coerce")
    df["dt"] = pd.to_datetime(df["date"], errors="coerce")
    cutoff = df["dt"].max() - pd.Timedelta(days=days)
    recent = df[(df["dt"] >= cutoff) & df["src_RE"].notna()]
    ref = recent.groupby(["outs", "bases"])["src_RE"].agg(src_n="count", src_RE="mean").reset_index()
    return ref[ref["src_n"] >= min_n]


def source_comparison(re_table: pd.DataFrame, obs: pd.DataFrame) -> dict:
    ref = build_source_reference(obs)
    m = re_table.merge(ref, on=["outs", "bases"], how="inner")
    m["diff"] = m["RE"] - m["src_RE"]
    m["ratio"] = m["RE"] / m["src_RE"]
    weighted = float((m["RE"] * m["n"]).sum() / (m["src_RE"] * m["n"]).sum())
    by_season = {}
    valid = obs[obs["valid_for_re"]].copy()
    valid["src_RE"] = pd.to_numeric(valid["src_RE"], errors="coerce")
    for s, sub in valid.groupby("season"):
        t = _agg(sub, ["outs", "bases"]).merge(ref, on=["outs", "bases"])
        by_season[int(s)] = float((t["RE"] * t["n"]).sum() / (t["src_RE"] * t["n"]).sum())
    return {
        "cells": m[["outs", "bases", "n", "RE", "src_RE", "src_n", "diff", "ratio"]].round(4).to_dict(orient="records"),
        "all_lower": bool((m["diff"] < 0).all()),
        "mean_diff": round(float(m["diff"].mean()), 4),
        "min_diff": round(float(m["diff"].min()), 4),
        "max_diff": round(float(m["diff"].max()), 4),
        "weighted_ratio": round(weighted, 4),
        "cells_ratio_085_095": int(m["ratio"].between(0.85, 0.95).sum()),
        "by_season_ratio": {k: round(v, 4) for k, v in by_season.items()},
    }


def extra_innings_sensitivity(obs: pd.DataFrame) -> dict:
    base = compute_re_table(obs).set_index(["outs", "bases"])["RE"]
    no_extra = compute_re_table(obs[obs["inning"] <= 9]).set_index(["outs", "bases"])["RE"]
    d = (base - no_extra).abs()
    return {"max_abs_change": round(float(d.max()), 4), "mean_abs_change": round(float(d.mean()), 4)}


def summarize(pa: pd.DataFrame, obs: pd.DataFrame, re_table: pd.DataFrame) -> dict:
    halves = obs.drop_duplicates("half_id")
    valid = obs[obs["valid_for_re"]]
    return {
        "n_rows_total": int(len(pa)),
        "n_tiebreak_placeholder": int((pa.record_type == "tiebreak_runner_placeholder").sum()),
        "n_substitution_only": int((pa.record_type == "substitution_only").sum()),
        "n_sub_events_only_pa": int(((pa.record_type == "plate_appearance") & (pa.n_non_sub_events == 0)).sum()),
        "n_raw_observations": int(len(obs)),
        "n_half_innings": int(len(halves)),
        "n_incomplete_half_innings": int((~halves["complete"]).sum()),
        "n_obs_in_incomplete": int((~obs["complete"]).sum()),
        "n_negative_remaining": int((obs["complete"] & (obs["runs_remaining"] < 0)).sum()),
        "n_valid_observations": int(len(valid)),
        "n_baserunning_end_kept": int((valid.record_type == "baserunning_inning_end").sum()),
        "min_cell_n": int(re_table["n"].min()),
        "extra_innings_sensitivity": extra_innings_sensitivity(obs),
        "source_comparison": source_comparison(re_table, obs),
    }


def write_outputs(out_dir: Path, obs, re_table, by_season, summary) -> None:
    cols = [
        "game_id", "season", "date", "half_id", "team_side", "batting_team", "pa_index", "inning",
        "outs", "bases", "bat_score", "fld_score", "score_diff", "batter", "pitcher", "result",
        "record_type", "pitch_codes", "has_bunt_code", "n_sb", "n_cs", "n_cs_e", "n_po",
        "end_outs", "end_bases", "final_score", "final_source", "complete", "runs_remaining",
        "runs_on_play", "runs_after", "next_outs", "next_bases", "next_state", "next_is_half_end",
        "valid_for_re", "src_RE",
    ]
    atomic_write_csv(out_dir / "re_observations.csv", obs[cols])
    atomic_write_csv(out_dir / "re_table.csv", re_table.round(4))
    atomic_write_csv(out_dir / "re_by_season.csv", by_season.round(4))
    atomic_write_json(out_dir / "re_summary.json", summary)


def run(processed: Path = PROCESSED_DIR) -> dict:
    pa = pd.read_csv(processed / "plate_appearances_all.csv", keep_default_na=False, na_values=[""])
    pa["result"] = pa["result"].fillna("")
    pa["quality_flags"] = pa["quality_flags"].fillna("")
    obs = build_observations(pa)
    re_table = compute_re_table(obs)
    by_season = build_by_season_table(obs)
    summary = summarize(pa, obs, re_table)
    write_outputs(processed, obs, re_table, by_season, summary)
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description="計算 24 格 RE")
    ap.add_argument("--processed-dir", type=Path, default=PROCESSED_DIR)
    args = ap.parse_args(argv)
    s = run(args.processed_dir)
    for k, v in s.items():
        if k != "source_comparison":
            print(f"{k:32s} {v}")
    sc = s["source_comparison"]
    print("來源 RE 對照：加權比值", sc["weighted_ratio"], "各季", sc["by_season_ratio"])


if __name__ == "__main__":
    main()
