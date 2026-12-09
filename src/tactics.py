"""開發目標 3–6：在同一個 (出局數, 壘況) 下，把正常打擊、短打、盜壘放在同一把尺（RE）上比較。

每個策略分三層呈現，互不混用：
  history   歷史描述：實際採取該行為的打席／事件，從起點算起的平均剩餘得分（含選擇偏誤）
  model     模型估計：用 24 格 RE 與歷史成功率組出的預期得分（簡化假設）
  reading   判讀：以白話說明差距與不確定性，不替教練下決定
"""
from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import BASES_LABEL, PROCESSED_DIR, state_label  # noqa: E402
from scenario import Filters, mean_se, read_observations, re_lookup_all, sample_note  # noqa: E402
from steals import wilson  # noqa: E402

SAC_SUCCESS = {"SH", "SH_FC", "SH_E"}
MIN_STEAL_N = 30
MIN_BUNT_N = 30


def bunt_label(bases: int) -> str:
    """三壘有人時，「打者出局、跑者各進一壘」代表三壘跑者回本壘得分，實際上是搶分短打。"""
    return "搶分短打（三壘跑者衝本壘）" if bases & 4 else "短打（犧牲觸擊）"


def bunt_in_play(df) -> "pd.Series":
    """最後一球是觸擊進場（BUNT）的打席。擺短打後改成揮擊、保送、三振的不算。"""
    return df["pitch_codes"].fillna("").astype(str).str.rstrip().str.endswith('"BUNT"]')


@lru_cache(maxsize=1)
def bunt_success_rates() -> dict:
    """各壘況（0–1 出局）有觸擊代碼的打席中：
    k_ideal  結果正好是「打者出局、所有跑者各進一壘」（標準犧牲）
    k_better 短打點進場後沒有出局（短打安打、失誤、野選全安全），比標準犧牲更好；
             擺短打後改打的安打、保送不算（算在其他結果）
    pct      (k_ideal + k_better) / n，和損益兩平成功率比較用
    觸擊代碼也包含界外觸擊後改打的打席。"""
    df = read_observations()
    b = df[df["bunt"] & df["valid_for_re"] & (df["outs"] < 2) & (df["bases"] > 0)]
    n_outs = b["next_outs"].where(~b["next_is_half_end"], 3).fillna(3).astype(int)
    n_bases = b["next_bases"].where(~b["next_is_half_end"], 0).fillna(0).astype(int)
    runs = b["runs_on_play"].fillna(0).astype(int)
    out = {}
    for bases in range(1, 8):
        nb, r = advance_all(bases)
        m = b["bases"] == bases
        ideal = m & (n_outs == b["outs"] + 1) & (n_bases == nb) & (runs >= r)
        better = m & (n_outs == b["outs"]) & bunt_in_play(b) & ~ideal
        ki, kb, n = int(ideal.sum()), int(better.sum()), int(m.sum())
        k = ki + kb
        lo, hi = wilson(k, n)
        out[bases] = {"k": k, "k_ideal": ki, "k_better": kb, "n": n, "pct": round(k / n, 4) if n else None,
                      "pct_ideal": round(ki / n, 4) if n else None, "pct_better": round(kb / n, 4) if n else None,
                      "ci_low": lo, "ci_high": hi}
    # 同類短打的合計（搶分短打＝三壘有人；一般短打＝三壘沒人），給樣本少的壘況當基準
    for bases in out:
        same = [v for b_, v in out.items() if bool(b_ & 4) == bool(bases & 4)]
        out[bases]["pool"] = {"label": "搶分短打" if bases & 4 else "一般短打",
                              "k_ideal": sum(v["k_ideal"] for v in same), "k_better": sum(v["k_better"] for v in same),
                              "n": sum(v["n"] for v in same)}
    return out


def bunt_base_rates(sr: dict) -> dict:
    """特化模式用的「一般打者在這個壘況的短打結果比例」。樣本 ≥ 30 用這個壘況自己的；
    不足時往同類短打的合計拉：(k + 30 × 同類比例) / (n + 30)，犧牲成功、短打上壘分開算。"""
    if sr.get("n", 0) >= MIN_BUNT_N or not sr.get("pool", {}).get("n"):
        return sr
    P, n = sr["pool"], sr.get("n", 0)
    i = (sr.get("k_ideal", 0) + MIN_BUNT_N * P["k_ideal"] / P["n"]) / (n + MIN_BUNT_N)
    b = (sr.get("k_better", 0) + MIN_BUNT_N * P["k_better"] / P["n"]) / (n + MIN_BUNT_N)
    return {**sr, "pct_ideal": round(i, 4), "pct_better": round(b, 4), "pct": round(i + b, 4), "shrunk": True}


