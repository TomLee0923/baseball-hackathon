"""離線版勝率模型（frontend/assets/wp-lite.js）必須與 Python 版結果一致。需要 Node.js；沒有就跳過。"""
import json
import random
import shutil
import subprocess
from pathlib import Path

import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import wp_tactics as wt  # noqa: E402
NODE = shutil.which("node")


def _cases(n=60, seed=7):
    rng = random.Random(seed)
    cases = [(9, 1, 0, 1, 0, True), (8, 0, 0, 1, -1, True), (9, 1, 0, 3, -1, True), (10, 0, 0, 2, 0, True),
             (10, 0, 0, 2, 0, False), (12, 1, 2, 0, 0, True), (1, 0, 0, 0, 0, True), (9, 0, 2, 7, -3, False)]
    while len(cases) < n:
        inning, half = rng.randint(1, 12), rng.randint(0, 1)
        sd = rng.randint(-6, 6)
        if half == 1 and inning >= 9 and sd > 0:
            continue
        cases.append((inning, half, rng.randint(0, 2), rng.randint(0, 7), sd, rng.random() < 0.7))
    return cases


def _player_cases():
    rng = random.Random(11)
    out = [(9, 1, 0, 6, 0, True, "chen_chenwei", "batter", "any"), (9, 1, 0, 2, -1, True, "chen_chenwei", "runner", "any"),
           (7, 0, 1, 4, -1, True, "chen_chenwei", "batter", "R"), (8, 1, 0, 7, 0, True, "chen_chenwei", "batter", "any")]
    for c in _cases(40, seed=13):
        role = rng.choice(["batter", "runner"])
        out.append((*c, "chen_chenwei", role, rng.choice(["any", "R", "L"]) if role == "batter" else "any"))
    return out


@pytest.mark.skipif(NODE is None, reason="需要 Node.js")
@pytest.mark.parametrize("mode", ["general", "player"])
def test_wp_lite_matches_python(tmp_path, mode):
    cases = _cases() if mode == "general" else _player_cases()
    bundle = tmp_path / "bundle.json"
    bundle.write_text(json.dumps(wt.static_bundle(), ensure_ascii=False), encoding="utf-8")
    script = tmp_path / "run.js"
    script.write_text(
        "const W = require(%s); const fs = require('fs');\n"
        "const m = W.create(JSON.parse(fs.readFileSync(%s, 'utf8')));\n"
        "const cases = %s;\n"
        "console.log(JSON.stringify(cases.map(c => m.compare(...c))));\n"
        % (json.dumps(str(ROOT / "frontend/assets/wp-lite.js")), json.dumps(str(bundle)), json.dumps(cases)),
        encoding="utf-8")
    js = json.loads(subprocess.run([NODE, str(script)], capture_output=True, text=True, check=True).stdout)
    for c, j in zip(cases, js):
        py = wt.compare(*c)
        assert j["baseline"]["W"] == pytest.approx(py["baseline"]["W"], abs=2e-4), c
        assert j["win_prob"]["batting"] == pytest.approx(py["win_prob"]["batting"], abs=2e-4), c
        jo = {o["key"]: o for o in j["options"]}
        for o in py["options"]:
            q = jo[o["key"]]
            assert q["available"] == o["available"], c
            for k in ("value", "delta", "n"):
                if k in o.get("history", {}):
                    assert q["history"][k] == pytest.approx(o["history"][k], abs=2e-4), (c, o["key"], k)
            for k, v in o.get("model", {}).items():
                if isinstance(v, float):
                    assert q["model"][k] == pytest.approx(v, abs=3e-4), (c, o["key"], k)
                else:
                    assert q["model"][k] == v, (c, o["key"], k)
        if "player" in py:
            for k, v in py["player"].items():
                assert j["player"][k] == (pytest.approx(v, abs=3e-4) if isinstance(v, float) else v), (c, k)
        assert len(j["reading"]) == len(py["reading"]), c
        for a, b in zip(j["reading"], py["reading"]):
            if "%" not in b:
                assert a == b, c
