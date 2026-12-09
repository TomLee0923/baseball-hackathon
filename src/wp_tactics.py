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

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import players  # noqa: E402
import tactics  # noqa: E402
import win_prob as wp  # noqa: E402
from common import BASES_LABEL, state_label  # noqa: E402
from common import PROCESSED_DIR  # noqa: E402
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


@lru_cache(maxsize=1)
def cat_transitions() -> dict:
    """特化模式用：正常打擊的打席依打擊結果（8 類）分組後，每個起點局面之後的 (下一出局數, 下一壘況, 得分, 次數)。
    三壘安打、全壘打直接用規則（跑者全部回來），其他類別用歷史紀錄。
    滾地出局另外標記是否為雙殺（出局數多 2 個以上），讓雙殺比例可以換成選手自己的。
    回傳 {"o-b-cat": [[n_outs, n_bases, runs, is_dp, n], ...]}"""
    df = read_observations()
    v = df[df["valid_for_re"] & ~df["bunt"] & ~df["steal_attempt"]].copy()
    v["cat"] = v["result"].map(players.category)
    v = v[v["cat"].notna() & ~v["cat"].isin(["3B", "HR"])]
    v["n_outs"] = v["next_outs"].where(~v["next_is_half_end"], 3).fillna(3).astype(int)
    v["n_bases"] = v["next_bases"].where(~v["next_is_half_end"], 0).fillna(0).astype(int)
    v["runs"] = v["runs_on_play"].fillna(0).astype(int)
    v["dp"] = ((v["cat"] == "GB") & (v["n_outs"] - v["outs"] >= 2)).astype(int)
    g = v.groupby(["outs", "bases", "cat", "n_outs", "n_bases", "runs", "dp"]).size().rename("n").reset_index()
    out = {}
    for (o, b, c), rows in g.groupby(["outs", "bases", "cat"]):
        out[f"{o}-{b}-{c}"] = rows[["n_outs", "n_bases", "runs", "dp", "n"]].astype(int).values.tolist()
    for o in range(3):
        for b in range(8):
            on = bin(b).count("1")
            out[f"{o}-{b}-3B"] = [[o, 4, on, 0, 1]]
            out[f"{o}-{b}-HR"] = [[o, 0, on + 1, 0, 1]]
    return out


def steal_base_p(history: dict) -> float | None:
    """特化模式用的「一般跑者在這個局面的盜壘成功率」。
    這個局面樣本夠（≥ 30 次）就用它自己的；不夠時，把全聯盟同類盜壘成功率往這個局面的實際紀錄拉
    （(k + 30 × 聯盟同類) / (n + 30)），減少「教練挑好時機才跑」造成的高估。"""
    s, L = history["success"], history["league_same_target"]
    if s["n"] >= tactics.MIN_STEAL_N:
        return s["k"] / s["n"]
    if L["n"] < tactics.MIN_STEAL_N:  # 全聯盟同類也很少（例如盜本壘）：沒有可靠基準
        return None
    return (s["k"] + tactics.MIN_STEAL_N * L["k"] / L["n"]) / (s["n"] + tactics.MIN_STEAL_N)


@lru_cache(maxsize=None)
def league_steal_p(outs: int, bases: int) -> float | None:
    """這個局面（盜壘前）一般跑者的盜壘成功率（特化模式基準，見 steal_base_p）。"""
    if outs >= 3 or tactics.steal_option(bases) is None:
        return None
    lookup = re_lookup_all()
    ev = tactics.steal_option_eval(outs, bases, lookup, tactics.re_value(lookup, outs, bases), None)
    return steal_base_p(ev["history"])


RUNNER_CATS = {"BB": (1, 5), "1B": (1, 5), "2B": (2,)}  # 打完後他站上的壘就是「可以盜下一個壘的前導跑者」的情況


