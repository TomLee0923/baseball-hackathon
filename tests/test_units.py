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
    assert steal_option(0) is None and steal_option(7) is None