def breakeven(v0: float, vs: float, vf: float) -> float | None:
    return None if vs == vf else (v0 - vf) / (vs - vf)


@lru_cache(maxsize=1)
def steal_events() -> pd.DataFrame:
    df = pd.read_csv(PROCESSED_DIR / "steal_events.csv", keep_default_na=False, na_values=[""], low_memory=False)
    return df[df["status"] == "ok"].copy()


def re_value(lookup: dict, outs: int, bases: int) -> float:
    if outs >= 3:
        return 0.0
    return float(lookup[(outs, bases)])


def advance_all(bases: int) -> tuple[int, int]:
    """所有跑者各推進一個壘；回傳 (新壘況, 得分)。"""
    runs = 1 if bases & 4 else 0
    new = ((bases & 1) << 1) | ((bases & 2) << 1)
    return new & 7, runs


def steal_option(bases: int) -> dict | None:
    """回傳前導跑者單獨盜下一個壘的設定；沒有可盜的空壘則回傳 None。"""
    if bases in (1, 5):  # 一壘跑者盜二壘（一三壘時假設三壘跑者不動）
        return {"target": "2B", "label": "一壘跑者盜二壘", "success_bases": (bases & ~1) | 2, "fail_bases": bases & ~1, "runs": 0}
    if bases in (2, 3):  # 二壘跑者盜三壘（一二壘時假設一壘跑者不動）
        return {"target": "3B", "label": "二壘跑者盜三壘", "success_bases": (bases & ~2) | 4, "fail_bases": bases & ~2, "runs": 0}
    if bases in (4, 6, 7):  # 三壘跑者盜本壘（二三壘、滿壘時假設其他跑者不動）
        return {"target": "HOME", "label": "三壘跑者盜本壘", "success_bases": bases & ~4, "fail_bases": bases & ~4, "runs": 1}
    return None  # 只有無人在壘時沒有可盜的壘


def normal_option(state: pd.DataFrame, v0: float) -> dict:
    grp = state[~state["bunt"] & ~state["steal_attempt"]]
    h = mean_se(grp["runs_remaining"])
    cats = grp["category"].value_counts(normalize=True).head(4).round(4).to_dict()
    return {
        "key": "normal",
        "name": "正常打擊",
        "available": True,
        "history": {
            **h,
            "diff_vs_state": None if h["mean"] is None else round(h["mean"] - v0, 4),
            "top_outcomes": cats,
            "definition": "此局面下沒有觸擊代碼、打席中也沒有盜壘嘗試的打席",
            "note": sample_note(h["n"]),
        },
        "model": {
            "expected_runs": h["mean"],
            "method": "正常打擊的預期得分即為上列歷史平均（以結果分布加權的剩餘得分）",
        },
    }


def bunt_option(state: pd.DataFrame, outs: int, bases: int, lookup: dict, v0: float) -> dict:
    grp = state[state["bunt"]]
    h = mean_se(grp["runs_remaining"])
    n = h["n"]
    sac = grp["result"].isin(SAC_SUCCESS)
    hit = grp["category"].eq("安打")
    dp = grp["category"].eq("雙殺／三殺")
    out = {
        "key": "bunt",
        "name": bunt_label(bases),
        "available": outs < 2 and bases != 0,
        "history": {
            **h,
            "diff_vs_state": None if h["mean"] is None else round(h["mean"] - v0, 4),
            "sacrifice": {"k": int(sac.sum()), "n": n, "pct": round(sac.mean(), 4) if n else None},
            "bunt_hit": {"k": int(hit.sum()), "n": n, "pct": round(hit.mean(), 4) if n else None},
            "double_play": {"k": int(dp.sum()), "n": n, "pct": round(dp.mean(), 4) if n else None},
            "definition": "此局面下 pitchCodes 出現 BUNT / TRY_BUNT / FOUL_BUNT 的打席（含觸擊失敗後改打）",
            "note": sample_note(n),
        },
    }
    if out["available"]:
        new_bases, runs = advance_all(bases)
        ideal = re_value(lookup, outs + 1, new_bases) + runs
        fail = re_value(lookup, outs + 1, bases)
        ps = breakeven(v0, ideal, fail)
        out["model"] = {
            "ideal_sacrifice_state": state_label(outs + 1, new_bases),
            "ideal_sacrifice_value": round(ideal, 4),
            "ideal_vs_state": round(ideal - v0, 4),
            "fail_state": state_label(outs + 1, bases),
            "fail_value": round(fail, 4),
            "p_star": None if ps is None else round(ps, 4),
            "success_rate": bunt_success_rates()[bases],
            "expected_runs": h["mean"],
            "method": "理想犧牲＝打者出局、所有跑者各進一壘；其 RE 為短打「最好的一般結果」。實際預期得分採歷史平均。",
        }
    else:
        out["model"] = {"expected_runs": h["mean"], "method": "此局面通常不是犧牲觸擊情境（兩出局或無人在壘），僅列歷史描述。"}
    return out