def run_bonus(inning: int, half: int, outs: int, bases: int, sd: int, runs: int, tiebreak: bool, steal_or: float) -> tuple[float, float]:
    """他上壘之後、下一位打者打擊時多出來的盜壘價值（勝率當量, 得分期望）。
    教練只在划算時才叫他跑：價值 = max(0, 他跑的期望 − 不跑) − max(0, 一般跑者跑的期望 − 不跑)。
    減掉一般跑者那一項，是因為局面價值本來就含聯盟平均的盜壘。steal_or = 1 時為 0。"""
    if steal_or == 1.0 or outs >= 3 or (half == wp.BOTTOM and inning >= wp.Rules().regulation and sd + runs > 0):
        return 0.0, 0.0
    p_lg = league_steal_p(outs, bases)
    if p_lg is None:
        return 0.0, 0.0
    p_me = players.apply_odds_ratio(p_lg, steal_or)
    opt = tactics.steal_option(bases)
    lookup = re_lookup_all()
    W = wp.value_after(inning, half, outs, bases, sd, runs, tiebreak)
    Ws = wp.value_after(inning, half, outs, opt["success_bases"], sd, runs + opt["runs"], tiebreak)
    Wf = wp.value_after(inning, half, outs + 1, opt["fail_bases"], sd, runs, tiebreak)
    R = tactics.re_value(lookup, outs, bases)
    Rs = tactics.re_value(lookup, outs, opt["success_bases"]) + opt["runs"]
    Rf = tactics.re_value(lookup, outs + 1, opt["fail_bases"]) if outs + 1 < 3 else 0.0
    gain = lambda p, v, s_, f: max(0.0, p * s_ + (1 - p) * f - v)  # noqa: E731
    return (gain(p_me, W, Ws, Wf) - gain(p_lg, W, Ws, Wf), gain(p_me, R, Rs, Rf) - gain(p_lg, R, Rs, Rf))


def batter_delta(inning: int, half: int, outs: int, bases: int, sd: int, tiebreak: bool,
                 mix: list[float], league_mix: list[float], dp_ratio: float, steal_or: float = 1.0) -> dict:
    """換成這位打者（而不是聯盟平均打者）來打這個打席，攻擊方勝率當量與這半局得分期望的變化。
    做法：各打擊結果之後的局面價值用全聯盟紀錄平均（滾地球裡雙殺的比例換成選手的），
    再分別用選手與聯盟的結果分布加權，相減。局面已結束（三出局或比賽結束）時為 0。
    steal_or ≠ 1 時，保送／一安後他在一壘、二安後他在二壘，再加上他之後盜壘的價值（run_bonus）。"""
    if outs >= 3 or (half == wp.BOTTOM and inning >= wp.Rules().regulation and sd > 0):
        return {"dW": 0.0, "dRE": 0.0, "by_cat": []}
    lookup = re_lookup_all()
    tr = cat_transitions()
    dW = dRE = 0.0
    by_cat = []
    for c, pp, pl in zip(players.CATS, mix, league_mix):
        rows = tr[f"{outs}-{bases}-{c}"]
        vals = [(wp.value_after(inning, half, no, nb, sd, r, tiebreak), tactics.re_value(lookup, no, nb) + r, dp, n)
                for no, nb, r, dp, n in rows]
        n_all = sum(x[3] for x in vals)
        wl = sum(x[0] * x[3] for x in vals) / n_all
        rl = sum(x[1] * x[3] for x in vals) / n_all
        wpl, rpl = wl, rl
        if c in RUNNER_CATS and steal_or != 1.0:
            bon = [run_bonus(inning, half, no, nb, sd, r, tiebreak, steal_or) if nb in RUNNER_CATS[c] else (0.0, 0.0)
                   for no, nb, r, dp, n in rows]
            wpl += sum(b[0] * x[3] for b, x in zip(bon, vals)) / n_all
            rpl += sum(b[1] * x[3] for b, x in zip(bon, vals)) / n_all
        n_dp = sum(x[3] for x in vals if x[2])
        if c == "GB" and 0 < n_dp < n_all:
            s_l = n_dp / n_all
            s_p = min(0.999, s_l * dp_ratio)
            mw = lambda pick: sum(x[0] * x[3] for x in vals if pick(x)) / sum(x[3] for x in vals if pick(x))  # noqa: E731
            mr = lambda pick: sum(x[1] * x[3] for x in vals if pick(x)) / sum(x[3] for x in vals if pick(x))  # noqa: E731
            wpl = s_p * mw(lambda x: x[2]) + (1 - s_p) * mw(lambda x: not x[2])
            rpl = s_p * mr(lambda x: x[2]) + (1 - s_p) * mr(lambda x: not x[2])
        dW += pp * wpl - pl * wl
        dRE += pp * rpl - pl * rl
        by_cat.append({"cat": c, "W_after": round(wpl, 4), "player": pp, "league": pl})
    return {"dW": dW, "dRE": dRE, "by_cat": by_cat}


