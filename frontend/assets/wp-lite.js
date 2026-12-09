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
          else if (ps <= 0) gate = "就算失敗（歷史平均，含雙殺）勝率也不會變低。";
          else gate = `算進失敗（歷史平均，含雙殺）後，成功率至少要 ${pct0(ps)} 才划算` +
            ((sr.n || 0) >= 30 ? `；歷史上這個壘況短打成功 ${pct0(sr.pct)}（犧牲 ${pct0(sr.pct_ideal)}＋上壘 ${pct0(sr.pct_better)}，${sr.n} 次）。` : `；這個壘況歷史上只有 ${sr.n || 0} 次短打，樣本太少。`);
          lines.push(head + gate);
        }
      });
      lines.push("勝率模型假設兩隊都是聯盟平均，不含投手、打者與跑者個別能力；歷史平均含教練選擇偏誤，不是因果效果。");
      return lines;
    }

    // ---------- 特化模式（與 wp_tactics.batter_delta / apply_player 相同） ----------
    const ROLE_LABEL = { batter: "在打擊區", runner: "在壘上（盜壘的跑者）" };
    const HAND_LABEL = { any: "不指定投手", R: "對右投", L: "對左投" };
    const clampP = (p) => Math.min(Math.max(p, 1e-6), 1 - 1e-6);
    const oddsRatio = (p, ratio) => { const o = (clampP(p) / (1 - clampP(p))) * ratio; return o / (1 + o); };
    const sgnFixed = (x, d) => `${x < 0 ? "-" : "+"}${Math.abs(x).toFixed(d)}`;
    // 他上壘後（下一位打者打擊時）多出來的盜壘價值；與 wp_tactics.run_bonus 相同
    const RUNNER_CATS = { BB: [1, 5], "1B": [1, 5], "2B": [2] };
    const reExact = (o, b) => (o >= 3 ? 0 : B.states[`${o}-${b}`].RE_exact);
    // 特化模式的一般跑者基準：局面樣本 ≥ 30 用自己的；不足時把全聯盟同類往這個局面的實際紀錄拉（與 Python steal_base_p 相同）
    function stealBaseP(h) {
      const s = h.success, L = h.league_same_target;
      if (s.n >= 30) return s.k / s.n;
      if (!L || L.n < 30) return null;
      return (s.k + 30 * L.k / L.n) / (s.n + 30);
    }
    function runBonus(inning, half, outs, bases, sd, runs, tiebreak, stealOr) {
      if (stealOr === 1 || outs >= 3 || (half === BOTTOM && inning >= 9 && sd + runs > 0)) return [0, 0];
      const st = B.states[`${outs}-${bases}`].steal;
      const pLg = st ? stealBaseP(st.history) : null;
      if (pLg == null) return [0, 0];
      const pMe = oddsRatio(pLg, stealOr);
      const W = valueAfter(inning, half, outs, bases, sd, runs, tiebreak);
      const Ws = valueAfter(inning, half, outs, st.success_bases, sd, runs + st.runs, tiebreak);
      const Wf = valueAfter(inning, half, outs + 1, st.fail_bases, sd, runs, tiebreak);
      const R = reExact(outs, bases), Rs = reExact(outs, st.success_bases) + st.runs, Rf = reExact(outs + 1, st.fail_bases);
      const gain = (p, v, s, f) => Math.max(0, p * s + (1 - p) * f - v);
      return [gain(pMe, W, Ws, Wf) - gain(pLg, W, Ws, Wf), gain(pMe, R, Rs, Rf) - gain(pLg, R, Rs, Rf)];
    }
    // 特化模式的一般打者短打比例（與 Python tactics.bunt_base_rates 相同）
    function buntBaseRates(sr) {
      if (!sr || (sr.n || 0) >= 30 || !sr.pool || !sr.pool.n) return sr;
      const P = sr.pool, n = sr.n || 0;
      const i = ((sr.k_ideal || 0) + 30 * P.k_ideal / P.n) / (n + 30), b = ((sr.k_better || 0) + 30 * P.k_better / P.n) / (n + 30);
      return { ...sr, pct_ideal: r4(i), pct_better: r4(b), pct: r4(i + b), shrunk: true };
    }
    function buntSplit(sr, rIdeal, rBetter) {
      if (!sr || sr.pct_ideal == null) return null;
      let i = sr.pct_ideal * rIdeal, b = sr.pct_better * rBetter;
      if (i + b > 0.99) { const k = 0.99 / (i + b); i *= k; b *= k; }
      return { ideal: i, better: b };
    }
    function batterDelta(inning, half, outs, bases, sd, tiebreak, mix, lmix, dpRatio, stealOr = 1) {
      if (outs >= 3 || (half === BOTTOM && inning >= 9 && sd > 0)) return { dW: 0, dRE: 0 };
      let dW = 0, dRE = 0;
      B.cats.forEach((c, i) => {
        const rows = B.cat_transitions[`${outs}-${bases}-${c}`];
        const vals = rows.map(([no, nb, r, dp, n]) => [valueAfter(inning, half, no, nb, sd, r, tiebreak), (no >= 3 ? 0 : B.states[`${no}-${nb}`].RE_exact) + r, dp, n]);
        const sum = (pick, j) => vals.reduce((a, x) => (pick(x) ? a + x[j] * x[3] : a), 0);
        const cnt = (pick) => vals.reduce((a, x) => (pick(x) ? a + x[3] : a), 0);
        const all = () => true, isDp = (x) => !!x[2], notDp = (x) => !x[2];
        const nAll = cnt(all), wl = sum(all, 0) / nAll, rl = sum(all, 1) / nAll;
        let wpl = wl, rpl = rl;
        if (RUNNER_CATS[c] && stealOr !== 1) {
          rows.forEach(([no, nb, r], k) => {
            if (!RUNNER_CATS[c].includes(nb)) return;
            const [bw, br] = runBonus(inning, half, no, nb, sd, r, tiebreak, stealOr);
            wpl += (bw * vals[k][3]) / nAll; rpl += (br * vals[k][3]) / nAll;
          });
        }
        const nDp = cnt(isDp);
        if (c === "GB" && nDp > 0 && nDp < nAll) {
          const sL = nDp / nAll, sP = Math.min(0.999, sL * dpRatio);
          wpl = sP * (sum(isDp, 0) / cnt(isDp)) + (1 - sP) * (sum(notDp, 0) / cnt(notDp));
          rpl = sP * (sum(isDp, 1) / cnt(isDp)) + (1 - sP) * (sum(notDp, 1) / cnt(notDp));
        }
        dW += mix[i] * wpl - lmix[i] * wl;
        dRE += mix[i] * rpl - lmix[i] * rl;
      });
      return { dW, dRE };
    }
    function applyPlayer(res, inning, half, outs, bases, sd, tiebreak, pid, role, hand) {
      const P = B.players[pid];
      if (!P) throw new Error(`沒有這位選手：${pid}`);
      const nm = P.name, mix = P.mix[hand], lmix = P.league_mix, sOr = P.steal_or;
      const opts = Object.fromEntries(res.options.map((o) => [o.key, o]));
      const W0 = res.baseline.W;
      const info = { id: pid, name: nm, role, role_label: ROLE_LABEL[role], hand, hand_label: HAND_LABEL[hand], W_league: W0 };
      const lines = [];
      if (role === "batter") {
        const d = batterDelta(inning, half, outs, bases, sd, tiebreak, mix, lmix, P.dp_ratio, sOr);
        const Wb = W0 + d.dW;
        Object.assign(info, { W_player: r4(Wb), dW: r4(d.dW), dRE: r4(d.dRE), RE_player: r4(res.baseline.RE + d.dRE) });
        res.baseline.W_league = W0;
        res.baseline.W = r4(Wb);
        lines.push(`換${nm}上來打（${HAND_LABEL[hand]}），和聯盟平均打者相比，贏球機會 ${sgnFixed(d.dW * 100, 1)} 個百分點，這半局得分期望 ${sgnFixed(d.dRE, 3)} 分。`);
        const b = opts.bunt;
        if (b.available && b.model) {
          const m = b.model, sr = buntBaseRates(m.success_rate), sb = B.states[`${outs}-${bases}`].bunt;
          const be = (v0, vs, vf) => (vs === vf ? null : (v0 - vf) / (vs - vf));
          const bs = buntSplit(sr, P.bunt_ratio_ideal, P.bunt_ratio_better);
          const hb = sb.nb | 1;
          const Wh = valueAfter(inning, half, outs, hb, sd, sb.runs, tiebreak) + runBonus(inning, half, outs, hb, sd, sb.runs, tiebreak, sOr)[0];
          const pMe = bs == null ? null : bs.ideal + bs.better;
          const Wsucc = !pMe ? m.ideal_value : (bs.ideal * m.ideal_value + bs.better * Wh) / pMe;
          const ps = be(Wb, Wsucc, m.fail_value);
          const Wbunt = bs == null ? null : bs.ideal * m.ideal_value + bs.better * Wh + (1 - pMe) * m.fail_value;
          const ls = buntSplit(sr, 1, 1);
          const WhLg = valueAfter(inning, half, outs, hb, sd, sb.runs, tiebreak);
          const psLg = ls != null && ls.ideal + ls.better > 0 ? be(W0, (ls.ideal * m.ideal_value + ls.better * WhLg) / (ls.ideal + ls.better), m.fail_value) : null;
          Object.assign(m, { p_star_wp_league: m.p_star_wp, p_star_wp: ps == null ? null : r4(ps), ideal_delta: r4(m.ideal_value - Wb),
            W_swing: r4(Wb), player_success: pMe == null ? null : r4(pMe),
            player_ideal: bs == null ? null : r4(bs.ideal), player_better: bs == null ? null : r4(bs.better),
            W_hit: r4(Wh), W_success_player: r4(Wsucc), W_bunt_player: Wbunt == null ? null : r4(Wbunt),
            expected_value: Wbunt == null ? null : r4(Wbunt),
            p_star_wp_league_same: psLg == null ? null : r4(psLg) });
          if (ps != null && ps > 0 && ps < 1) {
            const tail = pMe != null ? `，他短打 ${pct1(Wbunt)}；他短打成功約 ${pct0(pMe)}（其中上壘 ${pct0(bs.better)}）` : "";
            const lg = psLg == null || psLg >= 1 ? "一般打者就算全部成功也不划算" : psLg <= 0 ? "一般打者失敗也不吃虧" : `一般打者 ${pct0(psLg)}`;
            lines.push(`${b.name}：讓${nm}打的贏球機會 ${pct1(Wb)}${tail}；短打成功率要超過 ${pct0(ps)} 才划算（${lg}）。`);
          } else if (ps != null && ps >= 1) {
            lines.push(`${b.name}：讓${nm}打的贏球機會（${pct1(Wb)}）比短打完全成功還高，不建議短打。`);
          }
        }
        const s = opts.steal;
        if (s.available) {
          const m = s.model, st = B.states[`${outs}-${bases}`].steal;
          const ds = batterDelta(inning, half, outs, st.success_bases, sd + st.runs, tiebreak, mix, lmix, P.dp_ratio, sOr).dW;
          const df = batterDelta(inning, half, outs + 1, st.fail_bases, sd, tiebreak, mix, lmix, P.dp_ratio, sOr).dW;
          const Ws = m.W_success + ds, Wf = m.W_fail + df;
          const pStar = Ws !== Wf ? (Wb - Wf) / (Ws - Wf) : null;
          Object.assign(m, { p_star_wp_league: m.p_star_wp, W_success: r4(Ws), W_fail: r4(Wf), p_star_wp: pStar == null ? null : r4(pStar),
            expected_value: m.p_used == null ? null : r4(m.p_used * Ws + (1 - m.p_used) * Wf) });
          if (pStar != null && pStar > 0 && pStar < 1) {
            lines.push(`${s.name}（${nm}打擊中）：門檻 ${pct0(pStar)}（一般打者在打擊時 ${pct0(m.p_star_wp_league)}）。打者越強，被抓的代價越大、門檻越高。`);
          }
        }
      } else {
        const s = opts.steal;
        if (!s.available) lines.push(`壘上沒有跑者，${nm}當跑者的情況不適用。`);
        else {
          const m = s.model, pB = stealBaseP(s.history), pLg = pB == null ? null : r4(pB);
          if (pLg != null) {
            const pMe = oddsRatio(pLg, P.steal_or);
            Object.assign(m, { p_used_league: pLg, p_used: r4(pMe),
              p_source: `${nm}個人盜壘成功率（收縮後 ${pct0(P.steal_player)}，聯盟 ${pct0(P.steal_league)}）換算到這個局面`,
              expected_value: r4(pMe * m.W_success + (1 - pMe) * m.W_fail) });
            const ps = m.p_star_wp;
            if (ps != null && ps > 0 && ps < 1) {
              lines.push(`${s.name}：門檻 ${pct0(ps)}；${nm}在這個局面的成功率估計約 ${pct0(pMe)}（一般跑者 ${pct0(pLg)}），${pMe > ps ? "高於" : "低於"}門檻。`);
            }
          }
        }
      }
      info.reading = lines;
      res.player = info;
      res.reading = [...lines, ...res.reading.filter((x) => !x.startsWith("勝率模型假設")),
        `特化模式：只有${nm}${role === "batter" ? "這個打席" : "的盜壘成功率"}換成他的個人資料，其他打者、跑者、投手仍當作聯盟平均；個人資料已往聯盟平均拉回，避免把運氣當能力。歷史平均含教練選擇偏誤，不是因果效果。`];
      return res;
    }

    function compare(inning, half, outs, bases, sd, tiebreak, player, role, hand) {
      const res = compareGeneral(inning, half, outs, bases, sd, tiebreak);
      return player ? applyPlayer(res, inning, half, outs, bases, sd, tiebreak, player, role || "batter", hand || "any") : res;
    }

    function compareGeneral(inning, half, outs, bases, sd, tiebreak) {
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
        // 失敗＝歷史上失敗短打之後的局面平均（與 wp_tactics.bunt_fail_value 相同）
        const rows = (B.transitions[`${outs}-${bases}-bunt`] || []).filter(([no, nb, r]) =>
          !((no === outs + 1 && nb === st.bunt.nb && r >= st.bunt.runs) || no === outs));
        const failN = rows.reduce((a, x) => a + x[3], 0);
        const fail = failN < B.MIN_TRANSITIONS ? va(outs + 1, bases, 0)
          : rows.reduce((a, [no, nb, r, n]) => a + va(no, nb, r) * n, 0) / failN;
        const sr1 = st.bunt.success_rate, wHit1 = va(outs, st.bunt.nb | 1, st.bunt.runs);
        const wSucc = (sr1.n || 0) >= 30 && sr1.pct ? (sr1.pct_ideal * ideal + sr1.pct_better * wHit1) / sr1.pct : ideal;
        const ps = wSucc === fail ? null : (W0 - fail) / (wSucc - fail);
        const fBase = outs + 1 < 3 ? st.bunt.fail_state : "半局結束";
        const fLabel = failN >= B.MIN_TRANSITIONS ? `歷史上 ${failN} 次失敗短打的平均（多半是${fBase}，也含雙殺、野選）` : `${fBase}（歷史樣本太少，假設打者出局、跑者沒推進）`;
        const sr0 = st.bunt.success_rate, wHit = va(outs, st.bunt.nb | 1, st.bunt.runs);
        const ev = (sr0.n || 0) >= 30 ? sr0.pct_ideal * ideal + sr0.pct_better * wHit + (1 - sr0.pct_ideal - sr0.pct_better) * fail : null;
        bo.model = { ideal_state: st.bunt.ideal_state, ideal_value: r4(ideal), ideal_delta: r4(ideal - W0), ideal_runs: st.bunt.runs,
          fail_state: fLabel, fail_value: r4(fail), fail_n: failN, p_star_wp: ps == null ? null : r4(ps), success_rate: st.bunt.success_rate,
          W_hit: r4(wHit), W_success: r4(wSucc), expected_value: ev == null ? null : r4(ev),
          re_ideal_delta: st.bunt.re_ideal_delta, method: "成功＝犧牲成功（打者出局、跑者各進一壘）或短打上壘（打者也上一壘），依歷史比例加權；失敗＝歷史上這個局面失敗短打（不是犧牲成功、也沒有上壘）之後實際局面的平均，含雙殺、野選；門檻＝損益兩平成功率" };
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
