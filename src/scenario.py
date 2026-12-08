"""步驟 C：指定 (出局數, 壘況) 的歷史情境分析。CLI 與 API 共用 analyze()。

可選的條件篩選（局數區間、分差區間、賽季）只用於描述性比較，
RE 主值仍以全聯盟四季合併為準，回應中會分開標示。
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import BASES_LABEL, BUNT_CODES, PROCESSED_DIR, state_label  # noqa: E402

LOW_SAMPLE = 100
TINY_SAMPLE = 30

CATEGORY_MAP = {
    "1B": "安打", "2B": "安打", "3B": "安打", "HR": "安打", "IHR": "安打",
    "uBB": "保送／觸身", "IBB": "保送／觸身", "HBP": "保送／觸身",
    "GO": "一般出局", "FO": "一般出局", "FC": "一般出局", "SF": "一般出局",
    "SO": "三振",
    "GIDP": "雙殺／三殺", "DP": "雙殺／三殺", "TP": "雙殺／三殺",
    "SH": "犧牲觸擊", "SH_FC": "犧牲觸擊",
    "E": "失誤", "SH_E": "失誤", "SF_E": "失誤", "GIDP_E": "失誤",
}
CATEGORY_ORDER = ["一般出局", "安打", "三振", "犧牲觸擊", "雙殺／三殺", "保送／觸身", "失誤", "無打席結果", "其他"]

REQUIRED_COLUMNS = {
    "outs", "bases", "result", "runs_remaining", "runs_after", "runs_on_play",
    "valid_for_re", "pitch_codes", "next_state", "season", "inning", "score_diff",
}


def categorize(result: str) -> str:
    if not result:
        return "無打席結果"
    return CATEGORY_MAP.get(result, "其他")


def has_bunt_code(pitch_codes: str) -> bool:
    try:
        codes = json.loads(pitch_codes) if isinstance(pitch_codes, str) else []
    except json.JSONDecodeError:
        return False
    return any(c in BUNT_CODES for c in codes)


@lru_cache(maxsize=1)
def read_observations(path: str | None = None) -> pd.DataFrame:
    p = Path(path) if path else PROCESSED_DIR / "re_observations.csv"
    df = pd.read_csv(p, keep_default_na=False, na_values=[""], low_memory=False)
    missing = REQUIRED_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"re_observations.csv 缺少欄位：{sorted(missing)}")
    df["result"] = df["result"].fillna("")
    df["valid_for_re"] = df["valid_for_re"].astype(str).str.lower().eq("true")
    df["category"] = df["result"].map(categorize)
    df["bunt"] = df["pitch_codes"].map(has_bunt_code)
    df["steal_attempt"] = (df["n_sb"] + df["n_cs"] + df["n_cs_e"]) > 0
    return df


def valid_obs() -> pd.DataFrame:
    df = read_observations()
    return df[df["valid_for_re"]]


@dataclass
class Filters:
    inning_min: int | None = None
    inning_max: int | None = None
    diff_min: int | None = None
    diff_max: int | None = None
    seasons: list[int] = field(default_factory=list)

    @property
    def active(self) -> bool:
        return any(v is not None for v in (self.inning_min, self.inning_max, self.diff_min, self.diff_max)) or bool(self.seasons)

    def apply(self, df: pd.DataFrame) -> pd.DataFrame:
        m = pd.Series(True, index=df.index)
        if self.inning_min is not None:
            m &= df["inning"] >= self.inning_min
        if self.inning_max is not None:
            m &= df["inning"] <= self.inning_max
        if self.diff_min is not None:
            m &= df["score_diff"] >= self.diff_min
        if self.diff_max is not None:
            m &= df["score_diff"] <= self.diff_max
        if self.seasons:
            m &= df["season"].isin(self.seasons)
        return df[m]

    def describe(self) -> str:
        parts = []
        if self.inning_min is not None or self.inning_max is not None:
            parts.append(f"局數 {self.inning_min or 1}–{self.inning_max or '∞'}")
        if self.diff_min is not None or self.diff_max is not None:
            lo = "−∞" if self.diff_min is None else f"{self.diff_min:+d}"
            hi = "+∞" if self.diff_max is None else f"{self.diff_max:+d}"
            parts.append(f"分差 {lo} 到 {hi}")
        if self.seasons:
            parts.append("賽季 " + "/".join(map(str, self.seasons)))
        return "、".join(parts) if parts else "全部"


def mean_se(x: pd.Series) -> dict:
    n = int(len(x))
    if n == 0:
        return {"n": 0, "mean": None, "se": None}
    sd = float(x.std(ddof=1)) if n > 1 else float("nan")
    return {
        "n": n,
        "mean": round(float(x.mean()), 4),
        "se": round(sd / np.sqrt(n), 4) if n > 1 else None,
    }


def sample_note(n: int) -> str | None:
    if n < TINY_SAMPLE:
        return "資料不足"
    if n < LOW_SAMPLE:
        return "樣本偏少"
    return None


def prepare_state(df: pd.DataFrame, outs: int, bases: int) -> pd.DataFrame:
    return df[(df["outs"] == outs) & (df["bases"] == bases) & df["valid_for_re"]]


def by_category(state: pd.DataFrame) -> list[dict]:
    n = len(state)
    rows = []
    for cat in CATEGORY_ORDER:
        sub = state[state["category"] == cat]
        if sub.empty:
            continue
        rows.append(
            {
                "category": cat,
                "n": int(len(sub)),
                "pct": round(len(sub) / n, 4),
                "mean_runs_remaining": round(float(sub["runs_remaining"].mean()), 4),
                "mean_runs_on_play": round(float(sub["runs_on_play"].mean()), 4),
                "mean_runs_after": round(float(sub["runs_after"].mean()), 4),
                "note": sample_note(len(sub)),
            }
        )
    return rows


def transitions(state: pd.DataFrame, re_lookup: dict, top: int = 8) -> list[dict]:
    n = len(state)
    counts = state.groupby("next_state").agg(n=("runs_after", "size"), mean_runs_after=("runs_after", "mean"), mean_runs_on_play=("runs_on_play", "mean"))
    counts = counts.sort_values("n", ascending=False).head(top)
    rows = []
    for key, r in counts.iterrows():
        if key == "half_end":
            label, re_v = "半局結束", 0.0
        else:
            o, b = map(int, key.split("-"))
            label, re_v = state_label(o, b), re_lookup.get((o, b))
        rows.append(
            {
                "next_state": key,
                "label": label,
                "n": int(r.n),
                "pct": round(r.n / n, 4),
                "mean_runs_on_play": round(float(r.mean_runs_on_play), 4),
                "mean_runs_after": round(float(r.mean_runs_after), 4),
                "next_state_RE": None if re_v is None else round(float(re_v), 4),
            }
        )
    return rows


def bunt_compare(state: pd.DataFrame) -> dict:
    with_b = mean_se(state.loc[state["bunt"], "runs_remaining"])
    without = mean_se(state.loc[~state["bunt"], "runs_remaining"])
    diff = se_diff = None
    if with_b["n"] > 1 and without["n"] > 1:
        diff = round(with_b["mean"] - without["mean"], 4)
        se_diff = round(float(np.sqrt(with_b["se"] ** 2 + without["se"] ** 2)), 4)
    return {
        "with_bunt_code": with_b,
        "without_bunt_code": without,
        "diff": diff,
        "se_diff": se_diff,
        "z": round(diff / se_diff, 2) if diff is not None and se_diff else None,
        "note": sample_note(min(with_b["n"], without["n"])),
        "definition": "pitchCodes 出現 BUNT / TRY_BUNT / FOUL_BUNT 即視為「有觸擊代碼」；不代表戰術意圖，也不代表觸擊成功。",
    }


def bunt_by_result(state: pd.DataFrame) -> list[dict]:
    b = state[state["bunt"]]
    n = len(b)
    if n == 0:
        return []
    g = b.groupby(b["result"].replace("", "(無結果)")).agg(n=("runs_remaining", "size"), mean_runs_remaining=("runs_remaining", "mean"))
    g = g.sort_values("n", ascending=False)
    return [
        {"result": k, "n": int(r.n), "pct": round(r.n / n, 4), "of": n, "mean_runs_remaining": round(float(r.mean_runs_remaining), 4)}
        for k, r in g.iterrows()
    ]


@lru_cache(maxsize=1)
def re_lookup_all() -> dict:
    v = valid_obs()
    return v.groupby(["outs", "bases"])["runs_remaining"].mean().to_dict()


def analyze(outs: int, bases: int, filters: Filters | None = None) -> dict:
    if not 0 <= outs <= 2 or not 0 <= bases <= 7:
        raise ValueError("outs 必須為 0–2，bases 必須為 0–7")
    filters = filters or Filters()
    df = read_observations()
    state = prepare_state(df, outs, bases)
    re_main = mean_se(state["runs_remaining"])
    by_season = {int(s): mean_se(sub["runs_remaining"]) for s, sub in state.groupby("season")}
    lookup = re_lookup_all()

    cats = by_category(state)
    # 一致性檢查：各類別樣本總和 = n，類別加權平均 = RE
    total_n = sum(c["n"] for c in cats)
    weighted = sum(c["n"] * c["mean_runs_remaining"] for c in cats) / total_n if total_n else None
    consistency = {
        "category_n_sum_matches": total_n == re_main["n"],
        "weighted_mean_matches": weighted is not None and abs(weighted - re_main["mean"]) < 1e-3,
    }

    result = {
        "state": {"outs": outs, "bases": bases, "label": state_label(outs, bases), "bases_label": BASES_LABEL[bases]},
        "run_expectancy": {**re_main, "by_season": by_season, "note": sample_note(re_main["n"])},
        "outcomes": cats,
        "transitions": transitions(state, lookup),
        "bunt_comparison": bunt_compare(state),
        "bunt_attempt_results": bunt_by_result(state),
        "consistency": consistency,
    }

    if filters.active:
        sub = filters.apply(state)
        result["filtered"] = {
            "filters": filters.describe(),
            "run_expectancy": {**mean_se(sub["runs_remaining"]), "note": sample_note(len(sub))},
            "outcomes": by_category(sub) if len(sub) else [],
            "bunt_comparison": bunt_compare(sub) if len(sub) else None,
            "caveat": "條件篩選後為描述性子集合，樣本會大幅縮小；不是勝率模型，也不能直接當成戰術建議。",
        }
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description="指定情境的歷史分析")
    ap.add_argument("--outs", type=int, default=0)
    ap.add_argument("--bases", type=int, default=1)
    args = ap.parse_args(argv)
    print(json.dumps(analyze(args.outs, args.bases), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
