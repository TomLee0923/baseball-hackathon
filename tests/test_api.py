"""API 與資料快照測試：需要先跑過資料流程（data/processed 存在）。
固定數字對應初審提案與技術報告；資料或口徑更新時要一起更新。"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

pytestmark = pytest.mark.skipif(
    not (ROOT / "data/processed/re_observations.csv").exists(), reason="尚未產生 data/processed"
)


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    import main

    return TestClient(main.app)


def test_meta(client):
    m = client.get("/api/meta").json()
    assert m["n_games"] == 1380
    assert m["games_by_season"] == {"2023": 300, "2024": 360, "2025": 360, "2026": 360}
    assert m["n_valid_observations"] == 104484
    assert m["n_incomplete_half_innings"] == 121
    assert m["min_cell_n"] == 238


def test_re_table(client):
    cells = {(c["outs"], c["bases"]): c for c in client.get("/api/re-table").json()["cells"]}
    assert len(cells) == 24
    assert cells[(0, 1)]["n"] == 6346 and cells[(0, 1)]["RE"] == pytest.approx(0.797, abs=5e-4)
    assert cells[(0, 7)]["RE"] == pytest.approx(2.3125, abs=5e-4)
    assert cells[(2, 0)]["RE"] == pytest.approx(0.083, abs=5e-4)
    assert sum(c["n"] for c in cells.values()) == 104484


def test_scenario_fixed_case(client):
    r = client.post("/api/scenario", json={"inning": 8, "score_diff": -1, "outs": 0, "runner_on_first": True}).json()
    assert r["state"]["bases"] == 1
    assert r["run_expectancy"]["n"] == 6346
    assert r["run_expectancy"]["se"] == pytest.approx(0.016, abs=5e-4)
    assert r["run_expectancy"]["by_season"]["2025"]["mean"] == pytest.approx(0.749, abs=5e-4)
    assert r["outcomes"][0]["category"] == "一般出局" and r["outcomes"][0]["n"] == 2371
    bc = r["bunt_comparison"]
    assert bc["with_bunt_code"]["n"] == 1261 and bc["without_bunt_code"]["n"] == 5085
    assert bc["diff"] == pytest.approx(-0.044, abs=5e-4)
    assert r["context"]["used_in_calculation"] is False
    assert all(r["consistency"].values())


def test_inning_and_diff_do_not_change_re(client):
    a = client.post("/api/scenario", json={"inning": 1, "score_diff": 5, "outs": 1, "runner_on_second": True}).json()
    b = client.post("/api/scenario", json={"inning": 9, "score_diff": -3, "outs": 1, "runner_on_second": True}).json()
    assert a["run_expectancy"] == b["run_expectancy"]


def test_filters_shrink_sample(client):
    r = client.post("/api/scenario", json={"outs": 0, "runner_on_first": True, "filters": {"inning_min": 7, "diff_min": -1, "diff_max": 0}}).json()
    assert 0 < r["filtered"]["run_expectancy"]["n"] < 6346
    assert r["run_expectancy"]["n"] == 6346


def test_invalid_input(client):
    assert client.post("/api/scenario", json={"outs": 3}).status_code == 422
    assert client.post("/api/scenario", json={"filters": {"inning_min": 9, "inning_max": 3}}).status_code == 422


def test_low_sample_note(client):
    r = client.post("/api/scenario", json={"outs": 0, "runner_on_first": True}).json()
    other = [c for c in r["outcomes"] if c["category"] == "其他"][0]
    assert other["note"] == "資料不足"


def test_tactics(client):
    r = client.post("/api/tactics", json={"outs": 0, "runner_on_first": True}).json()
    keys = [o["key"] for o in r["options"]]
    assert keys == ["normal", "bunt", "steal"]
    steal = r["options"][2]
    assert steal["model"]["p_star"] == pytest.approx(0.678, abs=1e-3)
    bunt = r["options"][1]
    assert bunt["model"]["ideal_sacrifice_value"] == pytest.approx(0.655, abs=1e-3)
    loaded = client.post("/api/tactics", json={"outs": 2, "runner_on_first": True, "runner_on_second": True, "runner_on_third": True}).json()
    assert loaded["options"][2]["available"] is True and loaded["options"][2]["name"] == "三壘跑者盜本壘"
    empty = client.post("/api/tactics", json={"outs": 0, "runner_on_first": False}).json()
    assert empty["options"][2]["available"] is False


def test_steals(client):
    s = client.get("/api/steals").json()
    assert s["counts"] == {"SB": 1840, "CS": 816, "CS_E": 6, "PO": 116}
    assert s["overall_rate"] == pytest.approx(0.691, abs=5e-4)
    assert s["validation"]["match_rate"] > 0.95
    assert s["reconstruction_rate"] > 0.9


def test_quality_and_bunts(client):
    q = client.get("/api/quality").json()
    assert q["record_type_counts"]["plate_appearance"] == 104581
    assert q["source_comparison"]["weighted_ratio"] == pytest.approx(0.904, abs=1e-3)
    assert {h["id"] for h in q["hypotheses"]} >= {"H1", "H5", "H6", "H7"}
    assert len(client.get("/api/bunts").json()) == 24


def test_legacy_endpoints(client):
    assert client.get("/re-table").status_code == 200
    assert client.post("/scenario", json={}).status_code == 200


# ---------- 勝率模型 ----------
def test_win_prob_basic(client):
    r = client.post("/api/win-prob", json={"inning": 9, "half": "bottom", "score_diff": 0, "outs": 0}).json()
    b = r["win_prob"]["batting"]
    assert b["win"] + b["tie"] + b["loss"] == pytest.approx(1, abs=1e-3)
    assert 0.55 < b["win"] < 0.7  # 9 局下同分、主隊進攻
    assert r["description"].startswith("第 9 局下半")


def test_win_prob_monotonic_in_score(client):
    vals = [client.post("/api/win-prob", json={"inning": 7, "half": "top", "score_diff": d, "outs": 1}).json()["baseline"]["W"]
            for d in range(-3, 4)]
    assert all(a < b for a, b in zip(vals, vals[1:]))


def test_win_prob_game_over_rejected(client):
    assert client.post("/api/win-prob", json={"inning": 9, "half": "bottom", "score_diff": 1}).status_code == 422
    assert client.post("/api/win-prob", json={"inning": 13}).status_code == 422


def test_steal_breakeven_lower_late_and_close(client):
    r = client.post("/api/win-prob", json={"inning": 9, "half": "bottom", "score_diff": 0, "outs": 0, "runner_on_first": True}).json()
    steal = [o for o in r["options"] if o["key"] == "steal"][0]["model"]
    assert steal["p_star_re"] == pytest.approx(0.678, abs=1e-3)
    assert steal["p_star_wp"] < steal["p_star_re"] - 0.05


def test_wp_table_and_grid(client):
    t = client.get("/api/wp-table", params={"half": "top"}).json()
    assert len(t["rows"]) == 12 and len(t["diffs"]) == 11
    g = client.get("/api/wp-steal-grid").json()
    assert len(g["rows"]) == 18


def test_wp_validation(client):
    v = client.get("/api/wp-validation").json()["validation"]
    o = v["overall"]
    assert o["model"]["brier"] < o["constant"]["brier"]
    assert o["model"]["n"] == o["source_homeWE"]["n"] > 70000
    assert v["model_vs_source"]["ci_high"] < 0  # 交叉驗證下模型比 homeWE 準
    q = client.get("/api/quality").json()
    assert [h for h in q["hypotheses"] if h["id"] == "H8"][0]["status"] == "已建立"


def test_frontend_revalidates(client):
    r = client.get("/assets/app.js")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
    html = client.get("/").text
    assert "assets/app.js?v=" in html and "assets/styles.css?v=" in html


# ---------- 特化模式（陳晨威） ----------
def test_players_profile_matches_rebas(client):
    p = client.get("/api/players").json()["players"][0]
    assert p["name"] == "陳晨威" and p["bats"] == "L"
    s = {x["season"]: x for x in p["seasons"]}
    # 逐打席資料算出的三圍要和 Rebas 球員頁一致
    assert (s[2023]["AVG"], s[2023]["OBP"], s[2023]["SLG"]) == (0.254, 0.318, 0.352)
    assert (s[2024]["AVG"], s[2024]["OBP"], s[2024]["SLG"]) == (0.295, 0.338, 0.446)
    assert (s[2025]["AVG"], s[2025]["OBP"], s[2025]["SLG"]) == (0.307, 0.366, 0.411)
    assert (s[2026]["PA"], s[2026]["AVG"], s[2026]["OBP"], s[2026]["SLG"]) == (411, 0.304, 0.361, 0.416)
    mix = p["batting"]["mix"]
    for k in ("any", "R", "L"):
        assert sum(mix[k]) == pytest.approx(1, abs=1e-4)
    assert p["batting"]["n_pa"] > 1800 and p["check_2026"]["PA"] == 411
    assert p["backtest"]["predicted_per_pa"] > 0 and p["backtest"]["actual_per_pa"] > 0


def test_league_average_player_changes_nothing():
    import players
    import wp_tactics as wt
    lm = players.profile()["batting"]["league_mix"]
    for case in [(8, 0, 0, 1, -1), (9, 1, 1, 3, 0), (3, 1, 2, 7, 2)]:
        d = wt.batter_delta(*case, True, lm, lm, 1.0)
        assert d["dW"] == pytest.approx(0, abs=1e-12) and d["dRE"] == pytest.approx(0, abs=1e-12)


def test_run_bonus_only_adds_value():
    import players
    import wp_tactics as wt
    lm = players.profile()["batting"]["league_mix"]
    s_or = players.profile()["steal"]["odds_ratio"]
    assert s_or > 1
    for case in [(8, 0, 0, 0, -1), (9, 1, 1, 0, 0), (3, 1, 2, 2, 2)]:
        d = wt.batter_delta(*case, True, lm, lm, 1.0, s_or)
        assert d["dW"] >= 0 and d["dRE"] >= 0


def test_backtest_matches_rebas_pa_counts():
    import wp_tactics as wt
    bt = wt.player_backtest()
    pa = {r["season"]: r["rebas_pa"] for r in bt["by_season"]}
    assert pa == {2023: 448, 2024: 528, 2025: 479, 2026: 411}  # 和 Rebas 球員頁打席數一致
    assert sum(r["predicted"] for r in bt["by_season"]) == pytest.approx(bt["predicted_total"], abs=0.5)


def test_player_mode_win_prob(client):
    body = {"inning": 9, "half": "bottom", "score_diff": -1, "outs": 0, "runner_on_first": True, "runner_on_second": True}
    gen = client.post("/api/win-prob", json=body).json()
    bat = client.post("/api/win-prob", json={**body, "player": "chen_chenwei", "role": "batter"}).json()
    run = client.post("/api/win-prob", json={**body, "player": "chen_chenwei", "role": "runner"}).json()
    assert "player" not in gen
    pl = bat["player"]
    assert pl["W_player"] > pl["W_league"]  # 他比聯盟平均打者好
    gb = {o["key"]: o for o in gen["options"]}["bunt"]["model"]
    bb = {o["key"]: o for o in bat["options"]}["bunt"]["model"]
    assert bb["p_star_wp"] > bb["p_star_wp_league_same"]  # 打者越好，短打門檻越高（同一套三種結果算法比較）
    assert bb["player_better"] > 0 and bb["W_hit"] > bb["ideal_value"]  # 短打上壘比犧牲成功更好
    assert bb["p_star_wp_league"] == gb["p_star_wp"]
    rs = {o["key"]: o for o in run["options"]}["steal"]["model"]
    assert rs["p_used"] > rs["p_used_league"]  # 他盜壘比聯盟平均好
    assert run["baseline"]["W"] == gen["baseline"]["W"]
    lefty = client.post("/api/win-prob", json={**body, "player": "chen_chenwei", "pitcher_hand": "L"}).json()["player"]
    righty = client.post("/api/win-prob", json={**body, "player": "chen_chenwei", "pitcher_hand": "R"}).json()["player"]
    assert righty["dW"] > lefty["dW"]
    assert client.post("/api/win-prob", json={**body, "player": "nobody"}).status_code == 422
