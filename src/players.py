"""特化模式：把單一選手的資料轉成計算機用得到的「個人化參數」。

目前只有陳晨威（data/players/chen_chenwei.json）。資料來源：
  2023–2025 例行賽：逐打席資料（Rebas Open Data），自己計算
  2026 例行賽：Rebas 球員頁的整季與分項數字（Open Data 尚無 2026 逐打席）

用到的資料，以及各自往聯盟平均「拉回」（收縮）的強度：
  打擊結果分布（三振、保送觸身、一安、二安、三安、全壘打、滾地出局、飛球出局）  M_BAT 個虛擬打席
  對右投／對左投                                                           M_HAND 個虛擬打席，往「他的整體 × 聯盟左打者的左右差」拉
  滾地球打成雙殺的比例（一壘有人、0–1 出局）                                  M_DP 個虛擬滾地球
  盜壘成功率                                                               M_STEAL 次虛擬盜壘
  短打成功率（犧牲或更好：安打、失誤、保送）                                   M_BUNT 次虛擬短打
收縮的目的：樣本不大時，好運或壞運不會被當成能力。
"""
from __future__ import annotations

import json
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DATA_DIR, PROCESSED_DIR  # noqa: E402

PLAYERS_DIR = DATA_DIR / "players"
PLAYER_IDS = ("chen_chenwei",)

CATS = ("K", "BB", "1B", "2B", "3B", "HR", "GB", "AIR")
CAT_LABEL = {"K": "三振", "BB": "保送／觸身", "1B": "一壘安打", "2B": "二壘安打", "3B": "三壘安打", "HR": "全壘打",
             "GB": "滾地出局（含雙殺、野選、失誤）", "AIR": "飛球出局（含高飛犧牲打）"}
CAT_OF = {
    "SO": "K",
    "uBB": "BB", "IBB": "BB", "HBP": "BB",
    "1B": "1B", "IH": "1B", "H": "1B",
    "2B": "2B", "3B": "3B", "HR": "HR", "IHR": "HR",
    "GO": "GB", "FC": "GB", "GIDP": "GB", "DP": "GB", "TP": "GB", "E": "GB", "GIDP_E": "GB",
    "FO": "AIR", "SF": "AIR", "SF_E": "AIR",
}

M_BAT = 200
M_HAND = 150
M_DP = 60
M_STEAL = 30
M_BUNT = 30


def category(result: str) -> str | None:
    return CAT_OF.get(result) if isinstance(result, str) else None


def shrink(counts: np.ndarray, prior: np.ndarray, m: float) -> np.ndarray:
    prior = prior / prior.sum()
    return (counts + m * prior) / (counts.sum() + m)


def odds(p: float) -> float:
    p = min(max(p, 1e-6), 1 - 1e-6)
    return p / (1 - p)


def from_odds(o: float) -> float:
    return o / (1 + o)


def apply_odds_ratio(p_league: float, ratio: float) -> float:
    """把選手相對聯盟的「勝算比」套到某個局面的聯盟成功率上，結果一定落在 0–1 之間。"""
    return from_odds(odds(p_league) * ratio)


@lru_cache(maxsize=1)
def plate_appearances() -> pd.DataFrame:
    pa = pd.read_csv(PROCESSED_DIR / "plate_appearances_all.csv", low_memory=False,
                     usecols=["season", "batter", "batter_hand", "pitcher_hand", "outs", "bases", "result",
                              "has_bunt_code", "record_type"])
    pa = pa[pa["record_type"] == "plate_appearance"].copy()
    pa["has_bunt_code"] = pa["has_bunt_code"].astype(str).str.lower().eq("true")
    pa["cat"] = pa["result"].map(category)
    return pa


def cat_counts(df: pd.DataFrame) -> np.ndarray:
    vc = df["cat"].value_counts()
    return np.array([float(vc.get(c, 0)) for c in CATS])


def counts_2026(box: dict, outs_in_play: float, gb_share: float, sh_share: float = 0.0) -> np.ndarray:
    """由 2026 整季（或對左右投）數字組出八種結果的次數。出局球依整季滾地／飛球比例分配。"""
    h, d, t, hr = box["H"], box["2B"], box["3B"], box["HR"]
    out = outs_in_play * (1 - sh_share)
    return np.array([box["SO"], box["BB"] + box.get("HBP", 0), h - d - t - hr, d, t, hr,
                     out * gb_share, out * (1 - gb_share)], dtype=float)


@lru_cache(maxsize=None)
def raw_file(pid: str) -> dict:
    if pid not in PLAYER_IDS:
        raise KeyError(f"沒有這位選手：{pid}")
    return json.loads((PLAYERS_DIR / f"{pid}.json").read_text(encoding="utf-8"))


def _mix_table(p_player: np.ndarray, p_league: np.ndarray) -> list[dict]:
    return [{"cat": c, "label": CAT_LABEL[c], "player": round(float(a), 4), "league": round(float(b), 4)}
            for c, a, b in zip(CATS, p_player, p_league)]