def steal_option_eval(outs: int, bases: int, lookup: dict, v0: float, filters: Filters | None) -> dict:
    opt = steal_option(bases)
    if opt is None:
        return {"key": "steal", "name": "盜壘", "available": False, "reason": "壘上沒有跑者"}
    ev = steal_events()
    if filters and filters.active:
        ev = filters_on_steals(ev, filters)
    sub = ev[(ev["start_outs"] == outs) & (ev["start_bases"] == bases) & (ev["target"] == opt["target"]) & ev["outcome"].isin(["SB", "CS", "CS_E"])]
    k, n = int(sub["success"].sum()), int(len(sub))
    league = ev[(ev["target"] == opt["target"]) & ev["outcome"].isin(["SB", "CS", "CS_E"])]
    lk, ln = int(league["success"].sum()), int(len(league))
    use_league = n < MIN_STEAL_N
    p = (lk / ln if ln else None) if use_league else k / n
    vs = re_value(lookup, outs, opt["success_bases"]) + opt["runs"]
    vf = re_value(lookup, outs + 1, opt["fail_bases"])
    p_star = (v0 - vf) / (vs - vf) if vs != vf else None
    lo, hi = wilson(k, n)
    llo, lhi = wilson(lk, ln)
    ev_value = None if p is None else p * vs + (1 - p) * vf
    attempts_all = ev[(ev["start_outs"] == outs) & (ev["start_bases"] == bases) & ev["outcome"].isin(["SB", "CS", "CS_E"])]
    realized = mean_se(attempts_all["runs_remaining_from_start"].dropna())
    return {
        "key": "steal",
        "name": opt["label"],
        "available": True,
        "history": {
            **realized,
            "diff_vs_state": None if realized["mean"] is None else round(realized["mean"] - v0, 4),
            "success": {"k": k, "n": n, "pct": round(k / n, 4) if n else None, "ci_low": lo, "ci_high": hi},
            "league_same_target": {"k": lk, "n": ln, "pct": round(lk / ln, 4) if ln else None, "ci_low": llo, "ci_high": lhi},
            "definition": "依事件序列重建、起點為此局面的盜壘嘗試（SB / CS / CS_E）；平均剩餘得分從盜壘前起算",
            "note": sample_note(n),
        },
        "model": {
            "success_state": state_label(outs, opt["success_bases"]) + (f"＋得 {opt['runs']} 分" if opt["runs"] else ""),
            "fail_state": "半局結束" if outs + 1 >= 3 else state_label(outs + 1, opt["fail_bases"]),
            "V_success": round(vs, 4),
            "V_fail": round(vf, 4),
            "p_star": None if p_star is None else round(p_star, 4),
            "p_used": None if p is None else round(p, 4),
            "p_source": "全聯盟同類盜壘（本局面樣本不足 30）" if use_league else "本局面歷史成功率",
            "expected_runs": None if ev_value is None else round(ev_value, 4),
            "method": "預期得分 = p × V成功 + (1 − p) × V失敗；未計牽制、暴投、失敗後跑者留壘等分支",
        },
    }


def filters_on_steals(ev: pd.DataFrame, f: Filters) -> pd.DataFrame:
    m = pd.Series(True, index=ev.index)
    if f.inning_min is not None:
        m &= ev["inning"] >= f.inning_min
    if f.inning_max is not None:
        m &= ev["inning"] <= f.inning_max
    if f.diff_min is not None:
        m &= ev["score_diff_src"] >= f.diff_min
    if f.diff_max is not None:
        m &= ev["score_diff_src"] <= f.diff_max
    if f.seasons:
        m &= ev["season"].isin(f.seasons)
    return ev[m]


