"""全面健檢：所有局數、上下半、比分、出局、壘包，通用與特化（打者、跑者）都要：
- 「現在建議」一定有建議（至少有正常打擊），且所有贏球機會在 0–100% 之間
- 各選項的期望值、成功率不是 NaN、不超出 0–100%
- 樣本規則：通用模式不把樣本不足（< 30）的盜壘／短打列入主建議
需要 Node.js；沒有就跳過。"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import wp_tactics as wt  # noqa: E402

NODE = shutil.which("node")

SCRIPT = r"""
const W = require(%(wpl)s), S = require(%(summ)s), fs = require('fs');
const m = W.create(JSON.parse(fs.readFileSync(%(bundle)s, 'utf8')));
const bad = []; let count = 0;
const in01 = (x) => typeof x === 'number' && isFinite(x) && x >= -1e-9 && x <= 1 + 1e-9;
const modes = [[null, null], ['chen_chenwei', 'batter'], ['chen_chenwei', 'runner']];
for (const tb of [true, false]) for (let inning = 1; inning <= 12; inning++) for (const half of [0, 1])
for (let sd = -6; sd <= 6; sd++) for (let outs = 0; outs <= 2; outs++) for (let bases = 0; bases <= 7; bases++) {
  if (half === 1 && inning >= 9 && sd > 0) continue;
  if (!tb && inning < 10) continue;
  for (const [pid, role] of modes) {
    if (role === 'runner' && bases === 0) continue;
    const c = [inning, half, outs, bases, sd, tb, pid, role, 'any'];
    const tag = JSON.stringify(c);
    let r;
    try { r = pid ? m.compare(...c) : m.compare(...c.slice(0, 6)); } catch (e) { bad.push(tag + ' 例外 ' + e.message); continue; }
    count++;
    if (!in01(r.baseline.W)) bad.push(tag + ' baseline.W ' + r.baseline.W);
    for (const o of r.options) {
      const md = o.model || {};
      for (const k of ['expected_value', 'p_used', 'player_success', 'player_ideal', 'player_better', 'W_hit', 'fail_value', 'ideal_value'])
        if (md[k] != null && !in01(md[k])) bad.push(tag + ` ${o.key}.${k} ${md[k]}`);
      for (const k of ['p_star_wp', 'p_star']) if (md[k] != null && !isFinite(md[k])) bad.push(tag + ` ${o.key}.${k} ${md[k]}`);
    }
    const s = S.summarize(r, role);
    if (!s.best || !s.cands.length || s.cands[0].key !== s.best.key) bad.push(tag + ' 沒有建議');
    for (const x of s.cands) if (!in01(x.v)) bad.push(tag + ` 建議 ${x.key} ${x.v}`);
    for (const x of s.skipped) if (x.v != null && !in01(x.v)) bad.push(tag + ` 未列入 ${x.key} ${x.v}`);
    if (!s.cands.some((x) => x.key === 'normal')) bad.push(tag + ' 少了正常打擊');
    {
      const st = r.options.find((x) => x.key === 'steal');
      if (st && st.available && s.cands.some((x) => x.key === 'steal') && st.history.success.n < 30 && st.history.league_same_target.n < 30)
        bad.push(tag + ' 局面和全聯盟都樣本不足的盜壘被列入');
    }
    if (!role) {
      const o = Object.fromEntries(r.options.map((x) => [x.key, x]));
      for (const x of s.cands) {
        if (x.key === 'steal' && o.steal.history.success.n < 30) bad.push(tag + ' 通用模式列入樣本不足的盜壘');
        if (x.key === 'bunt' && (o.bunt.model.success_rate.n || 0) < 30) bad.push(tag + ' 通用模式列入樣本不足的短打');
      }
    }
  }
}
console.log(JSON.stringify({ count, bad: bad.slice(0, 50), nbad: bad.length }));
"""


@pytest.mark.skipif(NODE is None, reason="需要 Node.js")
def test_every_state_has_a_sane_recommendation(tmp_path):
    bundle = tmp_path / "bundle.json"
    bundle.write_text(json.dumps(wt.static_bundle(), ensure_ascii=False), encoding="utf-8")
    script = tmp_path / "health.js"
    script.write_text(SCRIPT % {"wpl": json.dumps(str(ROOT / "frontend/assets/wp-lite.js")),
                                "summ": json.dumps(str(ROOT / "frontend/assets/summary.js")),
                                "bundle": json.dumps(str(bundle))}, encoding="utf-8")
    out = json.loads(subprocess.run([NODE, str(script)], capture_output=True, text=True, check=True, timeout=600).stdout)
    assert out["count"] > 10000
    assert out["nbad"] == 0, out["bad"]


def test_squeeze_is_rare_and_uses_pooled_base():
    """搶分短打（三壘有人）四季很少：各壘況樣本多半不足 30，特化模式改用同類合計當基準。"""
    from src import tactics
    sr = tactics.bunt_success_rates()
    squeeze = sum(sr[b]["n"] for b in (4, 5, 6, 7))
    other = sum(sr[b]["n"] for b in (1, 2, 3))
    assert squeeze * 10 < other
    s6 = tactics.bunt_base_rates(sr[6])
    assert s6.get("shrunk") and 0 < s6["pct"] < 1
    assert tactics.bunt_base_rates(sr[1]) is sr[1]
