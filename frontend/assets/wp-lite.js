/* 離線版勝率模型：與 src/win_prob.py、src/wp_tactics.py 相同的計算，在瀏覽器裡執行。
   只在靜態（離線）版使用；資料由 scripts/export_static.py 從 wp_tactics.static_bundle() 嵌入。
   tests/test_wp_lite.py 會用 Node 逐局面比對兩邊結果。 */
(function (root) {
  "use strict";
  const TOP = 0, BOTTOM = 1, HALF_LABEL = ["上半", "下半"];
  const r4 = (x) => Math.round(x * 1e4) / 1e4;

  function create(B) {
    const models = {};
    function model(tiebreak) {
      const key = tiebreak ? "tb" : "none";
      if (models[key]) return models[key];
      const R = { regulation: 9, maxInning: 12, tiebreakFrom: tiebreak ? 10 : null };
      const memo = new Map();
      const clip = (d) => Math.max(-B.D_MAX, Math.min(B.D_MAX, d));
      const q = (half, o, b) => B.dists[`${half === TOP ? "away" : "home"}-${o}-${b}`];
      function afterHalf(inning, half, d) {
        if (half === TOP) {
          if (inning >= R.regulation && d > 0) return [1, 0];
          return start(inning, BOTTOM, d);
        }
        if (inning >= R.regulation) {
          if (d > 0) return [1, 0];
          if (d < 0) return [0, 0];
          if (inning >= R.maxInning) return [0, 1];
        }
        return start(inning + 1, TOP, d);
      }
      function startState(inning) { return R.tiebreakFrom != null && inning >= R.tiebreakFrom ? [0, 2] : [0, 0]; }
      function start(inning, half, d) {
        d = clip(d);
        const k = inning * 1000 + half * 100 + d;
        if (!memo.has(k)) { const [o, b] = startState(inning); memo.set(k, fromState(inning, half, o, b, d)); }
        return memo.get(k);
      }
      function fromState(inning, half, outs, bases, d) {
        if (outs >= 3) return afterHalf(inning, half, d);
        if (half === BOTTOM && inning >= R.regulation && d > 0) return [1, 0];
        const dist = q(half, outs, bases), sign = half === TOP ? -1 : 1;
        let w = 0, t = 0;
        for (let r = 0; r < dist.length; r++) {
          const p = dist[r];
          if (p === 0) continue;
          const [pw, pt] = afterHalf(inning, half, clip(d + sign * r));
          w += p * pw; t += p * pt;
        }
        return [w, t];
      }
      function afterPlay(inning, half, outs, bases, d, runs) {
        const d2 = clip(d + (half === TOP ? -1 : 1) * runs);
        if (half === BOTTOM && inning >= R.regulation && d2 > 0) return [1, 0];
        if (outs >= 3) return afterHalf(inning, half, d2);
        return fromState(inning, half, outs, bases, d2);
      }
      return (models[key] = { fromState, afterPlay, rules: tiebreak ? B.rules_text.tb : B.rules_text.none });
    }

    function battingView(hw, ht, half) {
      const aw = Math.max(0, 1 - hw - ht);
      const [win, loss] = half === TOP ? [aw, hw] : [hw, aw];
      return { win: r4(win), tie: r4(ht), loss: r4(loss), value: r4(win + 0.5 * ht) };
    }
    const homeDiff = (sd, half) => (half === TOP ? -sd : sd);

    function winProb(inning, half, outs, bases, sd, tiebreak) {
      const m = model(tiebreak);
      const [hw, ht] = m.fromState(inning, half, outs, bases, homeDiff(sd, half));
      const st = B.states[`${outs}-${bases}`];
      return {
        inning, half, half_label: HALF_LABEL[half], outs, bases, state_label: st.label, score_diff: sd,
        batting: battingView(hw, ht, half),
        home: { win: r4(hw), tie: r4(ht), loss: r4(Math.max(0, 1 - hw - ht)) },
        rules: m.rules,
      };
    }
    function valueAfter(inning, half, outs, bases, sd, runs, tiebreak) {
      const [hw, ht] = model(tiebreak).afterPlay(inning, half, outs, bases, homeDiff(sd, half), runs);
      return battingView(hw, ht, half).value;
    }
    function expectedValue(inning, half, outs, bases, sd, kind, tiebreak) {
      const rows = B.transitions[`${outs}-${bases}-${kind}`] || [];
      let n = 0, s = 0;
      rows.forEach(([no, nb, runs, k]) => { n += k; s += k * valueAfter(inning, half, no, nb, sd, runs, tiebreak); });
      return n ? { n, value: r4(s / n) } : { n: 0, value: null };
    }
    function note(n) {
      if (n < B.MIN_TRANSITIONS) return `樣本只有 ${n} 筆，僅供參考`;
      if (n < 100) return "樣本偏少";
      return null;
    }
    const pct0 = (x) => `${Math.round(x * 100)}%`;
    const pct1 = (x) => `${(x * 100).toFixed(1)}%`;
    const signedPct1 = (x) => `${x >= 0 ? "+" : ""}${(x * 100).toFixed(1)}%`;
    const signed3 = (x) => `${x >= 0 ? "+" : ""}${x.toFixed(3)}`;

    function reading(base, options) {
      const b = base.batting;
      const lines = [`這個局面攻擊方的贏球機會約 ${pct0(b.value)}（贏 ${pct1(b.win)}、和局 ${pct1(b.tie)} 算半場）。`];
      options.forEach((o) => {
        if (!o.available) return;
        const m = o.model || {};
        if (o.key === "steal" && m.p_star_wp != null && m.p_star_wp >= 1) {
          lines.push(`${o.name}：以勝率計，就算 100% 成功也不會提高勝率（成功的好處小於被抓的代價），不建議。`);
        } else if (o.key === "steal" && m.p_star_wp != null && m.p_star_wp <= 0) {
          lines.push(`${o.name}：以勝率計，就算被抓也不會降低勝率，成功率多少都划算。`);
        } else if (o.key === "steal" && m.p_star_wp != null) {
          const pw = m.p_star_wp, pr = m.p_star_re, pu = m.p_used;
          let shift = "";
          if (pr != null) {
            if (pw < pr - 0.02) shift = `，比只看得分期望（${pct0(pr)}）更低：這個比分下多推進一個壘特別值錢`;
            else if (pw > pr + 0.02) shift = `，比只看得分期望（${pct0(pr)}）更高：這個比分下被抓的代價特別大`;
            else shift = `，和只看得分期望（${pct0(pr)}）差不多`;
          }
          const tail = pu != null ? `；歷史成功率 ${pct0(pu)}，${pu > pw ? "高於" : "低於"}門檻` : "";
          lines.push(`${o.name}：以勝率計，成功率至少要 ${pct0(pw)} 才划算${shift}${tail}。`);
        }
        if (o.key === "bunt" && m.ideal_delta != null) {
          const d = m.ideal_delta, dr = m.re_ideal_delta, ps = m.p_star_wp, sr = m.success_rate || {};
          const head = `${o.name}：完全成功（${m.ideal_runs ? "三壘跑者回來得分，" : ""}→ ${m.ideal_state}）勝率變化 ${signedPct1(d)}，得分期望 ${signed3(dr)} 分。`;
          let gate;
          if (ps == null || ps >= 1) gate = "就算一定成功，勝率也不會比正常打擊高。";
          else if (ps <= 0) gate = "就算失敗（打者出局、跑者沒推進）勝率也不會變低。";
          else gate = `失敗（打者出局、跑者沒推進）的代價算進來，成功率至少要 ${pct0(ps)} 才划算` +
            ((sr.n || 0) >= 30 ? `；歷史上這個壘況有短打動作的打席，做成犧牲 ${pct0(sr.pct_ideal)}、安打失誤保送等更好的結果 ${pct0(sr.pct_better)}，合計約 ${pct0(sr.pct)}（${sr.n} 次）。` : `；這個壘況歷史上只有 ${sr.n || 0} 次短打，樣本太少。`);
          lines.push(head + gate);
        }
      });
      lines.push("勝率模型假設兩隊都是聯盟平均，不含投手、打者與跑者個別能力；歷史平均含教練選擇偏誤，不是因果效果。");
      return lines;
    }

    function compare(inning, half, outs, bases, sd, tiebreak) {
      if (half === BOTTOM && inning >= 9 && sd > 0) throw new Error("第 9 局起下半局主隊已領先，比賽已經結束");
      const st = B.states[`${outs}-${bases}`];
      const base = winProb(inning, half, outs, bases, sd, tiebreak);
      const W0 = base.batting.value;
      const va = (o, b, r) => valueAfter(inning, half, o, b, sd, r || 0, tiebreak);
      const options = [];
      const normal = expectedValue(inning, half, outs, bases, sd, "normal", tiebreak);
      options.push({ key: "normal", name: "正常打擊", available: true,
        history: { ...normal, delta: normal.value == null ? null : r4(normal.value - W0), note: note(normal.n),
          definition: "此局面沒有觸擊代碼、也沒有盜壘的打席，打完後的局面換算勝率再平均" } });
      const buntOk = outs < 2 && bases !== 0;
      const bunt = expectedValue(inning, half, outs, bases, sd, "bunt", tiebreak);
      const bo = { key: "bunt", name: st.bunt ? st.bunt.label : "短打（犧牲觸擊）", available: buntOk,
        history: { ...bunt, delta: bunt.value == null ? null : r4(bunt.value - W0), note: note(bunt.n),
          definition: "此局面有觸擊代碼的打席（含觸擊失敗後改打），打完後的局面換算勝率再平均" } };
      if (buntOk) {
        const ideal = va(outs + 1, st.bunt.nb, st.bunt.runs);
        const fail = va(outs + 1, bases, 0);
        const ps = ideal === fail ? null : (W0 - fail) / (ideal - fail);
        bo.model = { ideal_state: st.bunt.ideal_state, ideal_value: r4(ideal), ideal_delta: r4(ideal - W0), ideal_runs: st.bunt.runs,
          fail_state: st.bunt.fail_state, fail_value: r4(fail), p_star_wp: ps == null ? null : r4(ps), success_rate: st.bunt.success_rate,
          re_ideal_delta: st.bunt.re_ideal_delta, method: "成功＝打者出局、所有跑者各進一壘；失敗＝打者出局、跑者都沒推進；門檻＝損益兩平成功率" };
      }
      options.push(bo);
      if (!st.steal) {
        options.push({ key: "steal", name: "盜壘", available: false, reason: "壘上沒有跑者" });
      } else {
        const s = st.steal;
        const Ws = va(outs, s.success_bases, s.runs), Wf = va(outs + 1, s.fail_bases, 0);
        const pStar = Ws !== Wf ? (W0 - Wf) / (Ws - Wf) : null;
        options.push({ key: "steal", name: s.label, available: true, history: s.history,
          model: { success_state: s.success_state, fail_state: s.fail_state, W_success: r4(Ws), W_fail: r4(Wf),
            p_star_wp: pStar == null ? null : r4(pStar), p_star_re: s.p_star_re, p_used: s.p_used, p_source: s.p_source,
            expected_value: s.p_used == null ? null : r4(s.p_used * Ws + (1 - s.p_used) * Wf),
            method: "損益兩平 = (W現在 − W失敗) ÷ (W成功 − W失敗)；未計牽制、暴投等分支" } });
      }
      return {
        context: { inning, half, half_label: HALF_LABEL[half], score_diff: sd, tiebreak, state_label: st.label, bases_label: st.bases_label },
        win_prob: base, baseline: { W: W0, RE: st.RE }, options, reading: reading(base, options),
        unit: "勝率當量 = P(勝) + 0.5 × P(和)，攻擊方角度",
      };
    }
    return { compare, winProb, valueAfter };
  }

  root.WPLite = { create, TOP, BOTTOM };
  if (typeof module !== "undefined" && module.exports) module.exports = root.WPLite;
})(typeof window !== "undefined" ? window : globalThis);
