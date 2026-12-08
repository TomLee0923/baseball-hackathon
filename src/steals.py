"""開發目標 1–2：盜壘事件重建（v1）與盜壘基準。

關鍵資料語意（已用資料驗證）：
  來源 PA.outs / PA.bases 的定義是「結束打席前」—也就是打席最後一球（最後一個非 SUB 事件）之前的局面，
  已包含打席中途發生的盜壘、牽制、暴投等跑壘事件。因此盜壘當下的局面不能直接用 PA.bases。

重建方法
  1. 打席起點局面 = 同半局上一個真實打席的 (endOuts, endBases)；半局第一個打席為 (0, 無人)，
     突破僵局則用占位列的壘況。
  2. 只重建「該打席第一個跑壘事件」的盜壘（99% 以上屬此類），之前不會有其他跑者異動。
  3. 依起點壘況與跑者類型推論目標壘與事件後局面；若盜壘發生在打席中途且是唯一的中途跑壘事件，
     則 PA.(outs, bases) 就是事件後的實際局面，可用來 (a) 解開多跑者時的歧義、(b) 驗證推論規則。
  4. 無法唯一判定者標記 ambiguous，不納入成功率與損益兩平比較。

輸出：steal_events.csv、steal_summary.json
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PROCESSED_DIR, STEAL_TYPES, atomic_write_csv, atomic_write_json, state_label  # noqa: E402

SUCCESS = {"SB", "CS_E"}
FAIL = {"CS", "PO"}


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float | None, float | None]:
    if n == 0:
        return None, None
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return round(float((c - r) / d), 4), round(float((c + r) / d), 4)


def pa_start_states(pa: pd.DataFrame) -> pd.DataFrame:
    """為每個真實打席推回打席起點的出局數、壘況與進攻方比分。"""
    real = pa[pa["record_type"].isin(["plate_appearance", "baserunning_inning_end", "game_ended_mid_pa"]) & (pa["n_non_sub_events"] > 0)].copy()
    real["half_order"] = real["inning"] * 2 + (real["team_side"] == "home").astype(int)
    real = real.sort_values(["game_id", "half_order", "pa_index"], kind="stable")
    g = real.groupby(["game_id", "half_order"], sort=False)
    real["start_outs"] = g["end_outs"].shift(1)
    real["start_bases"] = g["end_bases"].shift(1)
    real["start_source"] = np.where(real["start_outs"].notna(), "prev_pa_end", "half_start")

    tb = pa[pa["record_type"] == "tiebreak_runner_placeholder"][["game_id", "team_side", "inning", "bases"]]
    tb = tb.drop_duplicates(["game_id", "team_side", "inning"]).rename(columns={"bases": "tb_bases"})
    real = real.merge(tb, on=["game_id", "team_side", "inning"], how="left")
    first = real["start_source"] == "half_start"
    real.loc[first, "start_outs"] = 0
    real.loc[first, "start_bases"] = real.loc[first, "tb_bases"].fillna(0)
    real.loc[first & real["tb_bases"].notna(), "start_source"] = "tiebreak_placeholder"
    real["start_outs"] = real["start_outs"].astype(int)
    real["start_bases"] = real["start_bases"].astype(int)
    is_away = real["team_side"] == "away"
    real["bat_score"] = np.where(is_away, real["away_score"], real["home_score"])
    real["start_score"] = real["bat_score"] - real["mid_pa_runs"]
    return real


def _candidates(b0: int, kinds: list[str]) -> list[dict]:
    """依起點壘況與跑者紀錄列出可能的事件後局面。每個候選：after_bases, outs_added, runs, target。"""
    on = [base for base, bit in ((1, 1), (2, 2), (3, 4)) if b0 & bit]
    bit = {1: 1, 2: 2, 3: 4}
    out = []
    if len(kinds) == 1:
        k = kinds[0]
        for base in on:
            nxt = base + 1
            occupied_next = nxt <= 3 and (b0 & bit[nxt])
            if k in SUCCESS:
                if occupied_next:
                    continue
                after = b0 & ~bit[base]
                runs = 0
                if nxt <= 3:
                    after |= bit[nxt]
                else:
                    runs = 1
                target = {2: "2B", 3: "3B", 4: "HOME"}[nxt]
                out.append({"after_bases": after, "outs_added": 0, "runs": runs, "target": target, "from_base": base})
            else:  # CS / PO：該跑者出局
                if k == "CS" and occupied_next:
                    continue
                after = b0 & ~bit[base]
                target = {2: "2B", 3: "3B", 4: "HOME"}[nxt] if k == "CS" else f"PO@{base}"
                out.append({"after_bases": after, "outs_added": 1, "runs": 0, "target": target, "from_base": base})
    elif len(kinds) == 2 and all(k == "SB" for k in kinds):
        # 雙盜壘：兩名跑者各推進一個壘
        if b0 == 3:
            out.append({"after_bases": 6, "outs_added": 0, "runs": 0, "target": "DOUBLE", "from_base": 0})
        elif b0 == 5:
            out.append({"after_bases": 2, "outs_added": 0, "runs": 1, "target": "DOUBLE", "from_base": 0})
        elif b0 == 6:
            out.append({"after_bases": 4, "outs_added": 0, "runs": 1, "target": "DOUBLE", "from_base": 0})
    return out


def build_steal_events(pa: pd.DataFrame, runners: pd.DataFrame, obs: pd.DataFrame) -> pd.DataFrame:
    starts = pa_start_states(pa)
    key = ["game_id", "team_side", "pa_index"]
    runners = runners.copy()
    first_runner_ev = runners.groupby(key)["event_index"].min().rename("first_runner_event")
    steal = runners[runners["runner_type"].isin(STEAL_TYPES)]
    ev = (
        steal.groupby(key + ["event_index"])
        .agg(
            kinds=("runner_type", lambda s: sorted(s)),
            runner_names=("runner_name", lambda s: "、".join(s)),
            season=("season", "first"),
            is_final_event=("is_final_event", "first"),
            event_type=("event_type", "first"),
            pitch_code=("pitch_code", "first"),
        )
        .reset_index()
    )
    n_in_event = runners.groupby(key + ["event_index"]).size().rename("n_runner_records_in_event")
    ev = ev.join(first_runner_ev, on=key).join(n_in_event, on=key + ["event_index"])
    cols = key + ["inning", "start_outs", "start_bases", "start_source", "start_score", "outs", "bases",
                  "mid_pa_runner_events", "mid_pa_runs", "result", "batter", "pitcher", "catcher", "batting_team", "score_diff_src"]
    starts["score_diff_src"] = np.where(starts["team_side"] == "away", starts["away_score"] - starts["home_score"], starts["home_score"] - starts["away_score"])
    ev = ev.merge(starts[cols], on=key, how="left")
    fin = obs[key + ["final_score", "complete", "half_id"]]
    ev = ev.merge(fin, on=key, how="left")

    records = []
    for r in ev.itertuples(index=False):
        rec = r._asdict()
        kinds = list(r.kinds)
        rec["kinds"] = "+".join(kinds)
        rec["is_first_runner_event"] = r.event_index == r.first_runner_event
        rec["only_steal_records"] = r.n_runner_records_in_event == len(kinds)
        observed = (not r.is_final_event) and r.mid_pa_runner_events == r.n_runner_records_in_event and rec["is_first_runner_event"]
        rec["after_observed"] = bool(observed)
        rec["status"] = "ok"
        rec["after_outs"] = rec["after_bases"] = rec["runs_on_steal"] = None
        rec["target"] = None
        rec["rule_matches_observed"] = None
        rec["with_extra_advance"] = False
        if pd.isna(r.start_outs) or not rec["is_first_runner_event"]:
            rec["status"] = "not_first_runner_event"
            records.append(rec)
            continue
        o0, b0 = int(r.start_outs), int(r.start_bases)
        cands = _candidates(b0, kinds)
        chosen = None
        if not rec["only_steal_records"]:
            # 同一球還有其他跑者推進（如盜壘後因傳球失誤再上一壘）：只有在事件後局面可直接觀察時才採用
            if observed and len(cands) == 1 and int(r.outs) >= o0:
                c = dict(cands[0])
                c["after_bases"] = int(r.bases)
                c["outs_added"] = int(r.outs) - o0
                c["runs"] = int(r.mid_pa_runs) if hasattr(r, "mid_pa_runs") else c["runs"]
                rec["status"] = "ok"
                rec["with_extra_advance"] = True
                chosen = c
            else:
                rec["status"] = "mixed_unobserved"
            if chosen is None:
                records.append(rec)
                continue
        if chosen is not None:
            pass
        elif observed:
            obs_state = (int(r.outs), int(r.bases))
            match = [c for c in cands if (o0 + c["outs_added"], c["after_bases"]) == obs_state]
            if len(cands) == 1:
                rec["rule_matches_observed"] = bool(match)
            if len(match) == 1:
                chosen = match[0]
            elif len(match) > 1:
                rec["status"] = "ambiguous"
            else:
                rec["status"] = "inconsistent_with_observed"
        else:
            if len(cands) == 1:
                chosen = cands[0]
            else:
                rec["status"] = "ambiguous" if cands else "no_valid_runner"
        if chosen:
            rec["after_outs"] = o0 + chosen["outs_added"]
            rec["after_bases"] = chosen["after_bases"]
            rec["runs_on_steal"] = chosen["runs"]
            rec["target"] = chosen["target"]
            if rec["after_outs"] >= 3:
                rec["after_outs"] = 3
        records.append(rec)
    out = pd.DataFrame(records)
    out["outcome"] = np.where(out["kinds"].str.contains("CS_E"), "CS_E",
                      np.where(out["kinds"].str.contains("PO"), "PO",
                      np.where(out["kinds"].str.contains("CS"), "CS", "SB")))
    out["success"] = out["outcome"].isin(SUCCESS)
    out["runs_remaining_from_start"] = out["final_score"] - out["start_score"]
    return out


def breakeven(re: dict, o: int, b0: int, success_state: tuple[int, int], fail_state: tuple[int, int], runs_success: int = 0) -> dict:
    v0 = re.get((o, b0))
    vs = (re.get(success_state, 0.0) if success_state[0] < 3 else 0.0) + runs_success
    vf = re.get(fail_state, 0.0) if fail_state[0] < 3 else 0.0
    if v0 is None or vs == vf:
        return {"p_star": None}
    return {"V0": round(v0, 4), "V_success": round(vs, 4), "V_fail": round(vf, 4), "p_star": round((v0 - vf) / (vs - vf), 4)}


def summarize(ev: pd.DataFrame, re: dict, runner_counts: dict | None = None) -> dict:
    total = runner_counts or ev["outcome"].value_counts().to_dict()
    sb, cs, cse, po = (int(total.get(k, 0)) for k in ("SB", "CS", "CS_E", "PO"))
    ok = ev[ev["status"] == "ok"]
    checked = ev[ev["rule_matches_observed"].notna()]

    # 經典情境：單一跑者盜二壘（起點一壘有人）、盜三壘（起點二壘有人）
    classic = []
    for label, b0, target, s_bases, f_bases in (("盜二壘", 1, "2B", 2, 0), ("盜三壘", 2, "3B", 4, 0)):
        for o in (0, 1, 2):
            sub = ok[(ok["start_bases"] == b0) & (ok["start_outs"] == o) & (ok["target"] == target)]
            att = sub[sub["outcome"].isin(["SB", "CS", "CS_E"])]
            k = int(att["success"].sum())
            n = len(att)
            po_n = int((ok[(ok["start_bases"] == b0) & (ok["start_outs"] == o)]["outcome"] == "PO").sum())
            be = breakeven(re, o, b0, (o, s_bases), (o + 1, f_bases))
            lo, hi = wilson(k, n)
            classic.append({
                "steal": label, "outs": o, "start_bases": b0, "state": state_label(o, b0),
                "attempts": n, "success": k, "rate": round(k / n, 4) if n else None,
                "ci_low": lo, "ci_high": hi, "pickoffs": po_n, **be,
                "verdict": None if not n or be["p_star"] is None else (
                    "高於門檻" if lo > be["p_star"] else "低於門檻" if hi < be["p_star"] else "與門檻無明顯差異"),
            })

    status = ev["status"].value_counts().to_dict()
    target_counts = ok["target"].value_counts().to_dict()
    return {
        "counts": {"SB": sb, "CS": cs, "CS_E": cse, "PO": po},
        "overall_rate": round(sb / (sb + cs + cse), 4),
        "overall_rate_definition": "SB ÷ (SB + CS + CS_E)，四季所有情境；PO（牽制出局）另計，不在分母內",
        "overall_rate_with_po": round(sb / (sb + cs + cse + po), 4),
        "n_events": int(len(ev)),
        "status_counts": status,
        "n_reconstructed": int(len(ok)),
        "reconstruction_rate": round(len(ok) / len(ev), 4),
        "validation": {
            "n_checked": int(len(checked)),
            "n_match": int(checked["rule_matches_observed"].sum()),
            "match_rate": round(float(checked["rule_matches_observed"].mean()), 4) if len(checked) else None,
            "description": "盜壘發生在打席中途、且為唯一中途跑壘事件時，PA.(outs,bases) 即事件後實際局面；以此檢驗推論規則。",
        },
        "pa_bases_semantics": {
            "sb_rows_with_runner_on_2nd_in_PA_bases": None,
            "finding": "PA.outs / PA.bases 為「結束打席前」（最後一球之前）局面，已包含中途盜壘結果；這解釋了 H5。",
        },
        "target_counts": target_counts,
        "classic": classic,
    }


def run(processed: Path = PROCESSED_DIR) -> dict:
    pa = pd.read_csv(processed / "plate_appearances_all.csv", keep_default_na=False, na_values=[""], low_memory=False)
    pa["result"] = pa["result"].fillna("")
    runners = pd.read_csv(processed / "runner_events.csv")
    obs = pd.read_csv(processed / "re_observations.csv", keep_default_na=False, na_values=[""], low_memory=False)
    re_t = pd.read_csv(processed / "re_table.csv")
    re = {(int(r.outs), int(r.bases)): float(r.RE) for r in re_t.itertuples()}
    ev = build_steal_events(pa, runners, obs)
    rc = runners[runners["runner_type"].isin(STEAL_TYPES)]["runner_type"].value_counts().to_dict()
    summary = summarize(ev, re, rc)
    summary["records_by_season"] = (
        runners[runners["runner_type"].isin(STEAL_TYPES)].groupby(["season", "runner_type"]).size().unstack(fill_value=0)
        .reindex(columns=["SB", "CS", "CS_E", "PO"], fill_value=0).to_dict(orient="index")
    )
    sbm = runners[runners["runner_type"] == "SB"].merge(pa[["game_id", "team_side", "pa_index", "bases"]], on=["game_id", "team_side", "pa_index"])
    summary["pa_bases_semantics"]["sb_rows_with_runner_on_2nd_in_PA_bases"] = round(float(((sbm["bases"] & 2) > 0).mean()), 4)
    atomic_write_csv(processed / "steal_events.csv", ev)
    atomic_write_json(processed / "steal_summary.json", summary)
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description="盜壘事件重建")
    ap.add_argument("--processed-dir", type=Path, default=PROCESSED_DIR)
    args = ap.parse_args(argv)
    s = run(args.processed_dir)
    print("盜壘相關事件", s["n_events"], "重建成功", s["n_reconstructed"], f"({s['reconstruction_rate']:.1%})")
    print("狀態", s["status_counts"])
    print("規則驗證", s["validation"])
    for c in s["classic"]:
        print(c)


if __name__ == "__main__":
    main()
