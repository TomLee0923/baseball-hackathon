"""彙整給網站用的總覽資料：對帳漏斗、資料品質、RE 表、短打總表、假說登記表。"""
from __future__ import annotations

import json
import sys
from functools import lru_cache
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import BASES_LABEL, PROCESSED_DIR, REPORT_DIR, state_label  # noqa: E402
from scenario import bunt_compare, read_observations  # noqa: E402


def _load(name: str, base: Path = PROCESSED_DIR):
    return json.loads((base / name).read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def import_summary() -> dict:
    return _load("summary.json", REPORT_DIR)


@lru_cache(maxsize=1)
def re_summary() -> dict:
    return _load("re_summary.json")


@lru_cache(maxsize=1)
def steal_summary() -> dict:
    return _load("steal_summary.json")


def meta() -> dict:
    imp, res = import_summary(), re_summary()
    return {
        "title": "戰術決策計算機",
        "source": "Rebas 野球革命 Open Data（ODC-By）",
        "source_url": "https://github.com/rebas-tw/rebas.tw-open-data",
        "scope": "中華職棒 2023–2026 例行賽",
        "n_games": imp["n_games"],
        "games_by_season": imp["games_by_season"],
        "game_outcomes": imp["game_outcomes"],
        "funnel": [
            {"label": "原始比賽檔", "value": imp["n_files"], "unit": "場"},
            {"label": "整理後總列數", "value": imp["n_rows"], "unit": "列"},
            {"label": "扣除突破僵局占位", "value": -res["n_tiebreak_placeholder"], "unit": "列"},
            {"label": "扣除純換人", "value": -res["n_substitution_only"], "unit": "列"},
            {"label": "扣除事件只含換人的打席", "value": -res["n_sub_events_only_pa"], "unit": "列"},
            {"label": "RE 原始觀察值", "value": res["n_raw_observations"], "unit": "筆"},
            {"label": f"排除 {res['n_incomplete_half_innings']} 個不完整半局", "value": -res["n_obs_in_incomplete"], "unit": "筆"},
            {"label": "RE 實際納入計算", "value": res["n_valid_observations"], "unit": "筆"},
        ],
        "n_half_innings": res["n_half_innings"],
        "n_incomplete_half_innings": res["n_incomplete_half_innings"],
        "n_valid_observations": res["n_valid_observations"],
        "min_cell_n": res["min_cell_n"],
        "bases_labels": BASES_LABEL,
        "state_definition": "狀態 = 出局數（0–2）× 壘況編碼（0–7），共 24 格；壘況 b = 1·一壘 + 2·二壘 + 4·三壘",
        "re_definition": "RE = 同一狀態所有有效觀察的「半局最終得分 − 打席前已得分」平均",
        "inputs_used_in_calculation": {
            "outs": True, "runner_on_first": True, "runner_on_second": True, "runner_on_third": True,
            "inning": "只在「條件篩選」的描述性子集合中使用，不影響 RE 主值",
            "score_diff": "只在「條件篩選」的描述性子集合中使用，不影響 RE 主值",
        },
    }


def re_table() -> dict:
    t = pd.read_csv(PROCESSED_DIR / "re_table.csv")
    s = pd.read_csv(PROCESSED_DIR / "re_by_season.csv")
    cells = []
    for r in t.itertuples():
        by = s[(s.outs == r.outs) & (s.bases == r.bases)]
        cells.append({
            "outs": int(r.outs), "bases": int(r.bases), "state": state_label(int(r.outs), int(r.bases)),
            "n": int(r.n), "RE": round(float(r.RE), 4), "se": round(float(r.se), 4), "low_sample": bool(r.low_sample),
            "by_season": {int(x.season): {"n": int(x.n), "RE": round(float(x.RE), 4), "se": round(float(x.se), 4)} for x in by.itertuples()},
        })
    return {"cells": cells, "seasons": sorted(int(x) for x in s.season.unique())}


def bunt_overview() -> list[dict]:
    df = read_observations()
    v = df[df["valid_for_re"]]
    rows = []
    for (o, b), st in v.groupby(["outs", "bases"]):
        c = bunt_compare(st)
        rows.append({
            "outs": int(o), "bases": int(b), "state": state_label(int(o), int(b)),
            "n_bunt": c["with_bunt_code"]["n"], "mean_bunt": c["with_bunt_code"]["mean"],
            "n_other": c["without_bunt_code"]["n"], "mean_other": c["without_bunt_code"]["mean"],
            "diff": c["diff"], "se_diff": c["se_diff"], "z": c["z"],
            "bunt_rate": round(c["with_bunt_code"]["n"] / len(st), 4),
        })
    return rows


def wp_summary() -> dict | None:
    path = PROCESSED_DIR / "wp_summary.json"
    return _load("wp_summary.json") if path.exists() else None


def h8_entry() -> dict:
    s = wp_summary()
    if not s:
        return {"id": "H8", "status": "尚未建立", "title": "勝率模型",
                "evidence": "尚未執行 wp_eval.py", "next": "python src/wp_eval.py"}
    v = s["validation"]
    o, d, rc = v["overall"], v["model_vs_source"], v["recalibration_check"]
    return {"id": "H8", "status": "已建立", "title": "勝率模型（半局得分分布＋動態規劃）",
            "evidence": (
                f"以比賽為單位 5 折交叉驗證：Brier {o['model']['brier']:.4f}，來源 homeWE {o['source_homeWE']['brier']:.4f}，"
                f"常數基準 {o['constant']['brier']:.4f}；模型 − homeWE = {d['brier_diff']:+.4f}（95% 區間 {d['ci_low']:+.4f} 到 {d['ci_high']:+.4f}）。"
                f"校準斜率 {rc['slope_mean']:.2f}：領先方實際贏得比模型多，可能來自球隊強弱"),
            "next": "加入球隊／先發投手強度；晚局牛棚效果；季後賽規則"}


def hypotheses() -> list[dict]:
    res, st = re_summary(), steal_summary()
    sc = res["source_comparison"]
    ex = res["extra_innings_sensitivity"]
    return [
        {"id": "H1", "status": "觀察", "title": "來源 RE 較高可能來自較早、得分較高的賽季",
         "evidence": f"本專案 ÷ 來源 RE 加權比值 {sc['weighted_ratio']:.3f}；各季 " + "、".join(f"{y}：{r:.3f}" for y, r in sc['by_season_ratio'].items()) + "，越晚的賽季差距越大",
         "next": "取得 2018–2022 資料並納入，觀察合併 RE 是否逼近來源"},
        {"id": "H2", "status": "未驗證", "title": "口徑差異：半局得分或不完整半局的處理方式不同",
         "evidence": "尚未取得來源的計算定義", "next": "對照來源文件，並以來源逐打席欄位推回"},
        {"id": "H3", "status": "觀察", "title": "來源網頁 RE 表 bases = 3、4 兩列可能對調",
         "evidence": "以資料內 RE 欄位為準對照；網頁數值需向來源確認", "next": "向來源確認；本站對照一律使用資料內 RE"},
        {"id": "H4", "status": "觀察", "title": "2025、2026 年 RE 低於 2023、2024 年，原因不明",
         "evidence": "0 出局一壘有人：2023 為 0.823、2024 為 0.854、2025 為 0.749、2026 為 0.760", "next": "分季檢查得分環境、賽制與樣本"},
        {"id": "H5", "status": "已驗證", "title": "PA.bases 是「最後一球之前」的局面，已包含中途盜壘結果",
         "evidence": (
             f"來源 schema 將 outs / bases 定義為「結束打席前」。打席中途有跑壘事件時，PA 局面與前一打席結束局面 99% 以上不同；"
             f"沒有時 97.8% 相同。SB 所在打席有 {st['pa_bases_semantics']['sb_rows_with_runner_on_2nd_in_PA_bases']:.1%} 已有人在二壘，即由此而來"),
         "next": "盜壘事件已改用「前一打席結束局面」重建，見盜壘分析頁"},
        {"id": "H6", "status": "已驗證", "title": "延長賽狀態對 RE 影響很小",
         "evidence": f"排除第 10 局以後，24 格最大變動 {ex['max_abs_change']}、平均 {ex['mean_abs_change']}", "next": "—"},
        {"id": "H7", "status": "已驗證", "title": "盜壘事件可由事件序列重建",
         "evidence": (
             f"{st['n_events']:,} 個盜壘相關事件中重建 {st['n_reconstructed']:,} 個（{st['reconstruction_rate']:.1%}）；"
             f"推論規則與可直接觀察的事件後局面一致率 {st['validation']['match_rate']:.1%}（n={st['validation']['n_checked']:,}）"),
         "next": "抽樣人工核對歧義事件；加入投捕與跑者條件"},
        h8_entry(),
    ]


def quality() -> dict:
    imp, res = import_summary(), re_summary()
    return {
        "record_type_counts": imp["record_type_counts"],
        "result_counts": imp["result_counts"],
        "quality_flag_counts": imp["quality_flag_counts"],
        "runner_type_counts_by_season": imp["runner_type_counts_by_season"],
        "errors": imp["errors"],
        "duplicates": imp["duplicates"],
        "source_comparison": res["source_comparison"],
        "extra_innings_sensitivity": res["extra_innings_sensitivity"],
        "hypotheses": hypotheses(),
    }


def steals() -> dict:
    return steal_summary()