@lru_cache(maxsize=None)
def player_backtest(pid: str = "chen_chenwei") -> dict:
    """檢查：在他 2023–2026 實際遇到的每個局面，模型預測他比聯盟平均打者多貢獻多少得分期望，
    和他實際的 RE24（打完後 RE − 打之前 RE ＋ 這個打席得分，四季合併 RE 表）相比。不含觸擊打席。"""
    prof = players.profile(pid)
    lookup = re_lookup_all()
    obs = read_observations()
    v = obs[obs["valid_for_re"] & ~obs["bunt"]].copy()
    n_outs = v["next_outs"].where(~v["next_is_half_end"], 3).fillna(3).astype(int)
    n_bases = v["next_bases"].where(~v["next_is_half_end"], 0).fillna(0).astype(int)
    v["re24"] = ([tactics.re_value(lookup, a, b) for a, b in zip(n_outs, n_bases)] + v["runs_on_play"].fillna(0)
                 - [tactics.re_value(lookup, a, b) for a, b in zip(v["outs"], v["bases"])])
    me = v[v["batter"] == prof["name"]]
    bat = prof["batting"]
    cache = {}
    for o, b in set(zip(me["outs"], me["bases"])):
        cache[(o, b)] = batter_delta(5, wp.TOP, int(o), int(b), 0, True, bat["mix"]["any"], bat["league_mix"],
                                     prof["double_play"]["ratio"], prof["steal"]["odds_ratio"])["dRE"]
    me = me.assign(pred=[cache[(o, b)] for o, b in zip(me["outs"], me["bases"])], act=me["re24"] - v["re24"].mean())
    pred = float(me["pred"].mean())
    actual = float(me["act"].mean())
    # 對照 Rebas：原始資料每個打席附的 RE24（Rebas 自己的 RE 表）。Rebas 的 RE 表比中職實際得分高約一成，
    # 聯盟平均打席的 RE24 不是 0（約 −0.02），所以要先減掉聯盟平均才能和我們的比。
    src = pd.read_csv(PROCESSED_DIR / "plate_appearances_all.csv", usecols=["season", "batter", "record_type", "src_RE24"],
                      dtype={"season": "int16", "batter": "category", "record_type": "category", "src_RE24": "float32"})
    src = src[src["record_type"] == "plate_appearance"]
    src_lg = src.groupby("season")["src_RE24"].mean()
    src_me = src[src["batter"] == prof["name"]]
    by_season = []
    for y, g in me.groupby("season"):
        sm = src_me[src_me["season"] == y]["src_RE24"]
        by_season.append({"season": int(y), "n": int(len(g)), "predicted": round(float(g["pred"].sum()), 1),
                          "actual": round(float(g["act"].sum()), 1),
                          "rebas_re24": round(float(sm.sum()), 1), "rebas_pa": int(len(sm)),
                          "rebas_vs_league": round(float((sm - src_lg[y]).sum()), 1)})
    return {"n": int(len(me)), "predicted_per_pa": round(pred, 4), "actual_per_pa": round(actual, 4),
            "predicted_total": round(pred * len(me), 1), "actual_total": round(actual * len(me), 1),
            "by_season": by_season,
            "note": "實際值＝他的 RE24 平均減聯盟平均（同一張四季 RE 表，不含觸擊打席）。預測含他上壘後的盜壘價值。"
                    "rebas_re24 是原始資料附的 RE24 加總（Rebas 球員頁的「情境得分能力」同一口徑，含觸擊打席）；"
                    "Rebas 的 RE 表偏高，聯盟平均打席是負的，rebas_vs_league 減掉聯盟平均後才和 actual 同一個基準。"}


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


