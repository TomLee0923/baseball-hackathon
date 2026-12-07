"""把正常打擊／短打／盜壘放到「勝率」這把尺上比較（H8 的應用）。

RE 只看這個半局平均得幾分；勝率則把局數、上下半局、分差算進來。
晚局同分或落後 1 分時，「多拿 1 分」的價值遠高於平均，盜壘與短打的門檻會跟著改變。

三層呈現（與 tactics.py 相同）：
  history  歷史：此局面實際採取該行為後的下一個局面分布，用勝率模型換算的平均勝率（含選擇偏誤）
  model    模型：成功／失敗兩種結果的勝率，與損益兩平成功率
  reading  判讀：白話說明，不替教練決定
勝率一律指攻擊方的「勝率當量」= P(勝) + 0.5 × P(和)。
"""
from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tactics  # noqa: E402
import win_prob as wp  # noqa: E402
from common import BASES_LABEL, state_label  # noqa: E402
from scenario import re_lookup_all, read_observations  # noqa: E402

MIN_TRANSITIONS = 30


@lru_cache(maxsize=1)
def transitions() -> pd.DataFrame:
    """每個起點局面、每種行為之後的 (下一出局數, 下一壘況, 本打席得分) 次數。"""
    df = read_observations()
    v = df[df["valid_for_re"]].copy()
    v["kind"] = "normal"
    v.loc[v["bunt"], "kind"] = "bunt"
    v.loc[~v["bunt"] & v["steal_attempt"], "kind"] = "steal_in_pa"
    v["n_outs"] = v["next_outs"].where(~v["next_is_half_end"], 3).fillna(3).astype(int)
    v["n_bases"] = v["next_bases"].where(~v["next_is_half_end"], 0).fillna(0).astype(int)
    v["runs"] = v["runs_on_play"].fillna(0).astype(int)
    return v.groupby(["outs", "bases", "kind", "n_outs", "n_bases", "runs"]).size().rename("n").reset_index()


def expected_value(inning: int, half: int, outs: int, bases: int, sd: int, kind: str, tiebreak: bool) -> dict:
    t = transitions()
    t = t[(t["outs"] == outs) & (t["bases"] == bases) & (t["kind"] == kind)]
    n = int(t["n"].sum())
    if n == 0:
        return {"n": 0, "value": None}
    vals = [wp.value_after(inning, half, int(r.n_outs), int(r.n_bases), sd, int(r.runs), tiebreak) for r in t.itertuples()]
    ev = float((t["n"].values * pd.Series(vals).values).sum() / n)
    return {"n": n, "value": round(ev, 4)}


def note(n: int) -> str | None:
    if n < MIN_TRANSITIONS:
        return f"樣本只有 {n} 筆，僅供參考"
    if n < 100:
        return "樣本偏少"
    return None


