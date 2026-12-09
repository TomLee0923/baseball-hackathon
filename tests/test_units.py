"""單元測試：只用合成資料，不需要原始比賽檔。"""
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from common import as_int, bases_code, bases_tuple, state_label  # noqa: E402
from data_processor import classify_record, extract_rows, make_game_id, quality_flags  # noqa: E402
from re_engine import build_observations, compute_re_table  # noqa: E402
from scenario import categorize, has_bunt_code  # noqa: E402
from steals import _candidates, breakeven, wilson  # noqa: E402
from tactics import advance_all, steal_option  # noqa: E402


@pytest.mark.parametrize("b1,b2,b3,code", [
    (0, 0, 0, 0), (1, 0, 0, 1), (0, 1, 0, 2), (1, 1, 0, 3), (0, 0, 1, 4), (1, 0, 1, 5), (0, 1, 1, 6), (1, 1, 1, 7),
])
def test_bases_code_roundtrip(b1, b2, b3, code):
    assert bases_code(b1, b2, b3) == code
    assert bases_tuple(code) == (bool(b1), bool(b2), bool(b3))


def test_state_label():
    assert state_label(0, 5) == "0 出局・一、三壘有人"


@pytest.mark.parametrize("v,expect", [("3", 3), (2, 2), ("", None), (None, None), ("x", None), ("1.0", 1)])
def test_as_int(v, expect):
    assert as_int(v) == expect


@pytest.mark.parametrize("res,cat", [
    ("1B", "安打"), ("HR", "安打"), ("uBB", "保送／觸身"), ("SO", "三振"), ("GIDP", "雙殺／三殺"),
    ("SH", "犧牲觸擊"), ("SH_FC", "犧牲觸擊"), ("SH_E", "失誤"), ("H", "其他"), ("", "無打席結果"), ("SF", "一般出局"),
])
def test_categorize(res, cat):
    assert categorize(res) == cat


def test_has_bunt_code():
    assert has_bunt_code(json.dumps(["B", "FOUL_BUNT"]))
    assert has_bunt_code(json.dumps(["TRY_BUNT"]))
    assert not has_bunt_code(json.dumps(["B", "S", "H"]))
    assert not has_bunt_code("not json")


def _ev(t="PITCH", runners=None):
    return {"type": t, "runners": runners or []}


def test_classify_record():
    assert classify_record({"events": [], "result": ""}) == "tiebreak_runner_placeholder"
    assert classify_record({"events": [_ev("SUB")], "result": ""}) == "substitution_only"
    assert classify_record({"events": [_ev()], "result": "SO"}) == "plate_appearance"
    cs = _ev(runners=[{"type": "CS", "isOut": True}])
    assert classify_record({"events": [cs], "result": "", "outs": 2}) == "baserunning_inning_end"
    assert classify_record({"events": [_ev()], "result": "", "outs": 0}) == "game_ended_mid_pa"


def test_quality_flags():
    assert "outs_out_of_range" in quality_flags({"outs": 3, "bases": 0, "inning": 1, "events": [], "awayScores": 0, "homeScores": 0, "result": "SO"})
    assert "missing_bases" in quality_flags({"outs": 0, "inning": 1, "events": [], "awayScores": 0, "homeScores": 0, "result": "SO"})
    assert quality_flags({"outs": 0, "bases": 0, "inning": 1, "events": [], "awayScores": 0, "homeScores": 0, "result": "SO"}) == []


def test_make_game_id():
    assert make_game_id({"seasonId": "CPBL-2024-xa", "seq": 57}) == "CPBL-2024-xa-57"
    with pytest.raises(Exception):
        make_game_id({"seq": 1})


def _pa(inning, outs, bases, a, h, eo, eb, ea, eh, result="GO", events=None):
    return {
        "inning": inning, "outs": outs, "bases": bases, "awayScores": a, "homeScores": h,
        "endOuts": eo, "endBases": eb, "endAwayScores": ea, "endHomeScores": eh,
        "result": result, "events": events or [_ev()], "pitchCodes": ["H"],
    }


def _synthetic_game():
    """一局：客隊 2 分（安打、全壘打、三出局）；主隊 0 分；第二局客隊打到一半結束（不完整）。"""
    away = [
        _pa(1, 0, 0, 0, 0, 0, 1, 0, 0, "1B"),
        _pa(1, 0, 1, 0, 0, 0, 0, 2, 0, "HR"),
        _pa(1, 0, 0, 2, 0, 1, 0, 2, 0, "SO"),
        _pa(1, 1, 0, 2, 0, 2, 0, 2, 0, "GO"),
        _pa(1, 2, 0, 2, 0, 3, 0, 2, 0, "FO"),
        _pa(2, 0, 0, 2, 0, 1, 0, 2, 0, "GO"),
    ]
    home = [
        _pa(1, 0, 0, 2, 0, 1, 0, 2, 0, "SO"),
        _pa(1, 1, 0, 2, 0, 2, 0, 2, 0, "SO"),
        _pa(1, 2, 0, 2, 0, 3, 0, 2, 0, "SO"),
    ]
    return {"seasonId": "CPBL-2099-zz", "seq": 1, "date": "2099-04-01", "awayTeam": "A", "homeTeam": "H",
            "awayPAList": away, "homePAList": home}


