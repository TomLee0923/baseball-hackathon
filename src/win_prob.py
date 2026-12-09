"""H8 勝率模型：由「半局剩餘得分分布」往後推算整場比賽的勝／和／負機率。

做法（得分分布＋動態規劃，與 RE 同一套 24 格局面）：
  1. 從逐打席觀察值估計每個 (攻擊方主客, 出局數, 壘況) 之後「這個半局還會得幾分」的分布 q(r)。
     主客隊各自估計，再向四季合併分布收縮（樣本少的格子不會亂跳）。
  2. 依中職例行賽規則，從任一局面往後逐半局推算：
     - 第 9 局起，上半結束主隊領先 → 主隊勝（下半不打）
     - 第 9 局起，下半主隊超前 → 再見勝；半局結束仍落後 → 客隊勝；同分 → 延長
     - 打完第 12 局仍同分 → 和局
     - 突破僵局：2024 年起第 10 局開始，每個半局從「無人出局、二壘有人」開始（2023 年無）
  3. 回傳 P(主勝)、P(和)、P(客勝)。決策用的「勝率當量」= P(勝) + 0.5 × P(和)。

假設：半局之間得分獨立（Markov），不分球隊、投手、打者強弱；局面由出局數、壘況、局數、上下半局、分差決定。
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PROCESSED_DIR, atomic_write_json, state_label  # noqa: E402

R_MAX = 10          # 半局得分 ≥ 10 併成一格
D_MAX = 30          # 分差上限（超過視同 ±30，勝率早已接近 0 或 1）
SHRINK_M = 200      # 主客分布向合併分布收縮的強度（等同 200 筆虛擬樣本）
TOP, BOTTOM = 0, 1
HALF_LABEL = {TOP: "上半", BOTTOM: "下半"}


@dataclass(frozen=True)
class Rules:
    regulation: int = 9
    max_inning: int = 12
    tiebreak_from: int | None = 10   # None = 無突破僵局（2023）

    def describe(self) -> str:
        tb = f"第 {self.tiebreak_from} 局起突破僵局（無人出局、二壘有人）" if self.tiebreak_from else "無突破僵局"
        return f"{self.regulation} 局制，最多 {self.max_inning} 局，同分為和局；{tb}"


CURRENT_RULES = Rules()
RULES_BY_SEASON = {2023: Rules(tiebreak_from=None), 2024: Rules(), 2025: Rules(), 2026: Rules()}


def rules_for(season: int | None) -> Rules:
    return RULES_BY_SEASON.get(season, CURRENT_RULES) if season else CURRENT_RULES


# ---------- 1. 半局得分分布 ----------
def run_distributions(obs: pd.DataFrame, shrink: float = SHRINK_M) -> dict:
    """obs 需含 team_side, outs, bases, runs_remaining（僅完整半局的有效觀察）。
    回傳 {(side, outs, bases): np.array(R_MAX+1)}，side ∈ {"away", "home", "all"}。"""
    r = obs["runs_remaining"].clip(upper=R_MAX).astype(int)
    df = pd.DataFrame({"side": obs["team_side"].values, "outs": obs["outs"].astype(int).values,
                       "bases": obs["bases"].astype(int).values, "r": r.values})
    out: dict = {}
    pooled = df.groupby(["outs", "bases"])["r"].apply(lambda s: np.bincount(s, minlength=R_MAX + 1)).to_dict()
    for o in range(3):
        for b in range(8):
            cnt = pooled.get((o, b))
            if cnt is None or cnt.sum() == 0:
                raise ValueError(f"局面 {state_label(o, b)} 沒有任何觀察值，無法估計得分分布")
            p_all = cnt / cnt.sum()
            out[("all", o, b)] = p_all
            for side in ("away", "home"):
                s = df[(df["side"] == side) & (df["outs"] == o) & (df["bases"] == b)]["r"]
                c = np.bincount(s, minlength=R_MAX + 1).astype(float)
                out[(side, o, b)] = (c + shrink * p_all) / (c.sum() + shrink)
    return out


# ---------- 2. 動態規劃 ----------
class WinProbModel:
    """所有機率都以「主隊」角度計算；分差 d = 主隊得分 − 客隊得分。"""

    def __init__(self, dists: dict, rules: Rules = CURRENT_RULES, by_side: bool = True):
        self.dists = dists
        self.rules = rules
        self.by_side = by_side
        self._memo: dict = {}

    def q(self, half: int, outs: int, bases: int) -> np.ndarray:
        side = ("away" if half == TOP else "home") if self.by_side else "all"
        return self.dists[(side, outs, bases)]

    @staticmethod
    def _clip(d: int) -> int:
        return max(-D_MAX, min(D_MAX, d))

    def after_half(self, inning: int, half: int, d: int) -> tuple[float, float]:
        """半局剛結束、分差為 d 時的 (P主勝, P和)。"""
        R = self.rules
        if half == TOP:
            if inning >= R.regulation and d > 0:
                return 1.0, 0.0
            return self.start(inning, BOTTOM, d)
        if inning >= R.regulation:
            if d > 0:
                return 1.0, 0.0
            if d < 0:
                return 0.0, 0.0
            if inning >= R.max_inning:
                return 0.0, 1.0
        return self.start(inning + 1, TOP, d)

    def start_state(self, inning: int) -> tuple[int, int]:
        tb = self.rules.tiebreak_from
        return (0, 2) if tb is not None and inning >= tb else (0, 0)

    def start(self, inning: int, half: int, d: int) -> tuple[float, float]:
        d = self._clip(d)
        key = (inning, half, d)
        if key not in self._memo:
            o, b = self.start_state(inning)
            self._memo[key] = self.from_state(inning, half, o, b, d)
        return self._memo[key]

    def from_state(self, inning: int, half: int, outs: int, bases: int, d: int) -> tuple[float, float]:
        """半局進行中、局面 (outs, bases)、分差 d 時的 (P主勝, P和)。"""
        if outs >= 3:
            return self.after_half(inning, half, d)
        if inning > self.rules.max_inning:
            raise ValueError(f"局數不可超過 {self.rules.max_inning}")
        if half == BOTTOM and inning >= self.rules.regulation and d > 0:
            return 1.0, 0.0  # 第 9 局下起主隊已領先＝比賽已結束
        q = self.q(half, outs, bases)
        sign = -1 if half == TOP else 1
        w = t = 0.0
        for r, p in enumerate(q):
            if p == 0:
                continue
            pw, pt = self.after_half(inning, half, self._clip(d + sign * r))
            w += p * pw
            t += p * pt
        return w, t

    def after_play(self, inning: int, half: int, outs: int, bases: int, d: int, runs: int = 0) -> tuple[float, float]:
        """一個事件之後（得 runs 分、到達 (outs, bases)）的 (P主勝, P和)。outs ≥ 3 代表半局結束。"""
        sign = -1 if half == TOP else 1
        d2 = self._clip(d + sign * runs)
        if half == BOTTOM and inning >= self.rules.regulation and d2 > 0:
            return 1.0, 0.0  # 再見
        if outs >= 3:
            return self.after_half(inning, half, d2)
        return self.from_state(inning, half, outs, bases, d2)


# ---------- 3. 對外介面（以攻擊方角度） ----------
def batting_view(home_w: float, home_t: float, half: int) -> dict:
    home_w, home_t = float(home_w), float(home_t)
    away_w = max(0.0, 1.0 - home_w - home_t)
    win, loss = (away_w, home_w) if half == TOP else (home_w, away_w)
    return {"win": round(win, 4), "tie": round(home_t, 4), "loss": round(loss, 4),
            "value": round(win + 0.5 * home_t, 4)}


def home_diff(score_diff_batting: int, half: int) -> int:
    return -score_diff_batting if half == TOP else score_diff_batting


@lru_cache(maxsize=1)
def fitted_dists() -> dict:
    from scenario import valid_obs
    return run_distributions(valid_obs())


@lru_cache(maxsize=4)
def model(tiebreak_from: int | None = 10) -> WinProbModel:
    return WinProbModel(fitted_dists(), Rules(tiebreak_from=tiebreak_from))


def win_prob(inning: int, half: int, outs: int, bases: int, score_diff: int, tiebreak: bool = True) -> dict:
    """score_diff 為攻擊方 − 守備方。回傳攻擊方的勝／和／敗與主隊勝率。"""
    m = model(10 if tiebreak else None)
    d = home_diff(score_diff, half)
    hw, ht = m.from_state(inning, half, outs, bases, d)
    return {
        "inning": inning, "half": half, "half_label": HALF_LABEL[half],
        "outs": outs, "bases": bases, "state_label": state_label(outs, bases), "score_diff": score_diff,
        "batting": batting_view(hw, ht, half),
        "home": {"win": round(float(hw), 4), "tie": round(float(ht), 4), "loss": round(max(0.0, 1 - float(hw) - float(ht)), 4)},
        "rules": m.rules.describe(),
    }


def value_after(inning: int, half: int, outs: int, bases: int, score_diff: int, runs: int, tiebreak: bool = True) -> float:
    """事件後攻擊方的勝率當量（勝 + 0.5 和）。outs ≥ 3 代表半局結束。"""
    m = model(10 if tiebreak else None)
    hw, ht = m.after_play(inning, half, outs, bases, home_diff(score_diff, half), runs)
    return batting_view(hw, ht, half)["value"]


def wp_grid(half: int, outs: int = 0, bases: int = 0, innings=range(1, 13), diffs=range(-5, 6), tiebreak: bool = True) -> dict:
    """指定局面下，各局數 × 分差的攻擊方勝率當量（給勝率表用）。"""
    rows = []
    for i in innings:
        row = []
        for sd in diffs:
            if half == BOTTOM and i >= 9 and sd > 0:
                row.append(None)  # 比賽已結束
                continue
            o, b = (0, 2) if (tiebreak and i >= 10 and outs == 0 and bases == 0) else (outs, bases)
            row.append(win_prob(i, half, o, b, sd, tiebreak)["batting"]["value"])
        rows.append({"inning": i, "values": row})
    return {"half": half, "half_label": HALF_LABEL[half], "outs": outs, "bases": bases,
            "diffs": list(diffs), "rows": rows,
            "note": "第 10 局起若勾選突破僵局，半局開始局面為無人出局、二壘有人"}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="勝率查詢")
    ap.add_argument("--inning", type=int, default=8)
    ap.add_argument("--half", choices=["top", "bottom"], default="top")
    ap.add_argument("--outs", type=int, default=0)
    ap.add_argument("--bases", type=int, default=1)
    ap.add_argument("--diff", type=int, default=-1, help="攻擊方 − 守備方")
    a = ap.parse_args(argv)
    r = win_prob(a.inning, TOP if a.half == "top" else BOTTOM, a.outs, a.bases, a.diff)
    print(r)


if __name__ == "__main__":
    main()