def compare(inning: int, half: int, outs: int, bases: int, score_diff: int, tiebreak: bool = True) -> dict:
    if not 0 <= outs <= 2 or not 0 <= bases <= 7:
        raise ValueError("outs 必須為 0–2，bases 必須為 0–7")
    if half == wp.BOTTOM and inning >= 9 and score_diff > 0:
        raise ValueError("第 9 局起下半局主隊已領先，比賽已經結束")
    base = wp.win_prob(inning, half, outs, bases, score_diff, tiebreak)
    W0 = base["batting"]["value"]
    va = lambda o, b, r=0: wp.value_after(inning, half, o, b, score_diff, r, tiebreak)  # noqa: E731
    lookup = re_lookup_all()
    v0 = tactics.re_value(lookup, outs, bases)
    options = []

    normal = expected_value(inning, half, outs, bases, score_diff, "normal", tiebreak)
    options.append({
        "key": "normal", "name": "正常打擊", "available": True,
        "history": {**normal, "delta": None if normal["value"] is None else round(normal["value"] - W0, 4), "note": note(normal["n"]),
                    "definition": "此局面沒有觸擊代碼、也沒有盜壘的打席，打完後的局面換算勝率再平均"},
    })

    bunt_ok = outs < 2 and bases != 0
    bunt = expected_value(inning, half, outs, bases, score_diff, "bunt", tiebreak)
    b = {"key": "bunt", "name": tactics.bunt_label(bases), "available": bunt_ok,
         "history": {**bunt, "delta": None if bunt["value"] is None else round(bunt["value"] - W0, 4), "note": note(bunt["n"]),
                     "definition": "此局面有觸擊代碼的打席（含觸擊失敗後改打），打完後的局面換算勝率再平均"}}
    if bunt_ok:
        nb, runs = tactics.advance_all(bases)
        ideal = va(outs + 1, nb, runs)
        fail = va(outs + 1, bases, 0)
        ps = tactics.breakeven(W0, ideal, fail)
        re_ideal = tactics.re_value(lookup, outs + 1, nb) + runs
        b["model"] = {"ideal_state": state_label(outs + 1, nb) if outs + 1 < 3 else "半局結束",
                      "ideal_value": round(ideal, 4), "ideal_delta": round(ideal - W0, 4), "ideal_runs": runs,
                      "fail_state": state_label(outs + 1, bases) if outs + 1 < 3 else "半局結束",
                      "fail_value": round(fail, 4), "p_star_wp": None if ps is None else round(ps, 4),
                      "success_rate": tactics.bunt_success_rates()[bases],
                      "re_ideal_delta": round(re_ideal - v0, 4),
                      "method": "成功＝打者出局、所有跑者各進一壘；失敗＝打者出局、跑者都沒推進；門檻＝損益兩平成功率"}
    options.append(b)

    opt = tactics.steal_option(bases)
    if opt is None:
        options.append({"key": "steal", "name": "盜壘", "available": False, "reason": "壘上沒有跑者"})
    else:
        re_eval = tactics.steal_option_eval(outs, bases, lookup, v0, None)
        Ws = va(outs, opt["success_bases"], opt["runs"])
        Wf = va(outs + 1, opt["fail_bases"])
        p_star = (W0 - Wf) / (Ws - Wf) if Ws != Wf else None
        p_used = re_eval["model"]["p_used"]
        options.append({
            "key": "steal", "name": opt["label"], "available": True,
            "history": {"success": re_eval["history"]["success"], "league_same_target": re_eval["history"]["league_same_target"]},
            "model": {
                "success_state": re_eval["model"]["success_state"], "fail_state": re_eval["model"]["fail_state"],
                "W_success": round(Ws, 4), "W_fail": round(Wf, 4),
                "p_star_wp": None if p_star is None else round(p_star, 4),
                "p_star_re": re_eval["model"]["p_star"],
                "p_used": p_used, "p_source": re_eval["model"]["p_source"],
                "expected_value": None if p_used is None else round(p_used * Ws + (1 - p_used) * Wf, 4),
                "method": "損益兩平 = (W現在 − W失敗) ÷ (W成功 − W失敗)；未計牽制、暴投等分支",
            },
        })

    return {
        "context": {"inning": inning, "half": half, "half_label": wp.HALF_LABEL[half], "score_diff": score_diff,
                    "tiebreak": tiebreak, "state_label": state_label(outs, bases), "bases_label": BASES_LABEL[bases]},
        "win_prob": base,
        "baseline": {"W": W0, "RE": round(v0, 4)},
        "options": options,
        "reading": reading(base, options),
        "unit": "勝率當量 = P(勝) + 0.5 × P(和)，攻擊方角度",
    }


def reading(base: dict, options: list[dict]) -> list[str]:
    b = base["batting"]
    lines = [f"這個局面攻擊方的贏球機會約 {b['value']:.0%}（贏 {b['win']:.1%}、和局 {b['tie']:.1%} 算半場）。"]
    for o in options:
        if not o.get("available"):
            continue
        m = o.get("model", {})
        if o["key"] == "steal" and m.get("p_star_wp") is not None and m["p_star_wp"] >= 1:
            lines.append(f"{o['name']}：以勝率計，就算 100% 成功也不會提高勝率（成功的好處小於被抓的代價），不建議。")
        elif o["key"] == "steal" and m.get("p_star_wp") is not None and m["p_star_wp"] <= 0:
            lines.append(f"{o['name']}：以勝率計，就算被抓也不會降低勝率，成功率多少都划算。")
        elif o["key"] == "steal" and m.get("p_star_wp") is not None:
            pw, pr, pu = m["p_star_wp"], m["p_star_re"], m.get("p_used")
            shift = ""
            if pr is not None:
                if pw < pr - 0.02:
                    shift = f"，比只看得分期望（{pr:.0%}）更低：這個比分下多推進一個壘特別值錢"
                elif pw > pr + 0.02:
                    shift = f"，比只看得分期望（{pr:.0%}）更高：這個比分下被抓的代價特別大"
                else:
                    shift = f"，和只看得分期望（{pr:.0%}）差不多"
            tail = ""
            if pu is not None:
                tail = f"；歷史成功率 {pu:.0%}，{'高於' if pu > pw else '低於'}門檻"
            lines.append(f"{o['name']}：以勝率計，成功率至少要 {pw:.0%} 才划算{shift}{tail}。")
        if o["key"] == "bunt" and "ideal_delta" in m:
            d, dr, ps, sr = m["ideal_delta"], m["re_ideal_delta"], m.get("p_star_wp"), m.get("success_rate") or {}
            head = (f"{o['name']}：完全成功（{'三壘跑者回來得分，' if m.get('ideal_runs') else ''}→ {m['ideal_state']}）勝率變化 {d:+.1%}，"
                    f"得分期望 {dr:+.3f} 分。")
            if ps is None or ps >= 1:
                gate = "就算一定成功，勝率也不會比正常打擊高。"
            elif ps <= 0:
                gate = "就算失敗（打者出局、跑者沒推進）勝率也不會變低。"
            else:
                gate = f"失敗（打者出局、跑者沒推進）的代價算進來，成功率至少要 {ps:.0%} 才划算"
                if sr.get("n", 0) >= tactics.MIN_BUNT_N:
                    gate += (f"；歷史上這個壘況有短打動作的打席，做成犧牲 {sr['pct_ideal']:.0%}、"
                             f"安打失誤保送等更好的結果 {sr['pct_better']:.0%}，合計約 {sr['pct']:.0%}（{sr['n']} 次）。")
                else:
                    gate += f"；這個壘況歷史上只有 {sr.get('n', 0)} 次短打，樣本太少。"
            lines.append(head + gate)
    lines.append("勝率模型假設兩隊都是聯盟平均，不含投手、打者與跑者個別能力；歷史平均含教練選擇偏誤，不是因果效果。")
    return lines