def reading(v0: float, options: list[dict]) -> list[str]:
    lines = [f"不採取任何戰術時，這個局面的歷史 RE 為 {v0:.3f} 分。"]
    for o in options:
        if not o.get("available"):
            continue
        m = o["model"]
        if o["key"] == "steal" and m.get("p_star") is not None:
            ps, pu = m["p_star"], m.get("p_used")
            s = o["history"]["success"]
            ci = ""
            if s["n"] >= MIN_STEAL_N:
                ci = f"（95% 區間 {s['ci_low']:.0%}–{s['ci_high']:.0%}，n={s['n']}）"
            if pu is not None:
                rel = "高於" if pu > ps else "低於"
                lines.append(
                    f"{o['name']}：成功率至少要 {ps:.0%} 才划算；採用的成功率 {pu:.0%}{ci}{rel}門檻，"
                    f"預期得分 {m['expected_runs']:.3f}（{m['expected_runs'] - v0:+.3f}）。"
                    + ("區間跨過門檻，不能判定優劣。" if s["n"] >= MIN_STEAL_N and s["ci_low"] <= ps <= s["ci_high"] else "")
                )
        if o["key"] == "bunt" and "ideal_sacrifice_value" in m:
            lines.append(
                f"短打：就算犧牲觸擊完全成功（→ {m['ideal_sacrifice_state']}），RE 也是 {m['ideal_sacrifice_value']:.3f}"
                f"（{m['ideal_vs_state']:+.3f}）。"
                + ("在半局得分期望上，成功的犧牲觸擊仍會降低預期得分；若目標是「至少得 1 分」，需要另外看得分機率。" if m["ideal_vs_state"] < 0 else "")
            )
    lines.append("以上是 RE（半局平均得分）尺度，不是勝率；落後或同分的晚局，教練可能更在意「至少拿 1 分」的機率。")
    return lines


def score_prob(state: pd.DataFrame) -> dict:
    """此局面之後，半局至少得 1 分的歷史比例（另一種評估尺度）。"""
    n = len(state)
    k = int((state["runs_remaining"] >= 1).sum())
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "pct": round(k / n, 4) if n else None, "ci_low": lo, "ci_high": hi}


def compare(outs: int, bases: int, filters: Filters | None = None) -> dict:
    if not 0 <= outs <= 2 or not 0 <= bases <= 7:
        raise ValueError("outs 必須為 0–2，bases 必須為 0–7")
    df = read_observations()
    lookup = re_lookup_all()
    state_all = df[(df["outs"] == outs) & (df["bases"] == bases) & df["valid_for_re"]]
    state = filters.apply(state_all) if filters and filters.active else state_all
    v0 = re_value(lookup, outs, bases)
    options = [
        normal_option(state, v0),
        bunt_option(state, outs, bases, lookup, v0),
        steal_option_eval(outs, bases, lookup, v0, filters),
    ]
    # 各策略「至少得 1 分」比例（歷史描述）
    for o in options:
        if o["key"] == "normal":
            o["history"]["p_score"] = score_prob(state[~state["bunt"] & ~state["steal_attempt"]])
        elif o["key"] == "bunt":
            o["history"]["p_score"] = score_prob(state[state["bunt"]])
        elif o["key"] == "steal" and o.get("available"):
            ev = steal_events()
            if filters and filters.active:
                ev = filters_on_steals(ev, filters)
            a = ev[(ev["start_outs"] == outs) & (ev["start_bases"] == bases) & ev["outcome"].isin(["SB", "CS", "CS_E"])]
            a = a.dropna(subset=["runs_remaining_from_start"])
            k, n = int((a["runs_remaining_from_start"] >= 1).sum()), len(a)
            lo, hi = wilson(k, n)
            o["history"]["p_score"] = {"k": k, "n": n, "pct": round(k / n, 4) if n else None, "ci_low": lo, "ci_high": hi}
    return {
        "state": {"outs": outs, "bases": bases, "label": state_label(outs, bases), "bases_label": BASES_LABEL[bases]},
        "baseline": {"RE": round(v0, 4), "n": int(len(state_all)), "p_score": score_prob(state_all)},
        "filters": filters.describe() if filters and filters.active else None,
        "filtered_n": int(len(state)),
        "options": options,
        "reading": reading(v0, options),
        "layers": {
            "history": "歷史描述：實際採取該行為的紀錄，含教練選擇偏誤，不是因果效果",
            "model": "模型估計：以 24 格 RE 與成功率組合的簡化預期值",
            "reading": "判讀：白話說明門檻與不確定性，供教練參考，不替教練決定",
        },
    }