def test_synthetic_re_pipeline():
    game = _synthetic_game()
    rows, _ = extract_rows(game, make_game_id(game), "x.json")
    pa = pd.DataFrame(rows)
    obs = build_observations(pa)
    top1 = obs[(obs.team_side == "away") & (obs.inning == 1)]
    assert list(top1["runs_remaining"]) == [2, 2, 0, 0, 0]
    assert top1["complete"].all()
    assert list(top1["runs_on_play"]) == [0, 2, 0, 0, 0]
    top2 = obs[(obs.team_side == "away") & (obs.inning == 2)]
    assert not top2["complete"].any()  # 不完整半局不納入
    t = compute_re_table(obs)
    cell = t[(t.outs == 0) & (t.bases == 0)].iloc[0]
    # 0 出局無人：客隊 1 局首打席 2 分、全壘打後 0 分、主隊首打席 0 分
    assert cell.n == 3
    assert cell.RE == pytest.approx(2 / 3)


def test_steal_candidates():
    assert _candidates(1, ["SB"]) == [{"after_bases": 2, "outs_added": 0, "runs": 0, "target": "2B", "from_base": 1}]
    assert _candidates(1, ["CS"])[0]["after_bases"] == 0
    assert _candidates(4, ["SB"])[0]["runs"] == 1
    assert len(_candidates(5, ["SB"])) == 2  # 一三壘單一 SB：有歧義
    assert _candidates(3, ["SB", "SB"])[0]["after_bases"] == 6
    assert _candidates(0, ["SB"]) == []


def test_breakeven_formula():
    re = {(0, 1): 0.810, (0, 2): 1.079, (1, 0): 0.242}
    b = breakeven(re, 0, 1, (0, 2), (1, 0))
    assert b["p_star"] == pytest.approx((0.810 - 0.242) / (1.079 - 0.242), abs=1e-4)


def test_wilson():
    lo, hi = wilson(50, 100)
    assert lo < 0.5 < hi
    assert wilson(0, 0) == (None, None)


def test_advance_and_steal_option():
    assert advance_all(1) == (2, 0)
    assert advance_all(3) == (6, 0)
    assert advance_all(5) == (2, 1)
    assert steal_option(1)["success_bases"] == 2
    assert steal_option(5)["success_bases"] == 6 and steal_option(5)["fail_bases"] == 4
    assert steal_option(3)["success_bases"] == 5
    assert steal_option(6)["runs"] == 1
    assert steal_option(0) is None
    assert steal_option(7) == {"target": "HOME", "label": "三壘跑者盜本壘", "success_bases": 3, "fail_bases": 3, "runs": 1}


# ---------- 勝率模型（合成得分分布） ----------
import numpy as np  # noqa: E402

import win_prob as wpm  # noqa: E402
from wp_eval import fit_logistic  # noqa: E402


def _const_dists(p_score: float, tiebreak_p: float | None = None) -> dict:
    """每個局面都「得 1 分機率 p_score、否則 0 分」的合成分布。"""
    d = {}
    for side in ("away", "home", "all"):
        for o in range(3):
            for b in range(8):
                p = tiebreak_p if (tiebreak_p is not None and (o, b) == (0, 2)) else p_score
                arr = np.zeros(wpm.R_MAX + 1)
                arr[0], arr[1] = 1 - p, p
                d[(side, o, b)] = arr
    return d


def test_wp_never_scoring_goes_to_tie():
    m = wpm.WinProbModel(_const_dists(0.0), wpm.Rules(tiebreak_from=None))
    assert m.start(1, wpm.TOP, 0) == (0.0, 1.0)
    assert m.start(5, wpm.TOP, 2) == (1.0, 0.0)  # 主隊領先 2、之後都不得分 → 主勝


def test_wp_rules_end_of_game():
    m = wpm.WinProbModel(_const_dists(0.3), wpm.Rules(tiebreak_from=None))
    assert m.after_half(9, wpm.TOP, 1) == (1.0, 0.0)       # 9 局上結束主隊領先：不打下半
    assert m.after_half(9, wpm.BOTTOM, -1) == (0.0, 0.0)   # 9 局下結束仍落後：客勝
    assert m.after_half(12, wpm.BOTTOM, 0) == (0.0, 1.0)   # 12 局同分：和局
    assert m.after_play(9, wpm.BOTTOM, 1, 0, 0, runs=1) == (1.0, 0.0)  # 再見