ROLE_LABEL = {"batter": "在打擊區", "runner": "在壘上（盜壘的跑者）"}
HAND_LABEL = {"any": "不指定投手", "R": "對右投", "L": "對左投"}


def compare(inning: int, half: int, outs: int, bases: int, score_diff: int, tiebreak: bool = True,
            player: str | None = None, role: str = "batter", hand: str = "any") -> dict:
    res = compare_general(inning, half, outs, bases, score_diff, tiebreak)
    if player:
        apply_player(res, inning, half, outs, bases, score_diff, tiebreak, player, role, hand)
    return res


def bunt_split(sr: dict, ratio_ideal: float, ratio_better: float) -> dict | None:
    """把這個壘況聯盟的「犧牲成功」「比犧牲更好」比例，乘上他相對聯盟的倍數；合計超過 0.99 時等比例縮小。"""
    if not sr or sr.get("pct_ideal") is None:
        return None
    i, b = sr["pct_ideal"] * ratio_ideal, sr["pct_better"] * ratio_better
    if i + b > 0.99:
        i, b = i * 0.99 / (i + b), b * 0.99 / (i + b)
    return {"ideal": i, "better": b}


def apply_player(res: dict, inning: int, half: int, outs: int, bases: int, sd: int, tiebreak: bool,
                 pid: str, role: str, hand: str) -> None:
    """特化模式：把選手的個人資料套進通用結果（就地修改 res）。
    打者：這個打席用他的打擊結果分布 → 「不短打、讓他打」的勝率；盜壘發生在他的打席中，成功、失敗後也還是他打。
    跑者：盜壘成功率換成他的（個人勝算比套到這個局面的聯盟成功率）。"""
    if role not in ROLE_LABEL or hand not in HAND_LABEL:
        raise ValueError("role 必須是 batter / runner，hand 必須是 any / R / L")
    prof = players.profile(pid)
    bat = prof["batting"]
    mix = bat["mix"][hand]
    lmix = bat["league_mix"]
    dp_ratio = prof["double_play"]["ratio"]
    steal_or = prof["steal"]["odds_ratio"]
    opts = {o["key"]: o for o in res["options"]}
    W0 = res["baseline"]["W"]
    info = {"id": pid, "name": prof["name"], "role": role, "role_label": ROLE_LABEL[role],
            "hand": hand, "hand_label": HAND_LABEL[hand], "W_league": W0}
    lines = []
    nm = prof["name"]

    if role == "batter":
        d = batter_delta(inning, half, outs, bases, sd, tiebreak, mix, lmix, dp_ratio, steal_or)
        Wb = W0 + d["dW"]
        info.update({"W_player": round(Wb, 4), "dW": round(d["dW"], 4), "dRE": round(d["dRE"], 4),
                     "RE_player": round(res["baseline"]["RE"] + d["dRE"], 4)})
        res["baseline"]["W_league"] = W0
        res["baseline"]["W"] = round(Wb, 4)
        lines.append(f"換{nm}上來打（{HAND_LABEL[hand]}），和聯盟平均打者相比，贏球機會 {d['dW'] * 100:+.1f} 個百分點，"
                     f"這半局得分期望 {d['dRE']:+.3f} 分。")
        b = opts["bunt"]
        if b.get("available") and "model" in b:
            m = b["model"]
            sr = tactics.bunt_base_rates(m["success_rate"])
            pb = prof["bunt"]
            bs = bunt_split(sr, pb["ratio_ideal"], pb["ratio_better"])
            # 短打上壘（比犧牲更好）：打者上一壘、跑者各進一壘；他在一壘時再加上之後盜壘的價值
            nb, r = tactics.advance_all(bases)
            Wh = wp.value_after(inning, half, outs, nb | 1, sd, r, tiebreak) + run_bonus(inning, half, outs, nb | 1, sd, r, tiebreak, steal_or)[0]
            p_me = None if bs is None else bs["ideal"] + bs["better"]
            Wsucc = m["ideal_value"] if not p_me else (bs["ideal"] * m["ideal_value"] + bs["better"] * Wh) / p_me
            ps = tactics.breakeven(Wb, Wsucc, m["fail_value"])
            Wbunt = None if bs is None else bs["ideal"] * m["ideal_value"] + bs["better"] * Wh + (1 - p_me) * m["fail_value"]
            # 一般打者用同一套算法（三種結果、聯盟比例、不加跑壘價值），才能和他的門檻直接比
            ls = bunt_split(sr, 1.0, 1.0)
            Wh_lg = wp.value_after(inning, half, outs, nb | 1, sd, r, tiebreak)
            ps_lg = None
            if ls is not None and ls["ideal"] + ls["better"] > 0:
                ps_lg = tactics.breakeven(W0, (ls["ideal"] * m["ideal_value"] + ls["better"] * Wh_lg) / (ls["ideal"] + ls["better"]), m["fail_value"])
            m.update({"p_star_wp_league": m["p_star_wp"], "p_star_wp": None if ps is None else round(ps, 4),
                      "ideal_delta": round(m["ideal_value"] - Wb, 4), "W_swing": round(Wb, 4),
                      "player_success": None if p_me is None else round(p_me, 4),
                      "player_ideal": None if bs is None else round(bs["ideal"], 4),
                      "player_better": None if bs is None else round(bs["better"], 4),
                      "W_hit": round(Wh, 4), "W_success_player": round(Wsucc, 4),
                      "expected_value": None if Wbunt is None else round(Wbunt, 4),
                      "W_bunt_player": None if Wbunt is None else round(Wbunt, 4),
                      "p_star_wp_league_same": None if ps_lg is None else round(ps_lg, 4)})
            if ps is not None and 0 < ps < 1:
                tail = (f"，他短打 {Wbunt:.1%}；他短打成功約 {p_me:.0%}（其中上壘 {bs['better']:.0%}）") if p_me is not None else ""
                lg = ("一般打者就算全部成功也不划算" if ps_lg is None or ps_lg >= 1 else
                      "一般打者失敗也不吃虧" if ps_lg <= 0 else f"一般打者 {ps_lg:.0%}")
                lines.append(f"{b['name']}：讓{nm}打的贏球機會 {Wb:.1%}{tail}；短打成功率要超過 {ps:.0%} 才划算（{lg}）。")
            elif ps is not None and ps >= 1:
                lines.append(f"{b['name']}：讓{nm}打的贏球機會（{Wb:.1%}）比短打完全成功還高，不建議短打。")
        s = opts["steal"]
        if s.get("available"):
            m = s["model"]
            opt = tactics.steal_option(bases)
            ds = batter_delta(inning, half, outs, opt["success_bases"], sd + opt["runs"], tiebreak, mix, lmix, dp_ratio, steal_or)["dW"]
            df_ = batter_delta(inning, half, outs + 1, opt["fail_bases"], sd, tiebreak, mix, lmix, dp_ratio, steal_or)["dW"]
            Ws, Wf = m["W_success"] + ds, m["W_fail"] + df_
            p_star = (Wb - Wf) / (Ws - Wf) if Ws != Wf else None
            m.update({"p_star_wp_league": m["p_star_wp"], "W_success": round(Ws, 4), "W_fail": round(Wf, 4),
                      "p_star_wp": None if p_star is None else round(p_star, 4),
                      "expected_value": None if m["p_used"] is None else round(m["p_used"] * Ws + (1 - m["p_used"]) * Wf, 4)})
            if p_star is not None and 0 < p_star < 1:
                lines.append(f"{s['name']}（{nm}打擊中）：門檻 {p_star:.0%}（一般打者在打擊時 {m['p_star_wp_league']:.0%}）。"
                             "打者越強，被抓的代價越大、門檻越高。")
    else:
        s = opts["steal"]
        if not s.get("available"):
            lines.append(f"壘上沒有跑者，{nm}當跑者的情況不適用。")
        else:
            m = s["model"]
            p_lg = steal_base_p(s["history"])
            if p_lg is not None:
                p_lg = round(p_lg, 4)
                p_me = players.apply_odds_ratio(p_lg, prof["steal"]["odds_ratio"])
                Ws, Wf = m["W_success"], m["W_fail"]
                m.update({"p_used_league": p_lg, "p_used": round(p_me, 4),
                          "p_source": f"{nm}個人盜壘成功率（收縮後 {prof['steal']['player']:.0%}，聯盟 {prof['steal']['league']:.0%}）換算到這個局面",
                          "expected_value": round(p_me * Ws + (1 - p_me) * Wf, 4)})
                ps = m.get("p_star_wp")
                if ps is not None and 0 < ps < 1:
                    lines.append(f"{s['name']}：門檻 {ps:.0%}；{nm}在這個局面的成功率估計約 {p_me:.0%}"
                                 f"（一般跑者 {p_lg:.0%}），{'高於' if p_me > ps else '低於'}門檻。")
    info["reading"] = lines
    res["player"] = info
    res["reading"] = lines + [x for x in res["reading"] if not x.startswith("勝率模型假設")] + [
        f"特化模式：只有{nm}{'這個打席' if role == 'batter' else '的盜壘成功率'}換成他的個人資料，其他打者、跑者、投手仍當作聯盟平均；"
        "個人資料已往聯盟平均拉回，避免把運氣當能力。歷史平均含教練選擇偏誤，不是因果效果。"]