def _slash(c: np.ndarray) -> dict:
    """由八種結果次數估打擊率／上壘率／長打率（滾地、飛球出局都算打數；犧飛影響很小，略過）。"""
    k, bb, s, d, t, hr, gb, air = c
    ab = k + s + d + t + hr + gb + air
    h = s + d + t + hr
    return {"AVG": round(h / ab, 3), "OBP": round((h + bb) / (ab + bb), 3),
            "SLG": round((s + 2 * d + 3 * t + 4 * hr) / ab, 3)}


def season_slash(r: pd.Series) -> dict:
    """含觸擊打席的正式打擊三圍（與 Rebas 球員頁同口徑）。"""
    h = r.isin(["1B", "2B", "3B", "HR", "IHR", "IH", "H"]).sum()
    bb = r.isin(["uBB", "IBB", "HBP"]).sum()
    sf = r.isin(["SF", "SF_E"]).sum()
    ab = len(r) - bb - sf - r.isin(["SH", "SH_E", "SH_FC", "ID"]).sum()
    tb = h + r.eq("2B").sum() + 2 * r.eq("3B").sum() + 3 * r.isin(["HR", "IHR"]).sum()
    return {"AVG": round(h / ab, 3), "OBP": round((h + bb) / (ab + bb + sf), 3), "SLG": round(tb / ab, 3)}