def test_wp_bottom_ninth_tied_closed_form():
    p = 0.3
    m = wpm.WinProbModel(_const_dists(p), wpm.Rules(tiebreak_from=None, max_inning=9))
    w, t = m.start(9, wpm.BOTTOM, 0)
    assert w == pytest.approx(p) and t == pytest.approx(1 - p)


def test_wp_symmetry_and_monotonic():
    m = wpm.WinProbModel(_const_dists(0.25), wpm.Rules(tiebreak_from=None))
    w, t = m.start(1, wpm.TOP, 0)
    assert 0 < t < 1 and w + t <= 1
    vals = [sum(m.start(6, wpm.TOP, d)[k] * c for k, c in ((0, 1), (1, 0.5))) for d in range(-3, 4)]
    assert all(a < b for a, b in zip(vals, vals[1:]))


def test_wp_tiebreak_reduces_ties():
    no_tb = wpm.WinProbModel(_const_dists(0.2), wpm.Rules(tiebreak_from=None))
    tb = wpm.WinProbModel(_const_dists(0.2, tiebreak_p=0.6), wpm.Rules(tiebreak_from=10))
    assert tb.start(10, wpm.TOP, 0)[1] < no_tb.start(10, wpm.TOP, 0)[1]
    assert tb.start_state(10) == (0, 2) and tb.start_state(9) == (0, 0)


def test_run_distributions_shrinkage():
    rows = []
    for o in range(3):
        for b in range(8):
            rows += [{"team_side": "away", "outs": o, "bases": b, "runs_remaining": 0}] * 50
            rows += [{"team_side": "home", "outs": o, "bases": b, "runs_remaining": 1}] * 50
    d = wpm.run_distributions(pd.DataFrame(rows), shrink=50)
    assert d[("all", 0, 0)][:2] == pytest.approx([0.5, 0.5])
    assert d[("away", 0, 0)][0] == pytest.approx(0.75)  # (50 + 50×0.5) / 100
    assert all(abs(v.sum() - 1) < 1e-9 for v in d.values())


def test_fit_logistic_recovers_params():
    rng = np.random.default_rng(0)
    z = rng.normal(size=20000)
    y = (rng.random(20000) < 1 / (1 + np.exp(-(1.3 * z + 0.2)))).astype(float)
    a, b = fit_logistic(z, y)
    assert a == pytest.approx(1.3, abs=0.06) and b == pytest.approx(0.2, abs=0.05)


def test_squeeze_walkoff_reaches_certain_win():
    """10 局下同分、無人出局三壘有人：理想犧牲＝跑者回來得分、再見贏球，勝率應為 100%，
    且起點 W0 加上變化量剛好等於成功後的勝率（同一個基準：勝＋半和）。"""
    import wp_tactics
    r = wp_tactics.compare(10, 1, 0, 4, 0)
    b = next(o for o in r["options"] if o["key"] == "bunt")
    m = b["model"]
    assert m["ideal_runs"] == 1
    assert m["ideal_value"] == 1.0
    assert abs(r["baseline"]["W"] + m["ideal_delta"] - m["ideal_value"]) < 1e-3
    assert abs(r["win_prob"]["batting"]["value"] - r["baseline"]["W"]) < 1e-3


def test_bunt_breakeven_and_squeeze_label():
    """短打要把失敗算進來：9 局下落後 1 分、無人出局一二壘，成功率（犧牲成功＋點進場上壘；改打的結果算在失敗平均）要約 46% 才划算；
    三壘有人時改稱搶分短打。"""
    import tactics
    import wp_tactics
    r = wp_tactics.compare(9, 1, 0, 3, -1)
    m = next(o for o in r["options"] if o["key"] == "bunt")["model"]
    assert m["p_star_wp"] == pytest.approx(0.456, abs=0.005)
    assert m["expected_value"] > r["baseline"]["W"]  # 以歷史成功率短打，贏球機會高於正常打擊
    assert m["fail_value"] < r["baseline"]["W"] < m["ideal_value"]
    rates = tactics.bunt_success_rates()
    assert rates[1]["n"] == 1410 and rates[1]["pct_ideal"] == pytest.approx(0.550, abs=0.002)
    assert rates[3]["pct"] == pytest.approx(0.560, abs=0.002)
    assert rates[6]["k_better"] == 3  # 二三壘：15 次裡點進場後沒出局只有 3 次（改打的安打不算）
    assert tactics.bunt_label(7).startswith("搶分短打") and tactics.bunt_label(1) == "短打（犧牲觸擊）"


def test_steal_base_p_shrinks_small_samples():
    from src.wp_tactics import steal_base_p
    big = {"success": {"k": 30, "n": 40}, "league_same_target": {"k": 70, "n": 100}}
    assert steal_base_p(big) == 0.75
    small = {"success": {"k": 1, "n": 3}, "league_same_target": {"k": 63, "n": 91}}
    p = steal_base_p(small)
    assert 1 / 3 < p < 63 / 91  # 往局面實際紀錄拉，但仍以聯盟同類為主