def steal_breakeven_grid(outs_list=(0, 1, 2), innings=(7, 8, 9), diffs=(-2, -1, 0, 1, 2), tiebreak: bool = True) -> dict:
    """一壘有人盜二壘：各局數 × 上下半 × 分差的勝率損益兩平，與 RE 損益兩平對照。"""
    lookup = re_lookup_all()
    rows = []
    for outs in outs_list:
        opt = tactics.steal_option(1)
        v0 = tactics.re_value(lookup, outs, 1)
        vs = tactics.re_value(lookup, outs, opt["success_bases"])
        vf = tactics.re_value(lookup, outs + 1, opt["fail_bases"])
        p_re = (v0 - vf) / (vs - vf)
        for half in (wp.TOP, wp.BOTTOM):
            for inning in innings:
                cells = []
                for sd in diffs:
                    if half == wp.BOTTOM and inning >= 9 and sd > 0:
                        cells.append(None)
                        continue
                    W0 = wp.win_prob(inning, half, outs, 1, sd, tiebreak)["batting"]["value"]
                    Ws = wp.value_after(inning, half, outs, opt["success_bases"], sd, 0, tiebreak)
                    Wf = wp.value_after(inning, half, outs + 1, opt["fail_bases"], sd, 0, tiebreak)
                    cells.append(round((W0 - Wf) / (Ws - Wf), 4) if Ws != Wf else None)
                rows.append({"outs": outs, "half": half, "half_label": wp.HALF_LABEL[half], "inning": inning,
                             "p_star_re": round(p_re, 4), "cells": cells})
    return {"diffs": list(diffs), "rows": rows,
            "note": "攻擊方分差；第 9 局下半攻擊方領先＝比賽已結束，不列入"}


def static_bundle() -> dict:
    """給離線（靜態）版用：瀏覽器端重算勝率所需的全部資料。結果需與 compare() 一致（tests 會比對）。"""
    dists = wp.fitted_dists()
    lookup = re_lookup_all()
    t = transitions()
    trans = {}
    for (o, b, kind), g in t[t["kind"].isin(["normal", "bunt"])].groupby(["outs", "bases", "kind"]):
        trans[f"{o}-{b}-{kind}"] = g[["n_outs", "n_bases", "runs", "n"]].astype(int).values.tolist()
    states = {}
    for o in range(3):
        for b in range(8):
            v0 = tactics.re_value(lookup, o, b)
            st = {"label": state_label(o, b), "bases_label": BASES_LABEL[b], "RE": round(v0, 4)}
            if o < 2 and b != 0:
                nb, runs = tactics.advance_all(b)
                st["bunt"] = {"nb": nb, "runs": runs, "ideal_state": state_label(o + 1, nb) if o + 1 < 3 else "半局結束",
                              "label": tactics.bunt_label(b), "fail_state": state_label(o + 1, b),
                              "success_rate": tactics.bunt_success_rates()[b],
                              "re_ideal_delta": round(tactics.re_value(lookup, o + 1, nb) + runs - v0, 4)}
            opt = tactics.steal_option(b)
            if opt is not None:
                ev = tactics.steal_option_eval(o, b, lookup, v0, None)
                st["steal"] = {"label": opt["label"], "success_bases": opt["success_bases"], "fail_bases": opt["fail_bases"],
                               "runs": opt["runs"], "history": {"success": ev["history"]["success"], "league_same_target": ev["history"]["league_same_target"]},
                               "success_state": ev["model"]["success_state"], "fail_state": ev["model"]["fail_state"],
                               "p_star_re": ev["model"]["p_star"], "p_used": ev["model"]["p_used"], "p_source": ev["model"]["p_source"]}
            states[f"{o}-{b}"] = st
    return {
        "R_MAX": wp.R_MAX, "D_MAX": wp.D_MAX, "MIN_TRANSITIONS": MIN_TRANSITIONS,
        "dists": {f"{s}-{o}-{b}": [round(float(x), 8) for x in v] for (s, o, b), v in dists.items() if s != "all"},
        "transitions": trans, "states": states,
        "rules_text": {"tb": wp.Rules(tiebreak_from=10).describe(), "none": wp.Rules(tiebreak_from=None).describe()},
    }