@lru_cache(maxsize=None)
def bunt_fail_rows(outs: int, bases: int) -> list[tuple[int, int, int, int]]:
    """歷史上這個局面「失敗」的短打（不是標準犧牲、也不是點進場後沒出局）之後的 (下一出局數, 下一壘況, 得分, 次數)。
    擺短打後改打的結果（安打、保送、三振）也算在這裡，所以失敗後的平均局面已含改打打出來的好結果。"""
    df = read_observations()
    g = df[df["bunt"] & df["valid_for_re"] & (df["outs"] == outs) & (df["bases"] == bases)].copy()
    g["n_outs"] = g["next_outs"].where(~g["next_is_half_end"], 3).fillna(3).astype(int)
    g["n_bases"] = g["next_bases"].where(~g["next_is_half_end"], 0).fillna(0).astype(int)
    g["runs"] = g["runs_on_play"].fillna(0).astype(int)
    nb, r = tactics.advance_all(bases)
    ideal = (g["n_outs"] == outs + 1) & (g["n_bases"] == nb) & (g["runs"] >= r)
    better = (g["n_outs"] == outs) & tactics.bunt_in_play(g) & ~ideal
    f = g[~ideal & ~better].groupby(["n_outs", "n_bases", "runs"]).size().rename("n").reset_index()
    return [tuple(int(x) for x in row) for row in f[["n_outs", "n_bases", "runs", "n"]].values]


