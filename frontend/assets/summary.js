/* 「現在建議」的選項比較（純函式，線上版、離線版與自動健檢共用）。
 * 輸入：compare 的結果（通用或特化），role = null（通用）/ "batter" / "runner"。
 * 規則：
 *   - 正常打擊一律列入，所以一定有建議。
 *   - 盜壘：這個局面四季跑過 ≥ 30 次才列入；陳晨威當跑者時，樣本少也用他的盜壘能力列入（加注意）。
 *   - 短打：這個壘況歷史 ≥ 30 次才列入；陳晨威打擊時，樣本少也用他的短打比例列入（加注意）。
 *   - 沒列入的選項，如果有估計值就寫出來（僅供參考）。
 */
(function (root) {
  const MIN_N = 30;
  const shortSteal = (name) => name.replace(/^.*?(盜[二三本]壘)$/, "$1");
  const shortBunt = (name) => (name.startsWith("搶分短打") ? "搶分短打" : "短打");
  const ok = (v) => typeof v === "number" && isFinite(v);

  function summarize(res, role) {
    const o = Object.fromEntries(res.options.map((x) => [x.key, x]));
    const cands = [{ key: "normal", label: "正常打擊", v: res.baseline.W }];
    const skipped = [], notes = [];
    const st = o.steal, bu = o.bunt;
    if (st && st.available && st.model) {
      const n = st.history && st.history.success ? st.history.success.n : 0;
      const label = shortSteal(st.name), v = st.model.expected_value, p = st.model.p_used;
      const L = st.history && st.history.league_same_target ? st.history.league_same_target : { n: 0 };
      const me = role === "runner" && st.model.p_used_league != null;
      if (!ok(v)) skipped.push({ key: "steal", label, n, p: null, v: null });
      else if (n < MIN_N && L.n < MIN_N) skipped.push({ key: "steal", label, n, p: null, v: null, leagueN: L.n });
      else if (n >= MIN_N || me) {
        cands.push({ key: "steal", label, v });
        if (n < MIN_N) notes.push({ key: "steal", label, n, p, who: "runner" });
      } else skipped.push({ key: "steal", label, n, p, v });
    }
    if (bu && bu.available && bu.model) {
      const m = bu.model, sr = m.success_rate || {}, n = sr.n || 0, label = shortBunt(bu.name);
      const me = role === "batter" && m.player_success != null;
      if (me && ok(m.expected_value)) {
        cands.push({ key: "bunt", label, v: m.expected_value });
        if (n < MIN_N) notes.push({ key: "bunt", label, n, p: m.player_success, who: "batter" });
      } else if (n >= MIN_N && ok(m.expected_value)) cands.push({ key: "bunt", label, v: m.expected_value });
      else {
        // 樣本少：照這個壘況的歷史比例算一個參考值（不列入比較）
        let v = null;
        if (n > 0 && sr.pct_ideal != null && ok(m.W_hit) && ok(m.fail_value)) {
          v = sr.pct_ideal * m.ideal_value + sr.pct_better * m.W_hit + (1 - sr.pct_ideal - sr.pct_better) * m.fail_value;
        }
        skipped.push({ key: "bunt", label, n, p: n > 0 ? sr.pct : null, v });
      }
    }
    cands.sort((a, b) => b.v - a.v);
    const best = cands[0], second = cands[1] || null;
    const gap = second ? best.v - second.v : null;
    const level = !second ? "only" : gap >= 0.0095 ? "yes" : gap >= 0.003 ? "lean" : "even";
    return { cands, best, second, gap, level, skipped, notes };
  }

  root.TacticSummary = { summarize, MIN_N };
  if (typeof module !== "undefined" && module.exports) module.exports = root.TacticSummary;
})(typeof window !== "undefined" ? window : globalThis);