@lru_cache(maxsize=None)
def profile(pid: str = "chen_chenwei") -> dict:
    """選手的個人化參數與資料出處（給 API、前端與離線版共用）。"""
    raw = raw_file(pid)
    name = raw["name"]
    pa = plate_appearances()
    swing = pa[~pa["has_bunt_code"] & pa["cat"].notna()]
    me = swing[swing["batter"] == name]

    # ---- 2026（Rebas 球員頁） ----
    s26 = raw["season_2026"]
    box = s26["box"]
    bb_ = s26["batted_ball"]
    gb_out = bb_["ground"]["PA"] - bb_["ground"]["H"] - box["SH"]
    air_out = sum(bb_[k]["PA"] - bb_[k]["H"] for k in ("line", "fly", "popup"))
    gb_share = gb_out / (gb_out + air_out)
    c26 = counts_2026(box, gb_out + air_out, gb_share)
    hand26 = {}
    rem = {h: v["PA"] - v["H"] - v["BB"] - v.get("HBP", 0) - v["SO"] for h, v in s26["vs_hand"].items()}
    tot_rem = sum(rem.values())
    for h, v in s26["vs_hand"].items():
        hand26[h] = counts_2026(v, (gb_out + air_out) * rem[h] / tot_rem, gb_share)

    # ---- 整體打擊結果分布 ----
    c_hist = cat_counts(me)
    c_all = c_hist + c26
    p_league = cat_counts(swing)
    p_league = p_league / p_league.sum()
    p_player = shrink(c_all, p_league, M_BAT)

    # ---- 對右投／對左投：往「他的整體 × 聯盟同打擊慣用手的左右差」拉 ----
    hand = raw["bats"]
    same_bats = swing[swing["batter_hand"] == hand]
    lb_all = cat_counts(same_bats)
    lb_all = lb_all / lb_all.sum()
    by_hand = {}
    for ph in ("R", "L"):
        lb_h = cat_counts(same_bats[same_bats["pitcher_hand"] == ph])
        lb_h = lb_h / lb_h.sum()
        prior = p_player * lb_h / lb_all
        c_h = cat_counts(me[me["pitcher_hand"] == ph]) + hand26[ph]
        by_hand[ph] = {"p": shrink(c_h, prior, M_HAND), "n": float(c_h.sum()), "counts": c_h}

    # ---- 滾地球打成雙殺（一壘有人、0–1 出局） ----
    dp_ctx = swing[(swing["outs"] < 2) & ((swing["bases"] & 1) == 1) & (swing["cat"] == "GB")]
    dp_league = float(dp_ctx["result"].isin(["GIDP", "DP", "TP", "GIDP_E"]).mean())
    mine_dp = dp_ctx[dp_ctx["batter"] == name]
    k_dp, n_dp = int(mine_dp["result"].isin(["GIDP", "DP", "TP", "GIDP_E"]).sum()), int(len(mine_dp))
    dp_rate = (k_dp + M_DP * dp_league) / (n_dp + M_DP)

    # ---- 盜壘 ----
    import tactics  # 延後載入，避免循環
    ev = tactics.steal_events()
    att = ev[ev["outcome"].isin(["SB", "CS", "CS_E"])]
    lg_k, lg_n = int(att["success"].sum()), int(len(att))
    p_lg_steal = lg_k / lg_n
    mine_st = att[att["runner_names"] == name]
    k_st = int(mine_st["success"].sum()) + box["SB"]
    n_st = int(len(mine_st)) + box["SB"] + box["CS"]
    p_steal = (k_st + M_STEAL * p_lg_steal) / (n_st + M_STEAL)

    # ---- 短打（2023–2025 有觸擊代碼的打席；2026 只有犧牲觸擊次數，沒有嘗試次數，不能加） ----
    from scenario import read_observations
    obs = read_observations()
    bunts = obs[obs["bunt"] & obs["valid_for_re"] & (obs["outs"] < 2) & (obs["bases"] > 0)].copy()
    n_outs = bunts["next_outs"].where(~bunts["next_is_half_end"], 3).fillna(3).astype(int)
    n_bases = bunts["next_bases"].where(~bunts["next_is_half_end"], 0).fillna(0).astype(int)
    runs = bunts["runs_on_play"].fillna(0).astype(int)
    ok = pd.Series(False, index=bunts.index)
    for b in range(1, 8):
        nb, r = tactics.advance_all(b)
        m = bunts["bases"] == b
        ok |= m & (((n_outs == bunts["outs"] + 1) & (n_bases == nb) & (runs >= r)) | (n_outs == bunts["outs"]))
    p_lg_bunt = float(ok.mean())
    mine_b = bunts["batter"] == name
    k_b, n_b = int(ok[mine_b].sum()), int(mine_b.sum())
    p_bunt = (k_b + M_BUNT * p_lg_bunt) / (n_b + M_BUNT)
    all_bunt_pa = pa[pa["has_bunt_code"] & (pa["batter"] == name)]
    bunt_hits = int(all_bunt_pa["result"].isin(["1B", "IH"]).sum())

    seasons = []
    for y, g in pa[pa["batter"] == name].groupby("season"):
        seasons.append({"season": int(y), "PA": int(len(g)), **season_slash(g["result"]),
                        "HR": int(g["result"].isin(["HR", "IHR"]).sum()), "source": "逐打席資料"})
    seasons.append({"season": 2026, "PA": box["PA"], "AVG": box["AVG"], "OBP": box["OBP"], "SLG": box["SLG"],
                    "HR": box["HR"], "source": "Rebas 球員頁"})

    hand_label = {"R": "對右投", "L": "對左投"}
    return {
        "id": pid, "name": name, "team": raw["team"], "number": raw["number"], "bats": hand, "position": raw["position"],
        "source_note": raw["source_note"], "source_2026": s26["source"], "retrieved_2026": s26["retrieved"],
        "seasons": seasons,
        "batting": {
            "n_pa": round(float(c_all.sum())), "n_pa_hist": int(c_hist.sum()), "n_pa_2026": int(round(c26.sum())),
            "shrink_m": M_BAT,
            "mix": {"any": [round(float(x), 6) for x in p_player],
                    **{h: [round(float(x), 6) for x in v["p"]] for h, v in by_hand.items()}},
            "league_mix": [round(float(x), 6) for x in p_league],
            "table": _mix_table(p_player, p_league),
            "slash_model": {"player": _slash(p_player * 1000), "league": _slash(p_league * 1000)},
            "by_hand": {h: {"label": hand_label[h], "n_pa": round(v["n"]), **_slash(v["p"] * 1000),
                            "raw": _slash(v["counts"])} for h, v in by_hand.items()},
            "hand_shrink_m": M_HAND,
        },
        "double_play": {"k": k_dp, "n": n_dp, "player_raw": round(k_dp / n_dp, 4) if n_dp else None,
                        "player": round(dp_rate, 4), "league": round(dp_league, 4), "shrink_m": M_DP,
                        "ratio": round(dp_rate / dp_league, 4),
                        "note": "一壘有人、0–1 出局時，打成滾地出局的打席裡變成雙殺的比例（2023–2025）"},
        "steal": {"k": k_st, "n": n_st, "player_raw": round(k_st / n_st, 4), "player": round(p_steal, 4),
                  "league": round(p_lg_steal, 4), "odds_ratio": round(odds(p_steal) / odds(p_lg_steal), 4), "shrink_m": M_STEAL,
                  "detail": f"2023–2025 單獨盜壘 {int(len(mine_st))} 次成功 {int(mine_st['success'].sum())} 次；2026 盜壘 {box['SB']}、盜壘刺 {box['CS']}"},
        "bunt": {"k": k_b, "n": n_b, "player_raw": round(k_b / n_b, 4) if n_b else None, "player": round(p_bunt, 4),
                 "league": round(p_lg_bunt, 4), "odds_ratio": round(odds(p_bunt) / odds(p_lg_bunt), 4), "shrink_m": M_BUNT,
                 "bunt_pa_all": int(len(all_bunt_pa)), "bunt_hits": bunt_hits, "sh_2026": box["SH"],
                 "note": "壘上有人、0–1 出局、有觸擊動作的打席裡，做成犧牲或更好（安打、失誤、保送）的比例（2023–2025）；2026 只知道犧牲觸擊 "
                         f"{box['SH']} 次、不知道嘗試幾次，沒有加入"},
        "reference_only": s26["splits_reference_only"],
        "not_used": [
            "得點圈、出局數、局數、主客場、比分等分項：樣本小、每年變動大，多半是運氣，不當成能力",
            "跑壘時從一壘跑上三壘等推進能力：他當打者時，壘上跑者是別人；他當跑者時，計算機只評估盜壘",
            "面對特定投手：對戰次數太少",
        ],
    }


def public_profiles() -> dict:
    return {"players": [{k: v for k, v in profile(pid).items()} for pid in PLAYER_IDS]}