def bunt_fail_value(inning: int, half: int, outs: int, bases: int, sd: int, tiebreak: bool) -> tuple[float, int]:
    """失敗後的勝率當量：用歷史上失敗短打之後的局面平均（雙殺、野選等都自動算進去）。
    樣本少於 MIN_TRANSITIONS 時，退回「打者出局、跑者沒推進」。回傳 (勝率當量, 樣本數)。"""
    rows = bunt_fail_rows(outs, bases)
    n = sum(x[3] for x in rows)
    if n < MIN_TRANSITIONS:
        return wp.value_after(inning, half, outs + 1, bases, sd, 0, tiebreak), n
    return sum(wp.value_after(inning, half, o, b, sd, r, tiebreak) * k for o, b, r, k in rows) / n, n


def fail_label(outs: int, bases: int, n: int) -> str:
    base = state_label(outs + 1, bases) if outs + 1 < 3 else "半局結束"
    return f"歷史上 {n} 次沒做成犧牲或點進場上壘的短打打席平均（多半是{base}，也含雙殺、野選、擺短打後改打）" if n >= MIN_TRANSITIONS else f"{base}（歷史樣本太少，假設打者出局、跑者沒推進）"


def compare_general(inning: int, half: int, outs: int, bases: int, score_diff: int, tiebreak: bool = True) -> dict:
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
        fail, fail_n = bunt_fail_value(inning, half, outs, bases, score_diff, tiebreak)
        re_ideal = tactics.re_value(lookup, outs + 1, nb) + runs
        sr = tactics.bunt_success_rates()[bases]
        w_hit = va(outs, nb | 1, runs)  # 短打上壘：打者上一壘、跑者各進一壘
        # 成功＝犧牲成功或短打上壘，依這個壘況歷史上兩者的比例加權（樣本不足時只看犧牲成功）
        w_succ = ideal
        if sr.get("n", 0) >= tactics.MIN_BUNT_N and sr["pct"]:
            w_succ = (sr["pct_ideal"] * ideal + sr["pct_better"] * w_hit) / sr["pct"]
        ps = tactics.breakeven(W0, w_succ, fail)
        ev = None
        if sr.get("n", 0) >= tactics.MIN_BUNT_N:
            ev = sr["pct_ideal"] * ideal + sr["pct_better"] * w_hit + (1 - sr["pct_ideal"] - sr["pct_better"]) * fail
        b["model"] = {"ideal_state": state_label(outs + 1, nb) if outs + 1 < 3 else "半局結束",
                      "ideal_value": round(ideal, 4), "ideal_delta": round(ideal - W0, 4), "ideal_runs": runs,
                      "fail_state": fail_label(outs, bases, fail_n),
                      "fail_value": round(fail, 4), "fail_n": fail_n, "p_star_wp": None if ps is None else round(ps, 4),
                      "success_rate": sr, "W_hit": round(w_hit, 4), "W_success": round(w_succ, 4),
                      "expected_value": None if ev is None else round(ev, 4),
                      "re_ideal_delta": round(re_ideal - v0, 4),
                      "method": "成功＝犧牲成功（打者出局、跑者各進一壘）或短打上壘（打者也上一壘），依歷史比例加權；失敗＝歷史上這個局面失敗短打（不是犧牲成功、也沒有上壘）之後實際局面的平均，含雙殺、野選；門檻＝損益兩平成功率"}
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
                gate = "就算失敗（歷史平均，含雙殺）勝率也不會變低。"
            else:
                gate = f"算進失敗（歷史平均，含雙殺）後，成功率至少要 {ps:.0%} 才划算"
                if sr.get("n", 0) >= tactics.MIN_BUNT_N:
                    gate += (f"；歷史上這個壘況短打成功 {sr['pct']:.0%}"
                             f"（犧牲 {sr['pct_ideal']:.0%}＋上壘 {sr['pct_better']:.0%}，{sr['n']} 次）。")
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
    for o in range(2):
        for b in range(1, 8):
            trans[f"{o}-{b}-buntfail"] = [list(x) for x in bunt_fail_rows(o, b)]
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
    for o in range(3):
        for b in range(8):
            states[f"{o}-{b}"]["RE_exact"] = float(tactics.re_value(lookup, o, b))
    pl = {}
    for pid in players.PLAYER_IDS:
        p = players.profile(pid)
        pl[pid] = {"name": p["name"], "mix": p["batting"]["mix"], "league_mix": p["batting"]["league_mix"],
                   "dp_ratio": p["double_play"]["ratio"], "steal_or": p["steal"]["odds_ratio"],
                   "steal_player": p["steal"]["player"], "steal_league": p["steal"]["league"], "bunt_or": p["bunt"]["odds_ratio"],
                   "bunt_ratio_ideal": p["bunt"]["ratio_ideal"], "bunt_ratio_better": p["bunt"]["ratio_better"]}
    return {
        "cats": list(players.CATS), "cat_transitions": cat_transitions(), "players": pl,
        "R_MAX": wp.R_MAX, "D_MAX": wp.D_MAX, "MIN_TRANSITIONS": MIN_TRANSITIONS,
        "dists": {f"{s}-{o}-{b}": [round(float(x), 8) for x in v] for (s, o, b), v in dists.items() if s != "all"},
        "transitions": trans, "states": states,
        "rules_text": {"tb": wp.Rules(tiebreak_from=10).describe(), "none": wp.Rules(tiebreak_from=None).describe()},
    }
