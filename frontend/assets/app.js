/* 戰術決策計算機 — 前端（無框架，直接呼叫 FastAPI；若頁面內嵌 window.__STATIC__ 則以靜態資料運作） */
(() => {
  "use strict";

  // ---------------- State ----------------
  const S = {
    outs: 0, r1: true, r2: false, r3: false, inning: 8, diff: -1, half: "top", tiebreak: true,
    mode: "general", player: "chen_chenwei", role: "batter", hand: "any",
    wpHalf: "bottom", open: new Set(),
    filterOn: false, f: { inningMin: "", inningMax: "", diffMin: "", diffMax: "", seasons: [] },
    reSeason: "all",
    calc: { o: 0, b: 1, so: 0, sb: 2, sr: 0, fo: 1, fb: 0 },
  };
  const STATIC = window.__STATIC__ || null;
  const BASES = ["無人在壘", "一壘有人", "二壘有人", "一、二壘有人", "三壘有人", "一、三壘有人", "二、三壘有人", "滿壘"];
  const RESULT_LABEL = {
    "1B": "一壘安打", "2B": "二壘安打", "3B": "三壘安打", HR: "全壘打", IHR: "場內全壘打", SO: "三振", uBB: "四壞保送",
    IBB: "故意四壞", HBP: "觸身", GO: "滾地出局", FO: "飛球出局", FC: "野手選擇", E: "失誤", SH: "犧牲觸擊", SF: "高飛犧牲打",
    GIDP: "滾地雙殺", DP: "雙殺", TP: "三殺", SH_FC: "觸擊野選", SH_E: "觸擊失誤", SF_E: "犧飛失誤", GIDP_E: "雙殺失誤",
    "(無結果)": "無打席結果", H: "H（未定義）",
  };
  const basesCode = () => (S.r1 ? 1 : 0) + (S.r2 ? 2 : 0) + (S.r3 ? 4 : 0);
  const stateLabel = (o, b) => `${o} 出局・${BASES[b]}`;
  const stateTitle = (o, b) => `${["無人", "一", "兩"][o]}出局、${BASES[b]}`;

  // ---------------- Format ----------------
  const f3 = (x) => (x == null ? "—" : Number(x).toFixed(3));
  const f2 = (x) => (x == null ? "—" : Number(x).toFixed(2));
  const pct = (x, d = 1) => (x == null ? "—" : (x * 100).toFixed(d) + "%");
  const int = (x) => (x == null ? "—" : Number(x).toLocaleString("zh-TW"));
  const sgn = (x, d = 3) => (x == null ? "—" : (x > 0 ? "+" : x < 0 ? "−" : "±") + Math.abs(x).toFixed(d));
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const diffText = (d) => (d === 0 ? "同分" : d > 0 ? `領先 ${d} 分` : `落後 ${-d} 分`);
  const halfText = (h) => (h === "top" ? "上半" : "下半");
  const diffShort = (d) => (d === 0 ? "同分" : d > 0 ? `領先 ${d}` : `落後 ${-d}`);
  const qTip = (html) => `<button type="button" class="q" data-tip="${html.replace(/"/g, "&quot;")}" aria-label="說明">?</button>`;
  const store = {
    get(k) { try { return window.localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { window.localStorage.setItem(k, v); } catch (e) { /* 無法儲存時略過 */ } },
  };
  const PRESETS = [
    { label: "9 局下同分，一壘有人", o: 0, b: 1, inning: 9, half: "bottom", diff: 0 },
    { label: "8 局上落後 1 分，一壘有人", o: 0, b: 1, inning: 8, half: "top", diff: -1 },
    { label: "9 局下落後 1 分，一二壘有人", o: 0, b: 3, inning: 9, half: "bottom", diff: -1 },
    { label: "7 局下同分，1 出局二壘有人", o: 1, b: 2, inning: 7, half: "bottom", diff: 0 },
    { label: "延長 10 局上同分", o: 0, b: 2, inning: 10, half: "top", diff: 0 },
    { label: "比賽剛開始", o: 0, b: 0, inning: 1, half: "top", diff: 0 },
  ];
  const pp = (x, d = 1) => { if (x == null) return "—"; const v = Number((x * 100).toFixed(d)); return (v > 0 ? "+" : v < 0 ? "−" : "±") + Math.abs(v).toFixed(d) + " 個百分點"; };
  const gameOver = () => S.half === "bottom" && S.inning >= 9 && S.diff > 0;
  const noteTag = (n) => (n ? `<span class="tag warn">${esc(n)}</span>` : "");
  const $ = (sel) => document.querySelector(sel);

  // ---------------- Data access ----------------
  const memo = new Map();
  async function get(path) {
    if (memo.has(path)) return memo.get(path);
    let p;
    if (STATIC) {
      const key = {
        "/api/meta": "meta", "/api/re-table": "reTable", "/api/steals": "steals", "/api/bunts": "bunts", "/api/quality": "quality",
        "/api/wp-validation": "wpValidation", "/api/wp-steal-grid": "wpStealGrid", "/api/players": "players",
        "/api/wp-table?half=top": "wpTableTop", "/api/wp-table?half=bottom": "wpTableBottom",
      }[path];
      if (!key || STATIC[key] == null) return Promise.reject(new Error("離線版沒有這項資料"));
      p = Promise.resolve(STATIC[key]);
    } else {
      p = fetch(path).then((r) => { if (!r.ok) throw new Error(`${path} 回應 ${r.status}`); return r.json(); });
    }
    memo.set(path, p);
    p.catch(() => memo.delete(path));
    return p;
  }
  function requestBody() {
    const body = { inning: S.inning, score_diff: S.diff, half: S.half, tiebreak: S.tiebreak, outs: S.outs, runner_on_first: S.r1, runner_on_second: S.r2, runner_on_third: S.r3 };
    if (S.mode === "player") Object.assign(body, { player: S.player, role: S.role, pitcher_hand: S.role === "batter" ? S.hand : "any" });
    if (S.filterOn && !STATIC) {
      const n = (v) => (v === "" || v == null ? null : Number(v));
      body.filters = { inning_min: n(S.f.inningMin), inning_max: n(S.f.inningMax), diff_min: n(S.f.diffMin), diff_max: n(S.f.diffMax), seasons: S.f.seasons };
    }
    return body;
  }
  async function post(path, body) {
    if (STATIC) {
      const key = `${body.outs}-${(body.runner_on_first ? 1 : 0) + (body.runner_on_second ? 2 : 0) + (body.runner_on_third ? 4 : 0)}`;
      return structuredClone(STATIC[path === "/api/scenario" ? "scenario" : "tactics"][key]);
    }
    if (path !== "/api/win-prob") { body = { ...body }; delete body.player; delete body.role; delete body.pitcher_hand; }
    const k = path + JSON.stringify(body);
    if (memo.has(k)) return memo.get(k);
    const p = fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then(async (r) => {
      if (!r.ok) {
        const t = await r.json().catch(() => ({}));
        throw new Error(t.detail ? (Array.isArray(t.detail) ? t.detail.map((d) => d.msg).join("；") : t.detail) : `${path} 回應 ${r.status}`);
      }
      return r.json();
    });
    memo.set(k, p);
    p.catch(() => memo.delete(k));
    return p;
  }

  // ---------------- Tooltip ----------------
  const tip = $("#tip");
  function showTip(el, x, y) {
    tip.innerHTML = el.getAttribute("data-tip");
    tip.classList.add("on");
    const w = tip.offsetWidth, h = tip.offsetHeight;
    tip.style.left = Math.min(window.innerWidth - w - 8, x + 14) + "px";
    tip.style.top = Math.max(8, y - h - 12) + "px";
  }
  document.addEventListener("mousemove", (e) => {
    const el = e.target.closest && e.target.closest("[data-tip]");
    if (el) showTip(el, e.clientX, e.clientY); else tip.classList.remove("on");
  });
  document.addEventListener("focusin", (e) => {
    const el = e.target.closest && e.target.closest("[data-tip]");
    if (el) { const r = el.getBoundingClientRect(); showTip(el, r.left + r.width / 2, r.top); }
  });
  document.addEventListener("focusout", () => tip.classList.remove("on"));
  document.addEventListener("click", (e) => {
    const q = e.target.closest && e.target.closest(".q");
    if (q) { const r = q.getBoundingClientRect(); showTip(q, r.left + r.width / 2, r.top); e.stopPropagation(); return; }
    tip.classList.remove("on");
  });

  // ---------------- Shared SVG bits ----------------
  function miniDiamond(b, size = 26) {
    const on = (bit) => (b & bit ? "var(--orange)" : "none");
    const st = (bit) => (b & bit ? "var(--orange)" : "var(--slate)");
    return `<svg class="mini" width="${size}" height="${size * 0.8}" viewBox="0 0 30 24" aria-hidden="true">
      <rect x="11" y="1" width="8" height="8" transform="rotate(45 15 5)" fill="${on(2)}" stroke="${st(2)}" stroke-width="1.6"/>
      <rect x="20" y="10" width="8" height="8" transform="rotate(45 24 14)" fill="${on(1)}" stroke="${st(1)}" stroke-width="1.6"/>
      <rect x="2" y="10" width="8" height="8" transform="rotate(45 6 14)" fill="${on(4)}" stroke="${st(4)}" stroke-width="1.6"/>
    </svg>`;
  }
  const binColor = (v) => (v < 0.3 ? "var(--bin-1)" : v < 0.6 ? "var(--bin-2)" : v < 1.0 ? "var(--bin-3)" : v < 1.5 ? "var(--bin-4)" : "var(--bin-5)");
  function niceMax(v) {
    const steps = [0.25, 0.5, 1, 1.5, 2, 2.5, 3, 4, 5];
    return steps.find((s) => s >= v) || Math.ceil(v);
  }

  // ---------------- Board (input panel) ----------------
  function renderBoard() {
    const b = basesCode();
    const base = (bit, name, cx, cy, lx, ly) => `
      <g class="base" role="button" tabindex="0" data-bit="${bit}" aria-pressed="${!!(b & bit)}" aria-label="${name}${b & bit ? "有人" : "無人"}，按一下切換">
        <rect x="${cx - 14}" y="${cy - 14}" width="28" height="28" rx="3" transform="rotate(45 ${cx} ${cy})"/>
        <text class="base-label" x="${lx}" y="${ly}">${name}</text>
      </g>`;
    const lamp = (k) => `<button class="lamp" type="button" data-out="${k}" aria-pressed="${S.outs >= k}" aria-label="${k} 出局" data-tip="設為 ${k} 出局（再按一次取消）"></button>`;
    const fd = STATIC ? "disabled" : "";
    $("#board").innerHTML = `
      <h2>現在的比賽情況</h2>
      <p class="board-summary">第 ${S.inning} 局${halfText(S.half)}・${diffShort(S.diff)}<br>${stateTitle(S.outs, b)}${S.mode === "player" ? `<br><span class="mode-tag">特化：陳晨威${S.role === "batter" ? "打擊" : "跑壘"}</span>` : ""}</p>
      <details class="presets-dark" ${S.open.has("presets") ? "open" : ""} data-key="presets"><summary>常見情境，一鍵帶入</summary>
        <div>${PRESETS.map((x, i) => `<button type="button" data-preset-q="${i}">${x.label}</button>`).join("")}</div></details>
      <p class="hint">點壘包放跑者，點燈號設定出局數</p>
      <svg class="diamond" viewBox="0 0 240 236" style="overflow:visible" role="group" aria-label="壘包">
        <polygon class="field" points="120,32 208,120 120,208 32,120"/>
        ${base(2, "二壘", 120, 32, 120, 66)}
        ${base(1, "一壘", 208, 120, 208, 156)}
        ${base(4, "三壘", 32, 120, 32, 156)}
        <polygon class="home" points="108,200 132,200 132,212 120,224 108,212"/>
        <text class="center-l1" id="board-re" x="120" y="124">—</text>
        <text class="center-l2" x="120" y="144">這半局平均再得分</text>
      </svg>
      <div class="outs" role="group" aria-label="出局數"><span class="label">出局</span>${lamp(1)}${lamp(2)}</div>
      <div class="ctx">
        <div class="stepper"><label id="lab-inn">第幾局</label>
          <div class="ctrl" role="group" aria-labelledby="lab-inn"><button type="button" data-step="inning" data-d="-1" aria-label="局數減一">−</button><output>${S.inning}</output><button type="button" data-step="inning" data-d="1" aria-label="局數加一">＋</button></div></div>
        <div class="half-row"><span id="lab-half">我們在打擊的是</span>
          <div class="seg-dark" role="group" aria-labelledby="lab-half"><button type="button" data-half="top" aria-pressed="${S.half === "top"}">上半・客隊</button><button type="button" data-half="bottom" aria-pressed="${S.half === "bottom"}">下半・主隊</button></div></div>
        <div class="stepper"><label id="lab-diff">比分（我們）</label>
          <div class="ctrl" role="group" aria-labelledby="lab-diff"><button type="button" data-step="diff" data-d="-1" aria-label="少一分">−</button><output class="txt">${diffShort(S.diff)}</output><button type="button" data-step="diff" data-d="1" aria-label="多一分">＋</button></div></div>
        <label class="switch tb"><input type="checkbox" id="tb-on" ${S.tiebreak ? "checked" : ""}><span>延長賽每半局從二壘有人開始（2024 年起的突破僵局規則）</span></label>
        ${gameOver() ? `<p class="ctx-note" style="color:#f1b48f">第 9 局起下半局主隊已經領先，比賽在這之前就結束了。</p>` : ""}
      </div>
      <div class="mode-box">
        <div class="half-row"><span id="lab-mode">計算模式</span>
          <div class="seg-dark" role="group" aria-labelledby="lab-mode"><button type="button" data-mode="general" aria-pressed="${S.mode === "general"}">通用</button><button type="button" data-mode="player" aria-pressed="${S.mode === "player"}">特化：陳晨威</button></div></div>
        ${S.mode === "player" ? `
        <div class="half-row"><span id="lab-role">陳晨威現在</span>
          <div class="seg-dark" role="group" aria-labelledby="lab-role"><button type="button" data-role="batter" aria-pressed="${S.role === "batter"}">在打擊區</button><button type="button" data-role="runner" aria-pressed="${S.role === "runner"}">在壘上跑壘</button></div></div>
        ${S.role === "batter" ? `<div class="half-row"><span id="lab-hand">對方投手</span>
          <div class="seg-dark three" role="group" aria-labelledby="lab-hand">${[["any", "不指定"], ["R", "右投"], ["L", "左投"]].map(([k, t]) => `<button type="button" data-hand="${k}" aria-pressed="${S.hand === k}">${t}</button>`).join("")}</div></div>` : ""}
        <p class="ctx-note">${S.role === "batter" ? "這個打席由陳晨威打：用他 2023–2026 的打擊結果、雙殺比例、短打（含短打上壘），以及他上壘後的盜壘能力；壘上其他跑者當作一般跑者。" : `陳晨威是${b ? "最前面要盜壘的跑者" : "跑者——請先在壘包放跑者"}：盜壘成功率用他自己的；打者當作一般打者。`}</p>` : `<p class="ctx-note">兩隊都當作聯盟平均水準的打者和跑者。</p>`}
      </div>
      <div class="filters">
        <label class="switch"><input type="checkbox" id="f-on" ${S.filterOn ? "checked" : ""} ${fd}>
          <span>只看相似比賽的歷史紀錄<br><small>例如只看 7–9 局、落後 0–1 分的比賽；樣本會變少，只拿來對照</small></span></label>
        ${STATIC ? `<p class="disabled-note">離線版沒有「只看相似比賽」。要用的話，雙擊專案資料夾裡的「啟動.bat」開本機完整版。</p>` : ""}
        <div class="filter-grid" ${S.filterOn ? "" : "hidden"}>
          <label>局數從<input type="number" min="1" max="20" data-f="inningMin" value="${S.f.inningMin}"></label>
          <label>局數到<input type="number" min="1" max="20" data-f="inningMax" value="${S.f.inningMax}"></label>
          <label>分差從<input type="number" min="-30" max="30" data-f="diffMin" value="${S.f.diffMin}"></label>
          <label>分差到<input type="number" min="-30" max="30" data-f="diffMax" value="${S.f.diffMax}"></label>
          <div class="wide seasons" role="group" aria-label="賽季">${[2023, 2024, 2025, 2026].map((y) => `<label><input type="checkbox" data-season="${y}" ${S.f.seasons.includes(y) ? "checked" : ""}>${y}</label>`).join("")}</div>
          <div class="wide"><button type="button" class="seg-like" id="f-near" style="background:var(--navy-2);border:1px solid var(--navy-3);color:#fff;border-radius:4px;padding:5px 10px;cursor:pointer;font-size:13px">用現在的局數和比分（前後各差 1）</button></div>
        </div>
      </div>`;
    $("#board").querySelectorAll("details[data-key]").forEach((d) => d.addEventListener("toggle", () => { if (d.open) S.open.add(d.dataset.key); else S.open.delete(d.dataset.key); }));
    get("/api/re-table").then((t) => {
      const c = t.cells.find((x) => x.outs === S.outs && x.bases === basesCode());
      const el = $("#board-re"); if (el && c) el.textContent = c.RE.toFixed(2);
    }).catch(() => {});
  }

  let qTimer = null;
  function changed(board = true) {
    if (board) renderBoard();
    clearTimeout(qTimer);
    qTimer = setTimeout(() => { if (route() === "query") renderQuery(); }, 120);
  }
  $("#board").addEventListener("click", (e) => {
    const baseEl = e.target.closest(".base");
    if (baseEl) { toggleBase(+baseEl.dataset.bit); return; }
    const lamp = e.target.closest(".lamp");
    if (lamp) { const k = +lamp.dataset.out; S.outs = S.outs >= k ? k - 1 : k; changed(); return; }
    const st = e.target.closest("[data-step]");
    if (st) {
      const d = +st.dataset.d;
      if (st.dataset.step === "inning") S.inning = Math.min(12, Math.max(1, S.inning + d));
      else S.diff = Math.min(30, Math.max(-30, S.diff + d));
      changed();
      return;
    }
    const pq = e.target.closest("[data-preset-q]");
    if (pq) {
      const x = PRESETS[+pq.dataset.presetQ];
      S.outs = x.o; S.r1 = !!(x.b & 1); S.r2 = !!(x.b & 2); S.r3 = !!(x.b & 4);
      S.inning = x.inning; S.half = x.half; S.diff = x.diff;
      if (route() !== "query") location.hash = "#query"; else changed();
      return;
    }
    const hb = e.target.closest("[data-half]");
    if (hb) { S.half = hb.dataset.half; changed(); return; }
    const mb = e.target.closest("[data-mode]");
    if (mb) { S.mode = mb.dataset.mode; changed(); return; }
    const rb = e.target.closest("[data-role]");
    if (rb) { S.role = rb.dataset.role; changed(); return; }
    const hd = e.target.closest("[data-hand]");
    if (hd) { S.hand = hd.dataset.hand; changed(); return; }
    if (e.target.id === "f-near") {
      S.f.inningMin = Math.max(1, S.inning - 1); S.f.inningMax = Math.min(20, S.inning + 1);
      S.f.diffMin = S.diff - 1; S.f.diffMax = S.diff + 1; changed();
    }
  });
  $("#board").addEventListener("keydown", (e) => {
    const baseEl = e.target.closest(".base");
    if (baseEl && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); toggleBase(+baseEl.dataset.bit, true); }
  });
  $("#board").addEventListener("change", (e) => {
    if (e.target.id === "f-on") { S.filterOn = e.target.checked; changed(); return; }
    if (e.target.id === "tb-on") { S.tiebreak = e.target.checked; changed(); return; }
    if (e.target.dataset.f) { S.f[e.target.dataset.f] = e.target.value; changed(false); return; }
    if (e.target.dataset.season) {
      const y = +e.target.dataset.season;
      S.f.seasons = e.target.checked ? [...S.f.seasons, y].sort() : S.f.seasons.filter((v) => v !== y);
      changed(false);
    }
  });
  function toggleBase(bit, refocus = false) {
    if (bit === 1) S.r1 = !S.r1; if (bit === 2) S.r2 = !S.r2; if (bit === 4) S.r3 = !S.r3;
    changed();
    if (refocus) { const el = document.querySelector(`.base[data-bit="${bit}"]`); if (el) el.focus(); }
  }

  // ---------------- Query view ----------------
  let queryToken = 0;
  async function renderQuery() {
    const token = ++queryToken;
    const main = $("#main");
    const body = requestBody();
    let sc, tc, wpr, prof;
    const wpReq = gameOver() ? Promise.resolve({ error: "第 9 局起下半局主隊已領先，比賽已經結束，沒有勝率可算。" })
      : STATIC ? Promise.resolve(offlineWP(body))
      : gameOver() ? Promise.resolve({ error: "第 9 局起下半局主隊已領先，比賽已經結束，沒有勝率可算。" })
      : post("/api/win-prob", body).catch((err) => ({ error: err.message }));
    try {
      [sc, tc, wpr, prof] = await Promise.all([post("/api/scenario", body), post("/api/tactics", body), wpReq,
        S.mode === "player" ? get("/api/players").then((x) => x.players.find((p) => p.id === S.player)).catch(() => null) : null]);
    } catch (err) {
      if (token === queryToken) main.innerHTML = errorBox(err);
      return;
    }
    if (token !== queryToken) return;
    const o = S.outs, b = basesCode();
    const re = sc.run_expectancy;
    const base = tc.baseline;
    const seasons = Object.entries(re.by_season || {});
    const wpOk = wpr && !wpr.static && !wpr.error;
    const W = wpOk ? wpr.win_prob.batting : null;
    const PL = wpOk && wpr.player ? wpr.player : null;
    CTX = { pl: PL, prof };
    const more = (key, title, body) => `<details class="more" data-key="${key}" ${S.open.has(key) ? "open" : ""}><summary>${title}</summary><div class="more-body">${body}</div></details>`;
    main.innerHTML = `
      ${guideBox()}
      <h1 class="situation">第 ${S.inning} 局${halfText(S.half)}，${diffText(S.diff)}，${stateTitle(o, b)}</h1>
      ${gameOver() ? `<div class="callout">第 9 局起下半局主隊已經領先，比賽在這之前就結束了，下面只列這個壘況的一般數字。</div>` : ""}
      ${PL ? playerBanner(PL, prof, re) : S.mode === "player" && !wpOk ? `<div class="callout">特化模式需要勝率模型，現在算不出來，下面是通用結果。</div>` : ""}
      <h2 class="sec">該短打嗎？該盜壘嗎？</h2>
      ${wpOk ? summaryCard(wpr) : ""}
      <div class="decide">${stealDecision(wpOk ? wpr : null, tc)}${buntDecision(wpOk ? wpr : null, tc)}</div>
      <p class="basis">${wpOk ? `以「贏球機會」計算，已把局數、上下半局和比分算進去；${PL ? `陳晨威用他自己的資料，其他打者和跑者當作聯盟平均水準。` : "兩隊都當作聯盟平均水準。"}${STATIC ? "（離線版：在這台電腦上計算）" : ""}` : STATIC ? "離線版沒有載入勝率資料，上面改用「這半局平均得分」判斷，沒有考慮局數和比分。" : wpr && wpr.error ? esc(wpr.error) : ""}</p>

      <h2 class="sec">現在的局勢</h2>
      <div class="tiles">
        <div class="tile"><span class="k">贏球機會 ${qTip("照聯盟平均水準的兩隊，從現在打下去，我們贏球的機會。中職有和局，和局算半場勝；上面戰術卡的加減也用同一個基準。")}</span>
          ${PL && PL.W_player != null ? `<span class="v num">${pct(PL.W_player, 0)}</span><span class="s">陳晨威打擊；一般打者 ${pct(PL.W_league, 0)}（${pp(PL.dW)}）</span>`
            : `<span class="v num">${W ? pct(W.value, 0) : "—"}</span><span class="s">${W ? `贏 ${pct(W.win, 0)}・和 ${pct(W.tie, 1)}（算半場）・輸 ${pct(W.loss, 0)}` : STATIC ? "需要線上版" : "—"}</span>`}</div>
        <div class="tile"><span class="k">這半局平均再得 ${qTip("歷史上從這個出局數、壘況到這半局結束，平均還能拿幾分（得分期望值，RE）。不是得分的機率。")}</span>
          <span class="v num">${f2(re.mean)}<small> 分</small></span><span class="s">歷史 ${int(re.n)} 次</span></div>
        <div class="tile"><span class="k">這半局至少得 1 分 ${qTip(`歷史上遇到這個局面，這半局最後有得分的比例：${int(base.p_score.k)} / ${int(base.p_score.n)}`)}</span>
          <span class="v num">${pct(base.p_score.pct, 0)}</span><span class="s">每 10 次約 ${Math.round(base.p_score.pct * 10)} 次</span></div>
      </div>
      ${sc.filtered ? filteredBlock(sc.filtered) : ""}

      <h2 class="sec">想知道為什麼？</h2>
      ${PL && prof ? more("player", `陳晨威的資料：特化模式用了哪些、怎麼用`, playerBlock(prof, PL)) : ""}
      ${wpOk ? more("wp", "盜壘和短打的勝率是怎麼算的", wpDetails(wpr)) : ""}
      ${more("tactics", "用「這半局平均得分」比較正常打擊、短打、盜壘", tacticsBlock(tc, sc))}
      ${more("re", "這半局平均得分的細節（各年度、標準誤）", reDetails(re, seasons))}
      ${more("outcomes", "這個局面，歷史上打者打出什麼結果", outcomesBlock(sc) + transitionsBlock(sc))}
      ${more("bunt", "有短打動作的打席，後來得分比較多還是比較少", buntBlock(sc))}
      ${more("limits", "限制與注意事項", `<ul class="reading">${(sc.interpretation || []).map((l) => `<li>${esc(l)}</li>`).join("")}</ul>
        <div class="callout neutral small">${(sc.caveats || []).map(esc).join("<br>")}</div>`)}
      ${footer()}`;
    main.querySelectorAll("details[data-key]").forEach((d) => d.addEventListener("toggle", () => { if (d.open) S.open.add(d.dataset.key); else S.open.delete(d.dataset.key); }));
    const gx = $("#guide-x"); if (gx) gx.addEventListener("click", () => { store.set("tdc-guide-seen", "1"); $("#guide").remove(); });
  }

  let _wpl = null;
  function offlineWP(body) {
    if (!STATIC.wpModel || !window.WPLite) return { static: true };
    try {
      _wpl = _wpl || window.WPLite.create(STATIC.wpModel);
      const b = (body.runner_on_first ? 1 : 0) + (body.runner_on_second ? 2 : 0) + (body.runner_on_third ? 4 : 0);
      return _wpl.compare(body.inning, body.half === "top" ? 0 : 1, body.outs, b, body.score_diff, body.tiebreak, body.player, body.role, body.pitcher_hand);
    } catch (e) { return { error: e.message }; }
  }

  let CTX = { pl: null, prof: null };
  function playerBanner(pl, prof, re) {
    if (pl.role === "batter") {
      return `<div class="callout player"><b>特化模式：陳晨威在打擊區（${esc(pl.hand_label)}）</b><br>
        換他打，贏球機會 <span class="num">${pct(pl.W_player, 1)}</span>，一般打者 ${pct(pl.W_league, 1)}（${pp(pl.dW)}）；
        這半局平均再得 <span class="num">${f2(pl.RE_player)}</span> 分，一般打者 ${f2(re.mean)} 分。
        ${prof ? `<br><span class="small muted">他的長處是不容易三振（${pct(prof.batting.table[0].player, 0)}，聯盟 ${pct(prof.batting.table[0].league, 0)}）、三壘安打多、很少被雙殺；全壘打率和聯盟差不多。</span>` : ""}</div>`;
    }
    const st = prof ? prof.steal : null;
    return `<div class="callout player"><b>特化模式：陳晨威在壘上跑壘</b><br>
      下面的盜壘卡用他自己的成功率${st ? `（2023–2026 共 ${int(st.n)} 次、成功 ${pct(st.player_raw, 0)}，拉回後 ${pct(st.player, 0)}；聯盟 ${pct(st.league, 0)}）` : ""}，打者仍當作一般打者。
      ${basesCode() ? "" : "<br>現在壘上沒有跑者，請先點壘包放跑者。"}</div>`;
  }
  function playerBlock(p, pl) {
    const t = p.batting.table;
    const hk = pl.role === "batter" ? pl.hand : "any";
    const mixSel = p.batting.mix[hk] || p.batting.mix.any;
    const rows = t.map((r, i) => `<tr><td>${esc(r.label)}</td><td class="n">${pct(mixSel[i], 1)}</td><td class="n">${pct(r.league, 1)}</td><td class="n">${pp(mixSel[i] - r.league)}</td></tr>`).join("");
    const hand = p.batting.by_hand;
    const bt = p.backtest;
    const facts = `<div class="facts">
        <div class="fact"><span class="v num">${pct(p.steal.player_raw, 0)} → ${pct(p.steal.player, 0)}</span><span class="k">盜壘成功（${p.steal.k}/${p.steal.n}，拉回後；聯盟 ${pct(p.steal.league, 0)}）</span></div>
        <div class="fact"><span class="v num">${pct(p.bunt.player_raw, 0)} → ${pct(p.bunt.player, 0)}</span><span class="k">短打犧牲或更好（${p.bunt.k}/${p.bunt.n}；聯盟 ${pct(p.bunt.league, 0)}）</span></div>
        <div class="fact"><span class="v num">${pct(p.double_play.player_raw, 0)} → ${pct(p.double_play.player, 0)}</span><span class="k">滾地球變雙殺（${p.double_play.k}/${p.double_play.n}，拉回後；聯盟 ${pct(p.double_play.league, 0)}）</span></div>
        <div class="fact"><span class="v num">${f3(hand.R.AVG)}/${f3(hand.R.OBP)}/${f3(hand.R.SLG)}</span><span class="k">對右投（${int(hand.R.n_pa)} 打席，計算用）</span></div>
        <div class="fact"><span class="v num">${f3(hand.L.AVG)}/${f3(hand.L.OBP)}/${f3(hand.L.SLG)}</span><span class="k">對左投（${int(hand.L.n_pa)} 打席，計算用）</span></div>
      </div>
      <p class="small muted">箭頭左邊是他的原始比例，右邊是往聯盟平均拉回後、計算用的數字。觸擊動作的打席共 ${p.bunt.bunt_pa_all} 次，其中 ${p.bunt.bunt_hits} 次是安打。${esc(p.steal.detail)}。</p>`;
    const tb = p.batting.table, cat = (c) => tb.find((r) => r.cat === c);
    const why = `<div class="panel"><h3>為什麼做陳晨威：快又能打，教練最兩難</h3>
      <p class="small">陳晨威速度快（盜壘拉回後 ${pct(p.steal.player, 0)}、短打上壘比例 ${pct(p.bunt.player_better, 0)}，聯盟 ${pct(p.bunt.league_better, 0)}），
      又不容易三振、長打不少（三振 ${pct(cat("K").player, 0)}，聯盟 ${pct(cat("K").league, 0)}；三壘安打 ${pct(cat("3B").player, 1)}，聯盟 ${pct(cat("3B").league, 1)}）。
      壘上有人時，教練常卡在「叫他短打」還是「讓他打」。這個模式就是把兩邊放在同一把尺（贏球機會）上比。</p>
      <ul class="reading small">
        <li><b>讓他打</b>：用他八種打擊結果的比例（含三振、長打、雙殺），每種結果之後的贏球機會加權平均；他保送或安打上壘後，如果盜壘划算，也把那部分價值算進來。</li>
        <li><b>叫他短打</b>：分成犧牲成功、短打上壘、失敗三種，用他自己的比例；失敗用歷史上失敗短打之後的實際局面（含雙殺）。</li>
        <li><b>結論</b>：短打的贏球機會高過讓他打，才建議短打；卡片上換成「成功率要超過多少」。</li>
      </ul>
      <p class="small muted"><b>Rebas 進階數據怎麼用：</b>攻擊指數 OPS、攻擊指數+ OPS+、加權製造得分+ wRC+ 都是把同一批打擊結果濃縮成一個數字，模型已直接用八種結果，不重複放入，只用來介紹他（2026 年 wRC+ 131、OPS+ 137）。
      情境得分能力 RE24、勝率提升 WPA 是實際發生的結果，含運氣和教練用法，所以不當輸入，拿來驗證模型（見下方「模型準不準」）。</p></div>`;
    return `${why}<p class="lede">特化模式只換掉一件事：${pl.role === "batter" ? "<b>這個打席的打者</b>改成陳晨威（用他的打擊結果分布、雙殺比例、短打成功率與短打上壘比例，以及他上壘後的盜壘價值）" : "<b>盜壘的跑者</b>改成陳晨威（用他的盜壘成功率）"}。其他打者、跑者、投手、守備仍當作聯盟平均。</p>
      ${pl.role === "runner" ? facts : ""}
      <div class="panel table-wrap"><h3>各年度（打擊率／上壘率／長打率）</h3><table><thead><tr><th>年度</th><th class="r">打席</th><th class="r">打擊率</th><th class="r">上壘率</th><th class="r">長打率</th><th class="r">全壘打</th><th>來源</th></tr></thead>
        <tbody>${p.seasons.map((x) => `<tr><td>${x.season}</td><td class="n">${int(x.PA)}</td><td class="n">${f3(x.AVG)}</td><td class="n">${f3(x.OBP)}</td><td class="n">${f3(x.SLG)}</td><td class="n">${x.HR}</td><td class="small">${esc(x.source)}</td></tr>`).join("")}</tbody></table></div>
      <div class="panel table-wrap"><h3>一個打席打出什麼（不含觸擊打席）</h3><table><thead><tr><th>結果</th><th class="r">陳晨威${hk === "any" ? "" : (hk === "R" ? "對右投" : "對左投")}（計算用）</th><th class="r">聯盟平均</th><th class="r">差距</th></tr></thead><tbody>${rows}</tbody></table>
        <p class="small muted">2023–2026 四季共 ${int(p.batting.n_pa)} 個打席（逐打席資料），再加 ${p.batting.shrink_m} 個「聯盟平均打席」拉回，避免把運氣當成能力。</p></div>
      ${pl.role === "batter" ? facts : ""}
      <div class="callout neutral small"><b>模型準不準？</b>在他 2023–2026 實際遇到的 ${int(bt.n)} 個局面，模型預測他每個打席比聯盟平均多貢獻 <b>${f3(bt.predicted_per_pa)}</b> 分，實際是 <b>${f3(bt.actual_per_pa)}</b> 分（合計 ${bt.predicted_total} vs ${bt.actual_total} 分）。
        ${bt.by_season ? `<table class="small" style="margin-top:6px"><thead><tr><th>年度</th><th class="r">模型預測</th><th class="r">實際</th><th class="r">Rebas RE24</th><th class="r">Rebas 扣聯盟平均</th></tr></thead><tbody>${bt.by_season.map((r) => `<tr><td>${r.season}</td><td class="n">${r.predicted.toFixed(1)}</td><td class="n">${r.actual.toFixed(1)}</td><td class="n">${r.rebas_re24.toFixed(1)}</td><td class="n">${r.rebas_vs_league.toFixed(1)}</td></tr>`).join("")}</tbody></table>
        <span class="muted">Rebas 的得分表比中職實際得分高一些，平均打席的 RE24 是負的，扣掉聯盟平均後才和我們同一個基準。</span>` : ""}</div>
      <p class="small"><b>沒有拿來計算的：</b></p><ul class="reading">${p.not_used.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
      <p class="small muted">2026 分項（Rebas 球員頁，只列參考）：得點圈 OPS ${f3(p.reference_only.risp_OPS)}、兩出局 ${f3(p.reference_only.by_outs_OPS["2"])}、同場第 3 次對決 ${f3(p.reference_only.times_faced_OPS["3+"])}。${esc(p.source_note)} 2026 逐打席算出的 ${int(p.check_2026.PA)} 個打席、${f3(p.check_2026.AVG)}/${f3(p.check_2026.OBP)}/${f3(p.check_2026.SLG)} 與 Rebas 球員頁一致。</p>`;
  }

  function guideBox() {
    if (store.get("tdc-guide-seen")) return "";
    return `<div class="guide" id="guide"><div><b>這個計算機專門回答兩個問題：現在該不該短打？該不該盜壘？</b>
      <ol><li>在「現在的比賽情況」設定第幾局、上半或下半、比分</li><li>點壘包放跑者，點燈號設定出局數</li><li>下面直接看盜壘、短打要多少成功率才划算；想看數字再點開「想知道為什麼」</li></ol></div>
      <button type="button" id="guide-x">知道了</button></div>`;
  }

  function reDetails(re, seasons) {
    return `<div class="facts" style="margin-top:4px">
      <div class="fact"><span class="v num">${f3(re.mean)}</span><span class="k">四季平均（分）</span></div>
      <div class="fact"><span class="v num">${int(re.n)}</span><span class="k">歷史樣本</span></div>
      <div class="fact"><span class="v num">${f3(re.se)}</span><span class="k">標準誤 ${qTip("平均值大概會差多少。數字越小，平均越可靠。")}</span></div>
      ${seasons.map(([y, v]) => `<div class="fact"><span class="v num">${f3(v.mean)}</span><span class="k">${y} 年（${int(v.n)} 次）</span></div>`).join("")}</div>
      <p class="small muted">這不是「${Math.round(re.mean * 100)}% 機率得分」，也不是每次都會得到 ${f2(re.mean)} 分，而是許多次的平均。${re.note ? "（" + esc(re.note) + "）" : ""}</p>`;
  }

  // ----- 總結：直接寫出贏球機會最高的選項 -----
  // 正常打擊（特化時是讓陳晨威打）、短打、盜壘各用「以歷史（或陳晨威）成功率嘗試」的贏球機會比較。
  // 差距 ≥ 1 個百分點：建議；0.3–1：略好；< 0.3：差不多（仍寫出略高的那個）。
  const leanChip = (gap, yes, no) => (Math.abs(gap) < 0.01 ? "幾乎打平" : gap > 0 ? yes : no);
  function summaryCard(w) {
    const pl = CTX.pl, W0 = w.baseline.W;
    const o = Object.fromEntries(w.options.map((x) => [x.key, x]));
    const cands = [{ key: "normal", label: pl && pl.role === "batter" ? "讓陳晨威打" : "正常打擊", v: W0 }];
    const skipped = [], notes = [];
    const st = o.steal, bu = o.bunt;
    if (st && st.available) {
      const sn = st.history && st.history.success ? st.history.success.n : 0;
      const sName = st.name.replace(/^.*?(盜[二三本]壘)$/, "$1");
      const meRun = pl && pl.role === "runner" && st.model.p_used_league != null;
      if (st.model.expected_value == null) skipped.push("盜壘（歷史樣本太少）");
      else if (sn >= 30 || meRun) {
        cands.push({ key: "steal", label: (meRun ? "陳晨威" : "") + sName, v: st.model.expected_value });
        if (sn < 30) notes.push(`陳晨威${sName}：這個局面四季只跑過 ${int(sn)} 次，用他的盜壘能力推估成功率約 ${pct(st.model.p_used, 0)}，假設是挑好時機才跑`);
      } else skipped.push(`${sName}（這個局面四季只跑過 ${int(sn)} 次，成功率估不準；若照全聯盟同類 ${pct(st.model.p_used, 0)} 去跑，贏球機會約 ${pct(st.model.expected_value, 1)}，僅供參考）`);
    }
    if (bu && bu.available && bu.model) {
      if (bu.model.expected_value != null) cands.push({ key: "bunt", label: pl && pl.role === "batter" ? "叫陳晨威短打" : "短打", v: bu.model.expected_value });
      else skipped.push("短打（歷史樣本太少）");
    }
    if (cands.length < 2) return "";
    cands.sort((a, b) => b.v - a.v);
    const [best, second] = cands, gap = best.v - second.v;
    const tone = gap >= 0.0095 ? "yes" : gap >= 0.003 ? "mid" : "even";
    const head = gap >= 0.0095 ? `建議：${best.label}` : gap >= 0.003 ? `建議：${best.label}（略好）` : `${best.label}和${second.label}差不多，略偏${best.label}`;
    const why = gap >= 0.0095 ? `比第二好的「${second.label}」多 ${(gap * 100).toFixed(1)} 個百分點的贏球機會。`
      : gap >= 0.003 ? `只比「${second.label}」多 ${(gap * 100).toFixed(1)} 個百分點，差距小，臨場狀況（守備站位、投手、捕手）可以改變結論。`
      : `兩者相差不到 0.3 個百分點，選哪個都可以。`;
    const list = cands.map((c) => `${c.label} <span class="num">${pct(c.v, 1)}</span>`).join("｜");
    return `<div class="summary ${tone}"><p class="sk">現在建議</p><p class="sa">${head}</p><p class="sd">${why}<br>贏球機會：${list}${notes.length ? `<br><span class="muted">注意：${notes.join("、")}</span>` : ""}${skipped.length ? `<br><span class="muted">未列入：${skipped.join("、")}</span>` : ""}</p>
      <p class="sn">短打、盜壘用${pl ? (pl.role === "batter" ? "陳晨威自己的短打比例、一般跑者的盜壘成功率" : "陳晨威的盜壘成功率、歷史短打成功率") : "歷史成功率"}去試，算出平均的贏球機會。</p></div>`;
  }

  // ----- decision cards -----
  function decisionCard(kind, tone, title, answer, detail, chip) {
    return `<article class="dcard ${tone}"><p class="dk">${title}</p><p class="da">${answer}</p>
      ${chip ? `<span class="chip ${tone}">${chip}</span>` : ""}<p class="dd">${detail}</p></article>`;
  }
  function stealDecision(w, tc) {
    const t = tc.options.find((x) => x.key === "steal");
    const wo = w ? w.options.find((x) => x.key === "steal") : null;
    const pl = CTX.pl;
    if (!t || !t.available) return decisionCard("steal", "off", pl && pl.role === "runner" ? "盜壘（陳晨威跑）" : "盜壘", "沒有可以盜的壘",
      pl && pl.role === "runner" ? "壘上沒有跑者。先在左邊點壘包，放陳晨威上壘。" : "壘上沒有跑者。");
    const ps = wo ? wo.model.p_star_wp : t.model.p_star;
    const lg = t.model.p_used;
    const s = t.history.success;
    const plRun = pl && pl.role === "runner" && wo && wo.model.p_used_league != null;
    const plBat = pl && pl.role === "batter" && wo && wo.model.p_star_wp_league != null;
    const name = t.name + (plRun ? "（陳晨威跑）" : plBat ? "（陳晨威打擊中）" : "");
    const meLine = plRun ? `陳晨威在這個局面的成功率約 ${pct(wo.model.p_used, 0)}（一般跑者 ${pct(wo.model.p_used_league, 0)}）。` : "";
    const lgS = plBat ? wo.model.p_star_wp_league : null;
    const lgTxt = lgS == null ? "" : lgS >= 1 ? "也不划算" : lgS <= 0 ? "都划算" : pct(lgS, 0);
    const same = lgS != null && ps != null && Math.round(lgS * 100) === Math.round(ps * 100);
    const batLine = plBat ? (same ? `跑的是一般跑者；陳晨威在打擊，門檻和一般打者在打擊時差不多（${lgTxt}）。`
      : `跑的是一般跑者；陳晨威在打擊，被抓比較可惜（一般打者在打擊時 ${lgTxt}）。`) : "";
    if (ps == null) return decisionCard("steal", "off", name, "算不出門檻", "成功和失敗後的局面價值相同。");
    if (plRun && ps > 0 && ps < 1) {
      const me = wo.model.p_used, st = CTX.prof ? CTX.prof.steal : null;
      const gap2 = me - ps;
      const tone2 = gap2 > 0.03 ? "yes" : gap2 < -0.03 ? "no" : "mid";
      const chip2 = gap2 > 0.03 ? "陳晨威跑就划算" : gap2 < -0.03 ? "陳晨威跑也不划算" : leanChip(gap2, "略划算", "略不划算");
      const why = st ? `他四季盜壘 ${int(st.k)}/${int(st.n)}，拉回後 ${pct(st.player, 0)}；這個局面約 ${pct(me, 0)}，一般跑者 ${pct(wo.model.p_used_league, 0)}。` : "";
      if (!(s && s.n >= 30)) return decisionCard("steal", tone2, name,
        `成功率要超過 <span class="num">${pct(ps, 0)}</span>；陳晨威約 <span class="num">${pct(me, 0)}</span>`,
        `這個局面四季只跑過 ${int(s ? s.n : 0)} 次（成功 ${int(s ? s.k : 0)} 次），所以先用全聯盟同類盜壘 ${pct(t.history.league_same_target.pct, 0)}，往這個局面的實際紀錄拉到 ${pct(wo.model.p_used_league, 0)}，再套上他的盜壘能力（四季 ${st ? `${int(st.k)}/${int(st.n)}` : "—"}）得到約 ${pct(me, 0)}。這仍是「挑好時機才跑」的成功率，投捕沒有破綻時要打折。`, chip2);
      return decisionCard("steal", tone2, name, `成功率要超過 <span class="num">${pct(ps, 0)}</span>；陳晨威約 <span class="num">${pct(me, 0)}</span>`, why, chip2);
    }
    if (ps >= 1) return decisionCard("steal", "no", name, "不建議跑", `這個比分下，就算一定成功，贏球機會也不會變高；被抓的代價比較大。${plRun ? meLine + "跑再快也不划算。" : batLine}`, "不划算");
    if (ps <= 0) return decisionCard("steal", "yes", name, "放心跑", `就算被抓，贏球機會也不會變低。${meLine}${batLine}`, "划算");
    const L = t.history.league_same_target;
    const fewLeague = !(s && s.n >= 30) && (!L || L.n < 30);
    const gap = lg == null || fewLeague ? 0 : lg - ps;
    const tone = fewLeague || !(s && s.n >= 30) ? "mid" : gap > 0.03 ? "yes" : gap < -0.03 ? "no" : "mid";
    const fewHere = !(s && s.n >= 30);
    const chip = fewLeague ? "歷史太少人跑，無法判斷" : fewHere ? "很少人在這裡跑，不列入建議" : gap > 0.03 ? "一般跑者就划算" : gap < -0.03 ? "一般跑者不划算" : leanChip(gap, "一般跑者略划算", "一般跑者略不划算");
    const seen = s && s.n >= 30 ? `歷史上這個局面跑了 ${int(s.n)} 次，成功 ${pct(s.pct, 0)}。`
      : fewLeague ? `四季全聯盟只有 ${int(L ? L.n : 0)} 次${t.model.success_state.includes("得 1 分") ? "盜本壘" : "同類盜壘"}，樣本太少，看不出一般成功率。`
      : `這個局面四季只跑過 ${int(s ? s.n : 0)} 次。全聯盟同類盜壘 ${pct(lg, 0)}，但那是教練挑好時機才跑的結果，不代表這裡隨時跑都有這個成功率，所以不列入建議。`;
    const reLine = plBat ? batLine
      : wo && t.model.p_star != null ? `只看這半局平均得分的話，門檻是 ${pct(t.model.p_star, 0)}。` : "";
    return decisionCard("steal", tone, name, `跑者成功率要超過 <span class="num">${pct(ps, 0)}</span> 才值得跑`, `${seen}${reLine}`, chip);
  }
  function idealText(m) {
    const walkoff = m.ideal_runs > 0 && S.half === "bottom" && S.inning >= 9 && m.ideal_value >= 0.9995;
    if (walkoff) return "打者出局、三壘跑者回來得分，再見贏球";
    return `${m.ideal_runs > 0 ? "三壘跑者回來得分，" : ""}變成 ${esc(m.ideal_state)}`;
  }
  function buntDecision(w, tc) {
    const t = tc.options.find((x) => x.key === "bunt");
    const wo = w ? w.options.find((x) => x.key === "bunt") : null;
    if (!t || !t.available) {
      return decisionCard("bunt", "off", CTX.pl && CTX.pl.role === "batter" ? "短打（陳晨威）" : "短打（犧牲觸擊）", "這個局面通常不短打", S.outs === 2 ? "兩出局後打者出局就換邊，犧牲觸擊沒有意義。" : "壘上沒有跑者可以推進。");
    }
    const useWp = wo && wo.model && wo.model.ideal_delta != null;
    const m = useWp ? wo.model : t.model;
    const ps = useWp ? m.p_star_wp : m.p_star;
    const sr = m.success_rate || {};
    const enough = (sr.n || 0) >= 30;
    const fmt = (x) => (useWp ? pct(x, 0) : `${f2(x)} 分`);
    const W0 = useWp ? w.baseline.W : tc.baseline.RE;
    const sVal = useWp ? (m.W_success != null ? m.W_success : m.ideal_value) : m.ideal_sacrifice_value;
    const fVal = m.fail_value;
    const unit = useWp ? "贏球機會" : "這半局平均得分";
    const okText = useWp ? idealText(m) : `變成 ${esc(m.ideal_sacrifice_state)}`;
    const plB = useWp && CTX.pl && CTX.pl.role === "batter" && m.W_swing != null;
    const plR = useWp && CTX.pl && CTX.pl.role === "runner";
    const name = t.name + (plB ? "（陳晨威）" : "");
    const lgP = plB ? (m.p_star_wp_league_same != null ? m.p_star_wp_league_same : m.p_star_wp_league) : null;
    const lgTh = plB ? (lgP == null || lgP >= 1 ? "一般打者就算全成功也不划算" : lgP <= 0 ? "一般打者失敗也不吃虧" : `一般打者門檻 ${pct(lgP, 0)}`) : "";
    const runNote = plR ? "<br>陳晨威在壘上，這張卡的打者當作一般打者。" : "";
    // 卡片只放兩行：成功／失敗後的變化、歷史（或他的）成功率；細節放在「盜壘和短打的勝率是怎麼算的」
    const swing = plB ? `讓陳晨威打 <span class="num">${fmt(W0)}</span>｜` : "";
    const both = `${swing}成功 <span class="num">→ ${fmt(sVal)}</span>｜失敗 <span class="num">→ ${fmt(fVal)}</span>（${unit}）`;
    const hist = enough ? `<br>歷史上這個壘況短打成功 ${pct(sr.pct, 0)}（${int(sr.n)} 次，含短打上壘 ${pct(sr.pct_better, 0)}）。`
      : `<br>這個壘況歷史上只有 ${int(sr.n || 0)} 次短打，樣本太少。`;
    if (ps == null || ps >= 1) return decisionCard("bunt", "no", name, plB ? "不建議短打，讓陳晨威打" : "不建議短打",
      `就算一定成功，${unit}也比不上${plB ? "讓陳晨威打" : "正常打擊"}。<br>${both}${runNote}`, "成功了也不划算");
    if (plB && ps > 0 && m.player_success != null) {
      const gap2 = m.player_success - ps;
      const tone2 = gap2 > 0.03 ? "yes" : gap2 < -0.03 ? "no" : "mid";
      const chip2 = gap2 > 0.03 ? "陳晨威短打划算" : gap2 < -0.03 ? "讓陳晨威打比較好" : leanChip(gap2, "短打略好", "讓他打略好");
      const d2 = `讓他打 <span class="num">${pct(m.W_swing, 1)}</span>｜他短打 <span class="num">${pct(m.W_bunt_player, 1)}</span>（贏球機會）`
        + `<br>他短打成功約 ${pct(m.player_success, 0)}（其中上壘 ${pct(m.player_better, 0)}）；${lgTh}。`;
      return decisionCard("bunt", tone2, name, `短打成功率要超過 <span class="num">${pct(ps, 0)}</span>；陳晨威約 <span class="num">${pct(m.player_success, 0)}</span>`, d2, chip2);
    }
    if (ps <= 0) return decisionCard("bunt", "yes", name, "可以短打", `就算失敗，${unit}也不會變低。<br>${both}${runNote}`, "划算");
    const gap = enough ? sr.pct - ps : 0;
    const tone = !enough ? "mid" : gap > 0.03 ? "yes" : gap < -0.03 ? "no" : "mid";
    const chip = !enough ? "歷史樣本太少，無法判斷" : gap > 0.03 ? "一般短打就划算" : gap < -0.03 ? "一般短打不划算" : leanChip(gap, "一般短打略划算", "一般短打略不划算");
    return decisionCard("bunt", tone, name, `短打成功率要超過 <span class="num">${pct(ps, 0)}</span> 才值得`, both + hist + runNote, chip);
  }

  // ----- win probability (query view) -----
  function wpDetails(w) {
    const b = w.win_prob.batting;
    const W0 = w.baseline.W;
    const bar = `<div class="wpbar" role="img" aria-label="勝 ${pct(b.win, 0)}、和 ${pct(b.tie, 1)}、敗 ${pct(b.loss, 0)}">
        <span class="w" style="width:${b.win * 100}%"></span><span class="t" style="width:${b.tie * 100}%"></span><span class="l" style="width:${b.loss * 100}%"></span></div>
      <div class="wpbar-key"><span><i class="w"></i>勝 ${pct(b.win, 1)}</span><span><i class="t"></i>和 ${pct(b.tie, 1)}</span><span><i class="l"></i>敗 ${pct(b.loss, 1)}</span></div>`;
    const opts = Object.fromEntries(w.options.map((o) => [o.key, o]));
    return `<p class="lede">同一個壘況，比分和局數不同，戰術的價值就不同。「門檻」是成功率至少要多少，嘗試後的贏球機會才不會比不做還低。</p>
      ${bar}
      <div class="tactic-cards wp-cards">${wpStealCard(opts.steal, W0)}${wpBuntCard(opts.bunt, opts.normal, W0)}</div>
      <ul class="reading">${w.reading.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>
      <p class="small muted">贏球機會＝贏的機會＋和局機會的一半，攻擊方角度。${esc(w.win_prob.rules)}。方法與準確度見「勝率表」頁。</p>`;
  }

  function wpStealCard(o, W0) {
    if (!o || !o.available) return `<div class="tcard off"><h3>盜壘</h3><p class="small">${esc((o && o.reason) || "此局面沒有可盜的壘")}</p></div>`;
    const m = o.model, s = o.history.success;
    const pw = m.p_star_wp;
    const pwText = pw == null ? "—" : pw >= 1 ? "不划算" : pw <= 0 ? "都划算" : pct(pw, 0);
    const ev = m.expected_value;
    return `<div class="tcard"><h3>${esc(o.name)}</h3>
      <p class="layer">損益兩平成功率</p>
      <dl><dt>以勝率計</dt><dd style="color:var(--orange)">${pwText}</dd><dt>以得分期望計</dt><dd>${pct(m.p_star_re, 0)}</dd>
      <dt>${m.p_used_league != null ? "陳晨威估計" : "歷史成功率"}</dt><dd data-tip="${esc(m.p_source)}${s && s.n ? `<br>本局面 ${kn(s)}` : ""}">${pct(m.p_used, 0)}</dd></dl>
      ${pw != null && pw > 0 && pw < 1 ? wpGauge(s, pw, m.p_star_re) : ""}
      <p class="layer">勝率（攻擊方）</p>
      <dl><dt>不跑${m.p_star_wp_league != null ? "（陳晨威打）" : ""}</dt><dd>${pct(W0, 1)}</dd><dt>成功後</dt><dd data-tip="${esc(m.success_state)}">${pct(m.W_success, 1)}</dd>
      <dt>失敗後</dt><dd data-tip="${esc(m.fail_state)}">${pct(m.W_fail, 1)}</dd>
      <dt>以歷史成功率嘗試</dt><dd>${ev == null ? "—" : pct(ev, 1)}${ev == null ? "" : `<br><span class="small" style="font-weight:400">${pp(ev - W0)}</span>`}</dd></dl></div>`;
  }

  function wpBuntCard(o, normal, W0) {
    const nh = normal && normal.history;
    const histRow = (label, h) => (h && h.n ? `<dt>${label}<br><span class="small">n = ${int(h.n)}${h.note ? "・" + esc(h.note) : ""}</span></dt><dd>${pct(h.value, 1)}<br><span class="small" style="font-weight:400">${pp(h.delta)}</span></dd>` : "");
    if (!o || !o.available) {
      return `<div class="tcard off"><h3>短打（犧牲觸擊）</h3><p class="small">兩出局或無人在壘時，通常不是犧牲觸擊的情境。</p>
        <p class="layer">歷史：打完後的平均勝率</p><dl>${histRow("正常打擊", nh)}</dl></div>`;
    }
    const m = o.model, sr = m.success_rate || {};
    const psTxt = m.p_star_wp == null || m.p_star_wp >= 1 ? "一定成功也不划算" : m.p_star_wp <= 0 ? "失敗也不吃虧" : pct(m.p_star_wp, 0);
    return `<div class="tcard"><h3>${esc(o.name)}</h3>
      <p class="layer">損益兩平成功率</p>
      <dl><dt>以勝率計</dt><dd style="color:var(--orange)">${psTxt}</dd>
      <dt>歷史：犧牲或更好<br><span class="small">n = ${int(sr.n || 0)}${(sr.n || 0) < 30 ? "・樣本太少" : `・犧牲 ${pct(sr.pct_ideal, 0)}＋更好 ${pct(sr.pct_better, 0)}`}</span></dt><dd>${sr.n ? pct(sr.pct, 0) : "—"}</dd></dl>
      ${m.player_success != null ? `<p class="layer">陳晨威打擊時</p>
      <dl><dt>讓他打</dt><dd>${pct(m.W_swing, 1)}</dd><dt>他短打（期望）</dt><dd>${pct(m.W_bunt_player, 1)}</dd>
      <dt>他短打成功<br><span class="small">犧牲 ${pct(m.player_ideal, 0)}＋上壘 ${pct(m.player_better, 0)}</span></dt><dd>${pct(m.player_success, 0)}</dd>
      <dt>一般打者門檻<br><span class="small">同樣算法</span></dt><dd>${m.p_star_wp_league_same == null ? "—" : m.p_star_wp_league_same >= 1 ? "不划算" : pct(m.p_star_wp_league_same, 0)}</dd></dl>
      <p class="small muted">短打上壘時打者上一壘、跑者各進一壘，他在一壘之後還可以盜壘，都算進去了。</p>` : ""}
      <p class="layer">成功（打者出局、跑者各進一壘）</p>
      <dl><dt>之後局面</dt><dd style="font-family:var(--text);font-size:13px;font-weight:400">${idealText(m)}</dd>
      <dt>贏球機會</dt><dd>${pct(W0, 1)} → ${pct(m.ideal_value, 1)}</dd>
      <dt>得分期望變化</dt><dd>${sgn(m.re_ideal_delta)} 分</dd></dl>
      <p class="layer">失敗（歷史上失敗短打的平均，含雙殺、野選）</p>
      <dl><dt>之後局面</dt><dd style="font-family:var(--text);font-size:13px;font-weight:400">${esc(m.fail_state)}</dd>
      <dt>贏球機會</dt><dd>${pct(W0, 1)} → ${pct(m.fail_value, 1)}</dd></dl>
      <p class="layer">歷史：打完後的平均勝率（含選擇偏誤）</p>
      <dl>${histRow("有觸擊代碼", o.history)}${histRow("正常打擊", nh)}</dl></div>`;
  }

  function wpGauge(s, pw, pr) {
    const W = 300, x = (p) => 10 + p * (W - 20);
    const close = pr != null && Math.abs(pr - pw) < 0.12;
    let g = `<div class="gauge"><svg viewBox="0 0 ${W} 50" role="img" aria-label="成功率與兩種門檻">
      <line x1="10" x2="${W - 10}" y1="24" y2="24" stroke="var(--line)" stroke-width="6" stroke-linecap="round"/>`;
    [0, 0.25, 0.5, 0.75, 1].forEach((t) => (g += `<text x="${x(t)}" y="47" text-anchor="middle" style="font-size:10.5px;fill:var(--muted)">${t * 100}%</text>`));
    if (s && s.n && s.ci_low != null) {
      g += `<g data-tip="本局面成功率 <b>${pct(s.pct)}</b>（${kn(s)}）<br>95% 區間 ${pct(s.ci_low)}–${pct(s.ci_high)}">
        <line x1="${x(s.ci_low)}" x2="${x(s.ci_high)}" y1="24" y2="24" stroke="var(--navy)" stroke-width="6" stroke-linecap="round"/>
        <circle cx="${x(s.pct)}" cy="24" r="6.5" fill="#fff" stroke="var(--navy)" stroke-width="2.5"/></g>`;
    }
    if (pr != null) g += `<g data-tip="以得分期望計的門檻 <b>${pct(pr)}</b>"><line x1="${x(pr)}" x2="${x(pr)}" y1="12" y2="36" stroke="var(--slate)" stroke-width="2" stroke-dasharray="3 2"/><text x="${x(pr) + (close ? (pr > pw ? 3 : -3) : 0)}" y="9" text-anchor="${close ? (pr > pw ? "start" : "end") : "middle"}" style="font-size:10px;fill:var(--slate)">RE</text></g>`;
    g += `<g data-tip="以勝率計的門檻 <b>${pct(pw)}</b>"><line x1="${x(pw)}" x2="${x(pw)}" y1="12" y2="36" stroke="var(--orange)" stroke-width="3"/><text x="${x(pw) + (close ? (pr > pw ? -3 : 3) : 0)}" y="9" text-anchor="${close ? (pr > pw ? "end" : "start") : "middle"}" style="font-size:10px;fill:var(--orange);font-weight:700">勝率</text></g>`;
    return g + `</svg></div>`;
  }

  function filteredBlock(fl) {
    const r = fl.run_expectancy;
    return `<div class="callout"><b>條件篩選：${esc(fl.filters)}</b><br>
      符合條件的歷史紀錄 <span class="num" style="font-size:17px">${int(r.n)}</span> 筆，平均剩餘得分 <span class="num" style="font-size:17px">${f3(r.mean)}</span>
      ${r.se != null ? `（標準誤 ${f3(r.se)}）` : ""} ${noteTag(r.note)}<br><span class="muted small">${esc(fl.caveat)} 下方的戰術比較也改用這個子集合的歷史紀錄；模型估計仍用全聯盟 RE。</span></div>`;
  }

  // ----- tactics -----
  function tacticsBlock(tc, sc) {
    const v0 = tc.baseline.RE;
    const opts = tc.options;
    const rowsAvail = opts.filter((o) => o.available);
    // scale
    const vals = [v0];
    rowsAvail.forEach((o) => {
      const h = o.history;
      if (h.mean != null) { vals.push(h.mean + 1.96 * (h.se || 0)); vals.push(h.mean - 1.96 * (h.se || 0)); }
      if (o.model.expected_runs != null) vals.push(o.model.expected_runs);
      if (o.model.ideal_sacrifice_value != null) vals.push(o.model.ideal_sacrifice_value);
    });
    // 點圖不需要從 0 開始：依資料範圍取刻度，讓差距看得清楚
    const lo0 = Math.max(0, Math.min(...vals)), hi0 = Math.max(...vals);
    const step = [0.05, 0.1, 0.2, 0.25, 0.5, 1].find((s) => (hi0 - lo0) / s <= 6) || 1;
    const xmin = Math.max(0, Math.floor((lo0 - step * 0.3) / step) * step);
    const xmax = Math.ceil((hi0 + step * 0.3) / step) * step;
    const W = 760, L = 200, R = 120, rowH = 64, top = 34;
    const H = top + opts.length * rowH + 28;
    const x = (v) => L + ((Math.max(xmin, Math.min(xmax, v)) - xmin) / (xmax - xmin)) * (W - L - R);
    const ticks = [];
    for (let t = xmin; t <= xmax + 1e-9; t += step) ticks.push(+t.toFixed(2));
    let svg = `<svg class="tactic-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="三種戰術的預期得分比較">`;
    ticks.forEach((t) => {
      svg += `<line x1="${x(t)}" x2="${x(t)}" y1="${top - 6}" y2="${H - 24}" stroke="var(--line)" stroke-width="1"/>
              <text x="${x(t)}" y="${H - 6}" text-anchor="middle">${t}</text>`;
    });
    svg += `<line x1="${x(v0)}" x2="${x(v0)}" y1="${top - 14}" y2="${H - 24}" stroke="var(--orange)" stroke-width="2" stroke-dasharray="5 4"/>
            <text x="${x(v0)}" y="${top - 18}" text-anchor="middle" style="fill:var(--orange);font-weight:700">不採取戰術 ${f3(v0)}</text>`;
    opts.forEach((o, i) => {
      const cy = top + i * rowH + rowH / 2;
      svg += `<text class="row-name" x="0" y="${cy - 2}">${esc(o.name)}</text>`;
      if (!o.available) {
        svg += `<text class="row-sub" x="0" y="${cy + 17}">${esc(o.reason || "此局面通常不是這個戰術的情境")}</text>`;
        return;
      }
      const h = o.history, m = o.model;
      svg += `<text class="row-sub" x="0" y="${cy + 17}">歷史樣本 n = ${int(h.n)}${h.note ? "・" + h.note : ""}</text>`;
      if (o.key === "bunt" && m.ideal_sacrifice_value != null) {
        const xi = x(m.ideal_sacrifice_value);
        svg += `<g data-tip="理想犧牲（打者出局、跑者各進一壘）→ ${esc(m.ideal_sacrifice_state)}<br>RE <b>${f3(m.ideal_sacrifice_value)}</b>（${sgn(m.ideal_vs_state)}）">
          <line x1="${xi}" x2="${xi}" y1="${cy - 13}" y2="${cy + 13}" stroke="var(--slate)" stroke-width="2"/>
          <text x="${xi}" y="${cy + 26}" text-anchor="middle" style="font-size:11px">理想犧牲</text>
          <rect x="${xi - 8}" y="${cy - 16}" width="16" height="44" fill="transparent"/></g>`;
      }
      if (h.mean != null && h.se != null) {
        const lo = x(h.mean - 1.96 * h.se), hi = x(h.mean + 1.96 * h.se);
        svg += `<g data-tip="<b>歷史描述</b>：${esc(h.definition)}<br>平均剩餘得分 <b>${f3(h.mean)}</b>，95% 區間 ${f3(h.mean - 1.96 * h.se)}–${f3(h.mean + 1.96 * h.se)}<br>n = ${int(h.n)}">
          <line x1="${lo}" x2="${hi}" y1="${cy + 6}" y2="${cy + 6}" stroke="var(--navy)" stroke-width="2"/>
          <circle cx="${x(h.mean)}" cy="${cy + 6}" r="6" fill="#fff" stroke="var(--navy)" stroke-width="2.2"/>
          <rect x="${lo - 4}" y="${cy - 4}" width="${hi - lo + 8}" height="20" fill="transparent"/></g>`;
      }
      if (m.expected_runs != null) {
        const xm = x(m.expected_runs);
        svg += `<g data-tip="<b>模型估計</b>：${esc(m.method)}<br>預期得分 <b>${f3(m.expected_runs)}</b>（${sgn(m.expected_runs - v0)}）">
          <rect x="${xm - 6}" y="${cy - 16}" width="12" height="12" transform="rotate(45 ${xm} ${cy - 10})" fill="var(--navy)"/>
          <rect x="${xm - 10}" y="${cy - 22}" width="20" height="22" fill="transparent"/></g>`;
        const d = m.expected_runs - v0;
        svg += `<text class="val" x="${W - R + 16}" y="${cy - 1}">${f3(m.expected_runs)}</text>
                <text x="${W - R + 16}" y="${cy + 17}" class="${d >= 0 ? "delta-up" : "delta-down"}">${sgn(d)} 分</text>`;
      }
    });
    svg += `</svg>`;

    return `<section class="block">
      <h2>正常打擊、短打、盜壘，放在同一把尺上</h2>
      <p class="lede">以這半局的平均得分（RE）比較，橫軸只顯示資料所在的範圍。菱形是用 RE 與成功率推算的模型估計；空心圓是實際採取該行為的歷史打席平均與 95% 區間，含教練選擇偏誤，不代表因果效果。</p>
      <div class="legend"><span><i class="key-model"></i>模型估計</span><span><i class="key-hist"></i>歷史描述（±95%）</span><span><i class="key-base"></i>不採取戰術的 RE</span></div>
      <div class="panel">${svg}</div>
      <div class="tactic-cards">${opts.map((o) => tacticCard(o, v0)).join("")}</div>
      <h3 style="margin-top:22px">判讀</h3>
      <ul class="reading">${tc.reading.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>
    </section>`;
  }

  const kn = (o) => (o && o.n ? `${int(o.k)} / ${int(o.n)}` : "—");
  function tacticCard(o, v0) {
    if (!o.available) {
      return `<div class="tcard off"><h3>${esc(o.name)}</h3><p class="small">${esc(o.reason || "兩出局或無人在壘時，通常不採取犧牲觸擊；下方只列歷史描述。")}</p>
        ${o.history && o.history.n ? `<dl><dt>有觸擊代碼的打席</dt><dd>${int(o.history.n)}</dd><dt>平均剩餘得分</dt><dd>${f3(o.history.mean)}</dd></dl>` : ""}</div>`;
    }
    const h = o.history, m = o.model;
    let hist = `<dt>平均剩餘得分</dt><dd>${f3(h.mean)}</dd><dt>與局面 RE 差</dt><dd>${sgn(h.diff_vs_state)}</dd><dt>之後至少得 1 分</dt><dd data-tip="${kn(h.p_score)}">${pct(h.p_score && h.p_score.pct)}</dd>`;
    let model = "";
    if (o.key === "normal") {
      model = `<dt>預期得分</dt><dd>${f3(m.expected_runs)}</dd>`;
    } else if (o.key === "bunt") {
      hist += `<dt>犧牲觸擊成功</dt><dd>${kn(h.sacrifice)}</dd><dt>觸擊安打</dt><dd>${kn(h.bunt_hit)}</dd><dt>雙殺</dt><dd>${kn(h.double_play)}</dd>`;
      model = `<dt>理想犧牲後</dt><dd style="font-family:var(--text);font-size:13px;font-weight:400">${esc(m.ideal_sacrifice_state)}</dd><dt>理想犧牲 RE</dt><dd>${f3(m.ideal_sacrifice_value)}（${sgn(m.ideal_vs_state)}）</dd>`;
    } else if (o.key === "steal") {
      const s = h.success, lg = h.league_same_target;
      hist = `<dt>本局面成功</dt><dd>${kn(s)}（${pct(s.pct, 0)}）</dd><dt>全聯盟同類</dt><dd>${kn(lg)}（${pct(lg.pct, 0)}）</dd>` + hist;
      model = `<dt>成功後</dt><dd style="font-family:var(--text);font-size:13px;font-weight:400">${esc(m.success_state)}</dd>
        <dt>失敗後</dt><dd style="font-family:var(--text);font-size:13px;font-weight:400">${esc(m.fail_state)}</dd>
        <dt>損益兩平成功率</dt><dd>${pct(m.p_star, 1)}</dd><dt>採用成功率</dt><dd data-tip="${esc(m.p_source)}">${pct(m.p_used, 1)}</dd>
        <dt>預期得分</dt><dd>${f3(m.expected_runs)}（${sgn(m.expected_runs - v0)}）</dd>`;
    }
    return `<div class="tcard"><h3>${esc(o.name)} ${noteTag(h.note)}</h3>
      <p class="layer">歷史描述</p><dl>${hist}</dl>
      <p class="layer">模型估計</p><dl>${model}</dl>
      ${o.key === "steal" ? stealGauge(h.success, m.p_star) : ""}
      <p class="small muted" style="margin:10px 0 0">${esc(h.definition)}</p></div>`;
  }

  function stealGauge(s, pStar) {
    const W = 300, x = (p) => 10 + p * (W - 20);
    let g = `<div class="gauge"><svg viewBox="0 0 ${W} 46" role="img" aria-label="成功率與損益兩平門檻">
      <line x1="10" x2="${W - 10}" y1="20" y2="20" stroke="var(--line)" stroke-width="6" stroke-linecap="round"/>`;
    [0, 0.25, 0.5, 0.75, 1].forEach((t) => (g += `<text x="${x(t)}" y="42" text-anchor="middle" style="font-size:10.5px;fill:var(--muted)">${t * 100}%</text>`));
    if (s && s.n && s.ci_low != null) {
      g += `<g data-tip="本局面成功率 <b>${pct(s.pct)}</b>（${kn(s)}）<br>95% 區間 ${pct(s.ci_low)}–${pct(s.ci_high)}">
        <line x1="${x(s.ci_low)}" x2="${x(s.ci_high)}" y1="20" y2="20" stroke="var(--navy)" stroke-width="6" stroke-linecap="round"/>
        <circle cx="${x(s.pct)}" cy="20" r="6.5" fill="#fff" stroke="var(--navy)" stroke-width="2.5"/></g>`;
    }
    if (pStar != null) {
      g += `<g data-tip="損益兩平成功率 <b>${pct(pStar)}</b>：高於它，嘗試的預期得分才不低於不跑"><line x1="${x(pStar)}" x2="${x(pStar)}" y1="6" y2="32" stroke="var(--orange)" stroke-width="3"/>
        <text x="${x(pStar)}" y="5" text-anchor="middle" style="font-size:10px;fill:var(--orange);font-weight:700" dy="0">門檻</text></g>`;
    }
    return g + `</svg></div>`;
  }

  // ----- outcomes -----
  function outcomesBlock(sc) {
    const rows = sc.outcomes;
    const v0 = sc.run_expectancy.mean;
    const maxPct = Math.max(...rows.map((r) => r.pct));
    const xmax = niceMax(Math.max(v0, ...rows.map((r) => r.mean_runs_remaining)) * 1.05);
    const dot = (v) => {
      const X = (t) => 6 + (t / xmax) * 188;
      const cls = v > v0 ? "var(--orange)" : "var(--bin-4)";
      return `<svg viewBox="0 0 200 22" preserveAspectRatio="none" aria-hidden="true">
        <line x1="6" x2="194" y1="11" y2="11" stroke="var(--line)"/>
        <line x1="${X(v0)}" x2="${X(v0)}" y1="2" y2="20" stroke="var(--orange)" stroke-dasharray="3 3" stroke-width="1.5"/>
        <line x1="${X(Math.min(v, v0))}" x2="${X(Math.max(v, v0))}" y1="11" y2="11" stroke="${cls}" stroke-width="2"/>
        <circle cx="${X(v)}" cy="11" r="5" fill="${cls}"/></svg>`;
    };
    return `<section class="block">
      <h2>同一個局面，打席結果讓後續得分差很多</h2>
      <p class="lede">各類打席結果的占比，以及從打席開始算起的平均剩餘得分。虛線是這個局面的 RE ${f3(v0)}；橘色高於、藍灰低於。</p>
      <div class="panel table-wrap"><table>
        <thead><tr><th>結果類別</th><th class="bar-cell">占比</th><th class="r">筆數</th><th style="width:26%">平均剩餘得分</th><th class="r">分</th><th class="r">與 RE 差</th></tr></thead>
        <tbody>${rows.map((r) => `<tr>
          <td>${esc(r.category)} ${noteTag(r.note)}</td>
          <td class="bar-cell" data-tip="${esc(r.category)}：<b>${int(r.n)}</b> / ${int(sc.run_expectancy.n)}（${pct(r.pct)}）"><div style="display:flex;align-items:center;gap:8px"><div class="hbar" style="width:${(r.pct / maxPct) * 78}%"></div><span class="num" style="font-size:15px">${pct(r.pct)}</span></div></td>
          <td class="n">${int(r.n)}</td>
          <td class="dotcell" data-tip="本打席得分 ${f3(r.mean_runs_on_play)}＋打席後 ${f3(r.mean_runs_after)}＝<b>${f3(r.mean_runs_remaining)}</b>">${dot(r.mean_runs_remaining)}</td>
          <td class="n">${f3(r.mean_runs_remaining)}</td>
          <td class="n" style="color:${r.mean_runs_remaining > v0 ? "var(--orange)" : "var(--slate)"}">${sgn(r.mean_runs_remaining - v0)}</td></tr>`).join("")}</tbody></table></div>
    </section>`;
  }

  function transitionsBlock(sc) {
    return `<section class="block">
      <h2>打完這個打席，下一個局面通常是…</h2>
      <p class="lede">同半局下一個真實打席開始時的局面（前 8 種），以及該局面的 RE 與實際打席後平均得分。</p>
      <div class="panel table-wrap"><table>
        <thead><tr><th>下一個局面</th><th class="r">占比</th><th class="r">筆數</th><th class="r">本打席得分</th><th class="r">之後平均得分</th><th class="r">該局面 RE</th></tr></thead>
        <tbody>${sc.transitions.map((t) => {
          const b = t.next_state === "half_end" ? null : +t.next_state.split("-")[1];
          return `<tr><td>${b == null ? "" : miniDiamond(b)} ${esc(t.label)}</td><td class="n">${pct(t.pct)}</td><td class="n">${int(t.n)}</td>
            <td class="n">${f3(t.mean_runs_on_play)}</td><td class="n">${f3(t.mean_runs_after)}</td><td class="n">${f3(t.next_state_RE)}</td></tr>`;
        }).join("")}</tbody></table></div>
    </section>`;
  }

  function buntBlock(sc) {
    const bc = sc.bunt_comparison;
    const a = bc.with_bunt_code, z = bc.without_bunt_code;
    if (!a.n) return `<section class="block"><h2>觸擊歷史比較</h2><p class="lede">這個局面沒有記錄到觸擊代碼的打席。</p></section>`;
    const rows = [["有觸擊代碼", a], ["未偵測觸擊代碼", z]];
    const xmax = niceMax(Math.max(...rows.map(([, r]) => (r.mean || 0) + 1.96 * (r.se || 0))) * 1.05);
    const W = 640, L = 150, R = 80, X = (v) => L + (Math.max(0, v) / xmax) * (W - L - R);
    let svg = `<svg class="tactic-chart" viewBox="0 0 ${W} 110" role="img" aria-label="觸擊代碼組比較">`;
    rows.forEach(([name, r], i) => {
      const cy = 28 + i * 40;
      svg += `<text class="row-name" x="0" y="${cy + 5}">${name}</text>`;
      if (r.mean == null) return;
      const lo = X(r.mean - 1.96 * (r.se || 0)), hi = X(r.mean + 1.96 * (r.se || 0));
      svg += `<g data-tip="${name}：n = ${int(r.n)}<br>平均剩餘得分 <b>${f3(r.mean)}</b>（標準誤 ${f3(r.se)}）">
        <rect x="${L}" y="${cy - 8}" width="${Math.max(2, X(r.mean) - L)}" height="16" rx="0" fill="${i === 0 ? "var(--bin-3)" : "var(--bin-2)"}"/>
        <line x1="${lo}" x2="${hi}" y1="${cy}" y2="${cy}" stroke="var(--navy)" stroke-width="2"/>
        <line x1="${lo}" x2="${lo}" y1="${cy - 5}" y2="${cy + 5}" stroke="var(--navy)" stroke-width="2"/><line x1="${hi}" x2="${hi}" y1="${cy - 5}" y2="${cy + 5}" stroke="var(--navy)" stroke-width="2"/></g>
        <text class="val" x="${W - R + 12}" y="${cy + 6}">${f3(r.mean)}</text>`;
    });
    svg += `<text x="${L}" y="104">0</text><text x="${W - R}" y="104" text-anchor="end">${xmax}</text></svg>`;
    return `<section class="block">
      <h2>有觸擊代碼的打席，平均${bc.diff < 0 ? "少" : "多"} ${f3(Math.abs(bc.diff || 0))} 分</h2>
      <p class="lede">但這不能證明短打${bc.diff < 0 ? "有害" : "有效"}：會被安排短打的打者、比分與局數本來就不同（選擇偏誤）；兩組差距約 ${bc.z != null ? Math.abs(bc.z).toFixed(1) : "—"} 個標準誤${bc.z != null && Math.abs(bc.z) < 2 ? "，還不到 2 個標準誤" : ""}。</p>
      <div class="panel">${svg}<p class="small muted" style="margin:6px 0 0">${esc(bc.definition)} 橫線為 ±95% 區間。</p></div>
      ${sc.bunt_attempt_results.length ? `<div class="panel table-wrap"><h3>有觸擊代碼的打席，最後的結果</h3><table>
        <thead><tr><th>結果</th><th class="r">比例</th><th class="r">筆數 / 全部</th><th class="r">平均剩餘得分</th></tr></thead>
        <tbody>${sc.bunt_attempt_results.slice(0, 10).map((r) => `<tr><td>${esc(RESULT_LABEL[r.result] || r.result)} <span class="muted small">${esc(r.result)}</span></td>
          <td class="n">${pct(r.pct)}</td><td class="n">${int(r.n)} / ${int(r.of)}</td><td class="n">${f3(r.mean_runs_remaining)}</td></tr>`).join("")}</tbody></table></div>` : ""}
    </section>`;
  }

  // ---------------- RE table view ----------------
  async function renderRE() {
    const main = $("#main");
    let t;
    try { t = await get("/api/re-table"); } catch (e) { main.innerHTML = errorBox(e); return; }
    const pick = (c) => (S.reSeason === "all" ? { RE: c.RE, n: c.n, se: c.se } : c.by_season[S.reSeason]);
    const cells = {}; t.cells.forEach((c) => (cells[`${c.outs}-${c.bases}`] = c));
    const cur = `${S.outs}-${basesCode()}`;
    let grid = `<div class="h"></div><div class="h">0 出局</div><div class="h">1 出局</div><div class="h">2 出局</div>`;
    for (let b = 0; b < 8; b++) {
      grid += `<div class="h row"><span class="code">${b}</span>${miniDiamond(b, 22)} ${BASES[b]}</div>`;
      for (let o = 0; o < 3; o++) {
        const c = cells[`${o}-${b}`], v = pick(c);
        const dark = v.RE >= 1.0;
        grid += `<button type="button" class="cell ${dark ? "dark" : ""} ${cur === `${o}-${b}` ? "sel" : ""}" style="background:${binColor(v.RE)}"
          data-o="${o}" data-b="${b}" data-tip="${stateLabel(o, b)}<br>RE <b>${f3(v.RE)}</b>　n = ${int(v.n)}　標準誤 ${f3(v.se)}<br>按一下查看這個局面"
          aria-label="${stateLabel(o, b)}，RE ${f3(v.RE)}，樣本 ${v.n}"><span class="re">${f3(v.RE)}</span><span class="n">n ${int(v.n)}</span></button>`;
      }
    }
    main.innerHTML = `
      <h1>24 種局面，這半局平均還能得幾分</h1>
      <p class="lede">出局數 × 壘況，共 24 格。每格是「從這個局面到半局結束，平均還能得幾分」（得分期望值），下方小字是歷史次數。點任一格可以直接看這個局面該怎麼打。</p>
      <p class="keypoint">無人出局、滿壘平均還能得 ${f2(pick(cells["0-7"]).RE)} 分；兩出局後，就算滿壘也只剩 ${f2(pick(cells["2-7"]).RE)} 分。</p>
      <div class="seg" role="group" aria-label="賽季">${[["all", "四季合併"], ["2023", "2023"], ["2024", "2024"], ["2025", "2025"], ["2026", "2026"]].map(([k, l]) =>
        `<button type="button" data-season="${k}" aria-pressed="${S.reSeason === k}">${l}</button>`).join("")}</div>
      <div class="panel" style="margin-top:14px"><div class="heat">${grid}</div>
        <div class="bins"><span><i style="background:var(--bin-1)"></i>&lt;0.3</span><span><i style="background:var(--bin-2)"></i>0.3–0.6</span><span><i style="background:var(--bin-3)"></i>0.6–1.0</span><span><i style="background:var(--bin-4)"></i>1.0–1.5</span><span><i style="background:var(--bin-5)"></i>≥1.5 分</span><span>橘框＝目前局面</span></div>
      </div>
      ${(() => { const all = Object.values(cells).map((c) => c.all || c).filter((c) => c && c.n != null); const mn = all.reduce((x, y) => (y.n < x.n ? y : x), all[0]);
        return `<div class="callout neutral">樣本最少的一格是${stateTitle(mn.outs, mn.bases)}（n = ${int(mn.n)}）。各季分開看時樣本只有合併的四分之一左右，年度間的差異要和標準誤一起看。</div>`; })()}
      ${footer()}`;
    main.querySelectorAll(".seg button").forEach((btn) => btn.addEventListener("click", () => { S.reSeason = btn.dataset.season; renderRE(); }));
    main.querySelectorAll(".cell").forEach((btn) => btn.addEventListener("click", () => {
      S.outs = +btn.dataset.o; const b = +btn.dataset.b; S.r1 = !!(b & 1); S.r2 = !!(b & 2); S.r3 = !!(b & 4);
      location.hash = "#query";
    }));
  }

  // ---------------- Steal view ----------------
  async function renderSteal() {
    const main = $("#main");
    let s, t;
    try { [s, t] = await Promise.all([get("/api/steals"), get("/api/re-table")]); } catch (e) { main.innerHTML = errorBox(e); return; }
    const c = s.counts;
    const rows = s.classic.filter((r) => r.attempts >= 5);
    const W = 760, L = 210, R = 150, rowH = 50, top = 30, H = top + rows.length * rowH + 26;
    const x0 = 0.3, x1 = 1.0, X = (p) => L + ((Math.max(x0, Math.min(x1, p)) - x0) / (x1 - x0)) * (W - L - R);
    let svg = `<svg class="tactic-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="盜壘成功率與損益兩平門檻">`;
    [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0].forEach((p) => (svg += `<line x1="${X(p)}" x2="${X(p)}" y1="${top - 8}" y2="${H - 22}" stroke="var(--line)"/><text x="${X(p)}" y="${H - 5}" text-anchor="middle">${Math.round(p * 100)}%</text>`));
    rows.forEach((r, i) => {
      const cy = top + i * rowH + rowH / 2;
      const small = r.attempts < 30;
      svg += `<text class="row-name" x="0" y="${cy}">${r.steal}・${r.outs} 出局</text><text class="row-sub" x="0" y="${cy + 17}">嘗試 ${int(r.attempts)} 次${small ? "・樣本偏少" : ""}</text>`;
      if (r.ci_low != null) {
        svg += `<g data-tip="${esc(r.state)} ${r.steal}<br>成功 <b>${int(r.success)} / ${int(r.attempts)}</b>（${pct(r.rate)}）<br>95% 區間 ${pct(r.ci_low)}–${pct(r.ci_high)}<br>另有牽制出局 ${r.pickoffs} 次">
          <line x1="${X(r.ci_low)}" x2="${X(r.ci_high)}" y1="${cy}" y2="${cy}" stroke="${small ? "var(--bin-3)" : "var(--navy)"}" stroke-width="3"/>
          <circle cx="${X(r.rate)}" cy="${cy}" r="7" fill="#fff" stroke="${small ? "var(--bin-3)" : "var(--navy)"}" stroke-width="2.5"/>
          <rect x="${X(r.ci_low) - 4}" y="${cy - 12}" width="${X(r.ci_high) - X(r.ci_low) + 8}" height="24" fill="transparent"/></g>`;
      }
      if (r.p_star != null) {
        svg += `<g data-tip="損益兩平 <b>${pct(r.p_star)}</b><br>不跑 ${f3(r.V0)}｜成功 ${f3(r.V_success)}｜失敗 ${f3(r.V_fail)}"><line x1="${X(r.p_star)}" x2="${X(r.p_star)}" y1="${cy - 14}" y2="${cy + 14}" stroke="var(--orange)" stroke-width="3"/><rect x="${X(r.p_star) - 6}" y="${cy - 16}" width="12" height="32" fill="transparent"/></g>`;
      }
      const vcol = r.verdict === "低於門檻" ? "var(--slate)" : r.verdict === "高於門檻" ? "var(--orange)" : "var(--muted)";
      svg += `<text class="val" x="${W - R + 14}" y="${cy}">${pct(r.rate, 0)} vs ${pct(r.p_star, 0)}</text><text x="${W - R + 14}" y="${cy + 17}" style="fill:${vcol}">${r.verdict || ""}</text>`;
    });
    svg += `</svg>`;

    const v = s.validation;
    const statusName = { ok: "重建成功", ambiguous: "多名跑者、無法判定是誰", mixed_unobserved: "同一球有其他推進且看不到結果", inconsistent_with_observed: "與觀察到的局面不一致", not_first_runner_event: "不是打席中第一個跑壘事件" };
    main.innerHTML = `
      <h1>盜壘：成功率要多高才划算</h1>
      ${(() => { const r1 = s.classic.find((r) => r.steal === "盜二壘" && r.outs === 1), r2 = s.classic.find((r) => r.steal === "盜二壘" && r.outs === 2);
        return r1 && r2 ? `<p class="keypoint">1 出局時盜二壘成功 ${pct(r1.rate, 0)}，低於門檻 ${pct(r1.p_star, 0)}，是最不划算的時機；2 出局時成功 ${pct(r2.rate, 0)}，高於門檻 ${pct(r2.p_star, 0)}。這裡只看平均得分，晚局比分接近時的門檻請看「勝率表」。</p>` : ""; })()}
      <p class="lede">四季整體盜壘成功率 ${pct(s.overall_rate)}（${int(c.SB)} ÷ (${int(c.SB)} + ${int(c.CS)} + ${int(c.CS_E)})），幾乎就落在無人出局盜二壘的損益兩平線上。拆開出局數看，結論並不一樣。</p>
      <div class="legend"><span><i class="key-hist"></i>實際成功率（±95% 區間）</span><span><i style="width:3px;height:14px;background:var(--orange)"></i>損益兩平門檻</span></div>
      <div class="panel">${svg}</div>
      <p class="small muted">只列嘗試至少 5 次的情境。門檻用 24 格 RE 推算：p* =（不跑 − 失敗）÷（成功 − 失敗）。未計牽制、暴投與失敗後跑者留壘等分支；成功率只計 SB、CS、CS_E，牽制出局另列。</p>

      <section class="block">
        <h2>這些盜壘是怎麼重建的</h2>
        <p class="lede">來源的打席局面（PA.outs、PA.bases）是「最後一球之前」的局面，已經包含打席中途的盜壘結果，所以不能直接拿來當盜壘當下的局面。我們改用前一個打席結束時的局面當起點，再依跑者紀錄推回盜壘後的局面。</p>
        <div class="grid-3">
          <div class="panel"><div class="num" style="font-size:44px;font-weight:600;line-height:1">${pct(s.reconstruction_rate)}</div><p class="small muted" style="margin:6px 0 0">${int(s.n_events)} 個盜壘相關事件中，重建出 ${int(s.n_reconstructed)} 個的起點與結果</p></div>
          <div class="panel"><div class="num" style="font-size:44px;font-weight:600;line-height:1">${pct(v.match_rate)}</div><p class="small muted" style="margin:6px 0 0">推論規則與可直接觀察的盜壘後局面一致（${int(v.n_match)} / ${int(v.n_checked)}）</p></div>
          <div class="panel"><div class="num" style="font-size:44px;font-weight:600;line-height:1">${pct(s.pa_bases_semantics.sb_rows_with_runner_on_2nd_in_PA_bases)}</div><p class="small muted" style="margin:6px 0 0">盜壘成功所在打席，PA.bases 已有人在二壘——就是這個語意造成的</p></div>
        </div>
        <div class="grid-2" style="margin-top:14px">
          <div class="panel table-wrap"><h3>重建狀態</h3><table><tbody>${Object.entries(s.status_counts).map(([k, n]) => `<tr><td>${statusName[k] || k}</td><td class="n">${int(n)}</td></tr>`).join("")}</tbody></table></div>
          <div class="panel table-wrap"><h3>各季跑者紀錄次數</h3><table><thead><tr><th>賽季</th><th class="r">SB</th><th class="r">CS</th><th class="r">CS_E</th><th class="r">PO</th><th class="r">成功率</th></tr></thead>
            <tbody>${Object.entries(s.records_by_season).map(([y, r]) => `<tr><td>${y}</td><td class="n">${int(r.SB)}</td><td class="n">${int(r.CS)}</td><td class="n">${int(r.CS_E)}</td><td class="n">${int(r.PO)}</td><td class="n">${pct(r.SB / (r.SB + r.CS + r.CS_E))}</td></tr>`).join("")}</tbody></table>
            <p class="small muted">SB 盜壘成功、CS 盜壘失敗、CS_E 失敗但因失誤上壘、PO 牽制出局。</p></div>
        </div>
      </section>

      <section class="block" id="calc">
        <h2>損益兩平計算機</h2>
        <p class="lede">任選起點、成功後與失敗後的局面，算出這個選擇至少要多高的成功率，預期得分才不低於什麼都不做。</p>
        <div class="presets">
          <button type="button" data-preset="0,1,0,2,0,1,0">盜二壘（0 出局）</button>
          <button type="button" data-preset="1,1,1,2,0,2,0">盜二壘（1 出局）</button>
          <button type="button" data-preset="1,2,1,4,0,2,0">盜三壘（1 出局）</button>
          <button type="button" data-preset="2,4,2,0,1,3,0">盜本壘（2 出局）</button>
          <button type="button" data-preset="0,3,0,6,0,2,2">雙盜壘（一二壘、0 出局；失敗以前導跑者出局計）</button>
        </div>
        <div class="calc" id="calc-form"></div>
        <div class="calc-out" id="calc-out"></div>
      </section>
      ${footer()}`;
    const re = {}; t.cells.forEach((cc) => (re[`${cc.outs}-${cc.bases}`] = cc.RE));
    renderCalc(re);
    main.querySelectorAll("[data-preset]").forEach((b) => b.addEventListener("click", () => {
      const [o, bb, so, sb, sr, fo, fb] = b.dataset.preset.split(",").map(Number);
      S.calc = { o, b: bb, so, sb, sr, fo, fb };
      if (b.dataset.preset === "0,3,0,6,0,2,2") S.calc = { o: 0, b: 3, so: 0, sb: 6, sr: 0, fo: 1, fb: 2 };
      renderCalc(re);
    }));
  }

  function renderCalc(re) {
    const C = S.calc;
    const outsSel = (key, max) => `<select data-c="${key}">${Array.from({ length: max + 1 }, (_, i) => `<option value="${i}" ${C[key] === i ? "selected" : ""}>${i === 3 ? "3（半局結束）" : i + " 出局"}</option>`).join("")}</select>`;
    const basesSel = (key) => `<select data-c="${key}">${BASES.map((l, i) => `<option value="${i}" ${C[key] === i ? "selected" : ""}>${i}｜${l}</option>`).join("")}</select>`;
    $("#calc-form").innerHTML = `
      <fieldset><legend>起點（不做任何事）</legend><label>出局數${outsSel("o", 2)}</label><label>壘況${basesSel("b")}</label></fieldset>
      <fieldset><legend>成功後</legend><label>出局數${outsSel("so", 3)}</label><label>壘況${basesSel("sb")}</label>
        <label>這一球得分<select data-c="sr">${[0, 1, 2, 3].map((r) => `<option value="${r}" ${C.sr === r ? "selected" : ""}>${r} 分</option>`).join("")}</select></label></fieldset>
      <fieldset><legend>失敗後</legend><label>出局數${outsSel("fo", 3)}</label><label>壘況${basesSel("fb")}</label></fieldset>`;
    $("#calc-form").querySelectorAll("select").forEach((sel) => sel.addEventListener("change", () => { S.calc[sel.dataset.c] = +sel.value; renderCalc(re); }));
    const val = (o, b) => (o >= 3 ? 0 : re[`${o}-${b}`]);
    const v0 = val(C.o, C.b), vs = val(C.so, C.sb) + C.sr, vf = val(C.fo, C.fb);
    let out;
    if (vs === vf) out = `<p class="error">成功與失敗的局面價值相同，無法計算門檻。</p>`;
    else {
      const p = (v0 - vf) / (vs - vf);
      const msg = p <= 0 ? "就算一定失敗也不吃虧（失敗後局面不比起點差）" : p >= 1 ? "就算一定成功，預期得分也不會比起點高" : `成功率至少 ${pct(p)} 才划算`;
      out = `<div><div class="big">${p > 0 && p < 1 ? pct(p) : "—"}</div><div class="muted small">${msg}</div></div>
        <div class="facts"><div class="fact"><span class="v num">${f3(v0)}</span><span class="k">起點 RE</span></div>
        <div class="fact"><span class="v num">${f3(vs)}</span><span class="k">成功後（含得分）</span></div>
        <div class="fact"><span class="v num">${f3(vf)}</span><span class="k">失敗後</span></div></div>`;
    }
    $("#calc-out").innerHTML = out;
  }

  // ---------------- Bunt view ----------------
  async function renderBunt() {
    const main = $("#main");
    let rows;
    try { rows = await get("/api/bunts"); } catch (e) { main.innerHTML = errorBox(e); return; }
    const shown = rows.filter((r) => r.n_bunt >= 30 && r.diff != null).sort((a, b) => a.outs - b.outs || a.bases - b.bases);
    const lim = Math.max(...shown.map((r) => Math.abs(r.diff) + 1.96 * r.se_diff));
    const xm = Math.ceil(lim * 10) / 10;
    const W = 760, L = 200, R = 110, rowH = 40, top = 26, H = top + shown.length * rowH + 26;
    const X = (v) => L + ((v + xm) / (2 * xm)) * (W - L - R);
    let svg = `<svg class="tactic-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="各局面觸擊代碼組與其他打席的得分差">`;
    for (let t = -xm; t <= xm + 1e-9; t += xm / 2) svg += `<line x1="${X(t)}" x2="${X(t)}" y1="${top - 8}" y2="${H - 22}" stroke="var(--line)"/><text x="${X(t)}" y="${H - 5}" text-anchor="middle">${t > 0 ? "+" : ""}${t.toFixed(2)}</text>`;
    svg += `<line x1="${X(0)}" x2="${X(0)}" y1="${top - 14}" y2="${H - 22}" stroke="var(--ink)" stroke-width="1.5"/><text x="${X(0)}" y="${top - 16}" text-anchor="middle">沒有差異</text>`;
    shown.forEach((r, i) => {
      const cy = top + i * rowH + rowH / 2;
      const lo = r.diff - 1.96 * r.se_diff, hi = r.diff + 1.96 * r.se_diff;
      const col = hi < 0 ? "var(--slate)" : lo > 0 ? "var(--orange)" : "var(--navy)";
      svg += `<text class="row-name" x="0" y="${cy + 5}" style="font-size:14px">${r.state}</text>
        <g data-tip="${r.state}<br>有觸擊代碼 ${int(r.n_bunt)} 筆，平均 ${f3(r.mean_bunt)}<br>其他 ${int(r.n_other)} 筆，平均 ${f3(r.mean_other)}<br>差 <b>${sgn(r.diff)}</b>（95% ${sgn(lo)} 到 ${sgn(hi)}）">
          <line x1="${X(lo)}" x2="${X(hi)}" y1="${cy}" y2="${cy}" stroke="${col}" stroke-width="2.5"/>
          <circle cx="${X(r.diff)}" cy="${cy}" r="6" fill="${col}"/>
          <rect x="${X(lo) - 4}" y="${cy - 12}" width="${X(hi) - X(lo) + 8}" height="24" fill="transparent"/></g>
        <text class="val" x="${W - R + 14}" y="${cy + 6}">${sgn(r.diff)}</text>`;
    });
    svg += `</svg>`;
    main.innerHTML = `
      <h1>短打：有短打動作的打席，後來得分是多是少？</h1>
      <p class="keypoint">${shown.length} 個樣本夠多的局面裡，有 ${shown.filter((r) => r.diff < 0).length} 個是「有短打動作的打席，之後平均得分比較少」。要不要短打是教練看情況決定的，所以這只是歷史紀錄，不等於短打本身的效果；想知道短打划不划算，請到「戰術建議」看犧牲觸擊成功後的贏球機會。</p>
      <p class="lede">每個局面比較「有觸擊代碼」與其他打席，從打席開始算起的平均剩餘得分差。只列出觸擊樣本至少 30 筆的局面。這是歷史描述：會被安排短打的打者、比分與局數本來就不同，所以差距不等於短打的效果。</p>
      <div class="legend"><span><i style="width:10px;height:10px;border-radius:50%;background:var(--slate)"></i>區間全在 0 以下</span><span><i style="width:10px;height:10px;border-radius:50%;background:var(--navy)"></i>區間跨過 0</span><span><i style="width:10px;height:10px;border-radius:50%;background:var(--orange)"></i>區間全在 0 以上</span></div>
      <div class="panel">${svg}</div>
      <section class="block"><h2>24 格完整數字</h2>
      <div class="panel table-wrap"><table><thead><tr><th>局面</th><th class="r">觸擊比例</th><th class="r">觸擊 n</th><th class="r">觸擊平均</th><th class="r">其他 n</th><th class="r">其他平均</th><th class="r">差</th><th class="r">標準誤數</th></tr></thead>
      <tbody>${rows.map((r) => `<tr><td>${miniDiamond(r.bases)} ${r.state}</td><td class="n">${pct(r.bunt_rate)}</td><td class="n">${int(r.n_bunt)}</td><td class="n">${f3(r.mean_bunt)}</td>
        <td class="n">${int(r.n_other)}</td><td class="n">${f3(r.mean_other)}</td><td class="n">${sgn(r.diff)}</td><td class="n">${r.z == null ? "—" : Math.abs(r.z).toFixed(1)}${r.n_bunt < 30 ? ` <span class="tag warn">樣本少</span>` : ""}</td></tr>`).join("")}</tbody></table></div></section>
      ${footer()}`;
  }

  // ---------------- Win probability view ----------------
  const wpColor = (v) => {
    if (v == null) return "transparent";
    const t = Math.min(1, Math.abs(v - 0.5) * 2);
    return v >= 0.5 ? `rgba(217, 98, 43, ${0.08 + 0.82 * t})` : `rgba(21, 35, 61, ${0.06 + 0.84 * t})`;
  };
  async function renderWP() {
    const main = $("#main");
    let v, tbl, grid, steals;
    try {
      [v, tbl, grid, steals] = await Promise.all([
        get("/api/wp-validation"), get(`/api/wp-table?half=${S.wpHalf}`), get("/api/wp-steal-grid"), get("/api/steals"),
      ]);
    } catch (e) { main.innerHTML = errorBox(e); return; }
    if (!v) { main.innerHTML = `<div class="error">尚未產生勝率模型驗證結果，請執行 <code>python src/wp_eval.py</code>。</div>`; return; }
    const val = v.validation, o = val.overall, d = val.model_vs_source, rc = val.recalibration_check;

    // heat table
    const heat = `<div class="panel table-wrap"><table class="wp-heat"><thead><tr><th>局數</th>${tbl.diffs.map((x) => `<th class="r">${x > 0 ? "+" : ""}${x}</th>`).join("")}</tr></thead>
      <tbody>${tbl.rows.map((r) => `<tr><td>${r.inning} 局${tbl.half_label}</td>${r.values.map((val2, j) => {
        const dd = tbl.diffs[j];
        if (val2 == null) return `<td class="na">—</td>`;
        const dark = Math.abs(val2 - 0.5) > 0.28;
        return `<td><button type="button" class="wpcell${dark ? " dark" : ""}" style="background:${wpColor(val2)}" data-wp="${r.inning},${dd}"
          data-tip="${r.inning} 局${tbl.half_label}開始・攻擊方${diffText(dd)}<br>勝率當量 <b>${pct(val2, 1)}</b><br>點一下帶入戰術建議">${Math.round(val2 * 100)}</button></td>`;
      }).join("")}</tr>`).join("")}</tbody></table>
      <p class="small muted">數字為攻擊方勝率當量（%）＝P(勝) + 0.5 × P(和)；欄位是攻擊方分差。半局開始、0 出局、無人在壘（第 10 局起為突破僵局的二壘有人）。${tbl.half === 1 ? "第 9 局起下半局攻擊方已領先＝比賽結束，以 — 表示。" : ""}</p></div>`;

    // steal grid
    const leagueRate = {}; (steals.classic || []).filter((r) => r.steal === "盜二壘").forEach((r) => (leagueRate[r.outs] = r));
    const gridRows = [0, 1, 2].map((outs) => {
      const rows = grid.rows.filter((r) => r.outs === outs);
      const lr = leagueRate[outs];
      return `<tr class="grp"><td colspan="${grid.diffs.length + 2}"><b>${outs} 出局・一壘有人</b>　得分期望門檻 ${pct(rows[0].p_star_re, 0)}${lr ? `｜歷史盜二壘成功率 ${pct(lr.rate, 0)}（${int(lr.success)} / ${int(lr.attempts)}）` : ""}</td></tr>` +
        rows.map((r) => `<tr><td>${r.inning} 局${r.half_label}</td>${r.cells.map((c, j) => {
          if (c == null) return `<td class="na">—</td>`;
          const lower = c < r.p_star_re - 0.02, higher = c > r.p_star_re + 0.02;
          const txt = c >= 1 ? "不划算" : pct(c, 0);
          return `<td class="n ${lower ? "lower" : higher ? "higher" : ""}" data-tip="${r.inning} 局${r.half_label}・${outs} 出局・攻擊方${diffText(grid.diffs[j])}<br>勝率門檻 <b>${c >= 1 ? "> 100%" : pct(c, 1)}</b>｜得分期望門檻 ${pct(r.p_star_re, 1)}">${txt}</td>`;
        }).join("")}<td class="n muted">${pct(r.p_star_re, 0)}</td></tr>`).join("");
    }).join("");
    const stealTable = `<div class="panel table-wrap"><table class="wp-grid"><thead><tr><th>局數</th>${grid.diffs.map((x) => `<th class="r">${x === 0 ? "同分" : (x > 0 ? "領先 " : "落後 ") + Math.abs(x)}</th>`).join("")}<th class="r">RE 門檻</th></tr></thead><tbody>${gridRows}</tbody></table>
      <div class="legend" style="margin-top:10px"><span><i style="width:14px;height:14px;background:var(--orange-soft)"></i>勝率門檻比 RE 門檻低 2 個百分點以上</span><span><i style="width:14px;height:14px;background:var(--bin-1)"></i>比 RE 門檻高 2 個百分點以上</span></div></div>`;

    // calibration chart
    const cal = val.calibration, cals = val.calibration_source;
    const S0 = 300, P = 40, X = (p) => P + p * (S0 - P - 10), Y = (p) => S0 - P - p * (S0 - P - 10);
    let cs = `<svg class="cal" viewBox="0 0 ${S0} ${S0}" role="img" aria-label="校準圖：預測勝率與實際結果">`;
    [0, 0.25, 0.5, 0.75, 1].forEach((t) => (cs += `<line x1="${X(t)}" x2="${X(t)}" y1="${Y(0)}" y2="${Y(1)}" stroke="var(--line)"/><line x1="${X(0)}" x2="${X(1)}" y1="${Y(t)}" y2="${Y(t)}" stroke="var(--line)"/>
      <text x="${X(t)}" y="${Y(0) + 16}" text-anchor="middle">${t * 100}%</text><text x="${X(0) - 6}" y="${Y(t) + 4}" text-anchor="end">${t * 100}%</text>`));
    cs += `<line x1="${X(0)}" y1="${Y(0)}" x2="${X(1)}" y2="${Y(1)}" stroke="var(--muted)" stroke-dasharray="4 4"/>`;
    cals.forEach((c) => (cs += `<circle cx="${X(c.pred)}" cy="${Y(c.obs)}" r="5" fill="#fff" stroke="var(--slate)" stroke-width="2" data-tip="homeWE ${esc(c.bin)}<br>預測 ${pct(c.pred)}｜實際 <b>${pct(c.obs)}</b><br>${int(c.n)} 打席・${int(c.n_games)} 場"/>`));
    cs += `<polyline fill="none" stroke="var(--orange)" stroke-width="2" points="${cal.map((c) => `${X(c.pred)},${Y(c.obs)}`).join(" ")}"/>`;
    cal.forEach((c) => (cs += `<circle cx="${X(c.pred)}" cy="${Y(c.obs)}" r="5.5" fill="var(--orange)" data-tip="本模型 ${esc(c.bin)}<br>預測 ${pct(c.pred)}｜實際 <b>${pct(c.obs)}</b><br>${int(c.n)} 打席・${int(c.n_games)} 場"/>`));
    cs += `<text x="${X(0.5)}" y="${S0 - 4}" text-anchor="middle">預測主隊勝率</text><text transform="translate(10 ${Y(0.5)}) rotate(-90)" text-anchor="middle">實際</text></svg>`;

    const phases = Object.keys(val.by_phase);
    const metricTable = `<table><thead><tr><th>方法</th><th class="r">Brier（整體）</th><th class="r">對數損失</th>${phases.map((p) => `<th class="r">Brier ${esc(p)}</th>`).join("")}</tr></thead><tbody>
      ${[["本模型", "model"], ["來源 homeWE", "source_homeWE"], ["常數（主隊勝率）", "constant"]].map(([n, k]) => `<tr><td>${n}</td><td class="n">${o[k].brier.toFixed(4)}</td><td class="n">${o[k].logloss.toFixed(4)}</td>${phases.map((p) => `<td class="n">${val.by_phase[p][k].brier.toFixed(4)}</td>`).join("")}</tr>`).join("")}
      </tbody></table><p class="small muted">越低越好。每個打席前預測一次，共 ${int(o.model.n)} 個打席、${int(v.scope.n_games)} 場；目標值為 ${esc(v.scope.target)}。延長賽樣本 ${int(val.by_phase["延長賽"] ? val.by_phase["延長賽"].model.n : 0)} 個打席。</p>`;

    const spots = `<table><thead><tr><th>局面（半局開始）</th><th class="r">場數</th><th class="r">實際</th><th class="r">本模型</th><th class="r">homeWE</th></tr></thead><tbody>
      ${val.spot_checks.map((r) => `<tr><td>${esc(r.label)}</td><td class="n">${int(r.n_games)}</td><td class="n" data-tip="±1.96 標準誤：${pct(Math.max(0, r.observed - 1.96 * r.se))}–${pct(Math.min(1, r.observed + 1.96 * r.se))}">${pct(r.observed, 1)}</td>
        <td class="n">${pct(r.model, 1)}</td><td class="n">${pct(r.source_homeWE, 1)}</td></tr>`).join("")}</tbody></table>
      <p class="small muted">攻擊方的勝率當量；只列至少 50 場的局面。滑過「實際」可看 95% 區間。</p>`;

    main.innerHTML = `
      <h1>勝率表：把局數、上下半局和比分算進來</h1>
      <p class="keypoint">同分或領先的晚局，盜壘門檻會比平常低；落後 2 分時反而變高。點下面的表格可以直接帶入局面。</p>
      <p class="lede">得分期望值（RE）只回答「這半局平均還能得幾分」。可是第 9 局同分時，多拿 1 分的價值遠大於第 2 局。這個模型用 24 格局面的半局得分分布，依中職規則往後推算整場比賽：第 9 局起的再見、12 局和局、2024 年起的突破僵局都算在內。</p>
      <div class="grid-3">
        <div class="panel"><div class="num" style="font-size:40px;font-weight:600;line-height:1">${o.model.brier.toFixed(4)}</div><p class="small muted" style="margin:6px 0 0">預測誤差（Brier 分數，越低越準）。資料來源附的 homeWE 是 ${o.source_homeWE.brier.toFixed(4)}，每場都猜主隊贏是 ${o.constant.brier.toFixed(4)}</p></div>
        <div class="panel"><div class="num" style="font-size:40px;font-weight:600;line-height:1">${d.brier_diff > 0 ? "+" : "−"}${Math.abs(d.brier_diff).toFixed(4)}</div><p class="small muted" style="margin:6px 0 0">本模型 − homeWE；95% 區間 ${d.ci_low.toFixed(4)} 到 ${d.ci_high.toFixed(4)}（以比賽為單位 bootstrap）${d.ci_high < 0 ? "，區間全在 0 以下" : ""}</p></div>
        <div class="panel"><div class="num" style="font-size:40px;font-weight:600;line-height:1">${rc.slope_mean.toFixed(2)}</div><p class="small muted" style="margin:6px 0 0">校準斜率（理想為 1）：領先方實際贏得比模型說的多，可能是強隊比較常領先</p></div>
      </div>

      <section class="block"><h2>各局數、比分的贏球機會</h2>
        <p class="lede">半局剛開始時，打擊的一方贏球的機會（%）。橫向是打擊方的比分，點任一格會帶入「戰術建議」，再加上出局數與跑者。</p>
        <div class="seg" role="group" aria-label="上下半局" style="margin-bottom:12px"><button type="button" data-wphalf="top" aria-pressed="${S.wpHalf === "top"}">上半（客隊進攻）</button><button type="button" data-wphalf="bottom" aria-pressed="${S.wpHalf === "bottom"}">下半（主隊進攻）</button></div>
        ${heat}</section>

      <section class="block"><h2>晚局盜二壘：比分不同，門檻就不同</h2>
        <p class="lede">一壘有人、跑者盜二壘至少要多高的成功率，勝率才不會下降。只看得分期望時，每種出局數只有一個門檻；換成勝率後，同分或領先時門檻明顯變低（多推進一個壘特別值錢），落後 2 分時反而變高（只差一個壘幫助不大，被抓代價更大）。</p>
        ${stealTable}</section>

      <section class="block"><h2>這個模型準不準</h2>
        <p class="lede">${esc(val.design)}。和來源資料附帶的 homeWE 用同一批打席比較。</p>
        <div class="panel table-wrap">${metricTable}</div>
        <div class="grid-2" style="margin-top:14px">
          <div class="panel"><h3>校準：預測幾成，實際就贏幾成嗎</h3>${cs}
            <div class="legend"><span><i style="width:10px;height:10px;border-radius:50%;background:var(--orange)"></i>本模型</span><span><i style="width:10px;height:10px;border-radius:50%;border:2px solid var(--slate)"></i>來源 homeWE</span><span><i class="key-base" style="border-top-color:var(--muted)"></i>完全校準</span></div>
            <p class="small muted">${esc(rc.reading)}校準斜率 ${rc.slope_mean.toFixed(2)}（各折 ${rc.slope_range[0]}–${rc.slope_range[1]}），校準後 Brier ${rc.brier_raw.toFixed(5)} → ${rc.brier_recalibrated.toFixed(5)}。</p></div>
          <div class="panel table-wrap"><h3>常見局面：模型 vs 實際</h3>${spots}</div>
        </div>
        <div class="callout neutral small">和局：實際 ${val.ties.observed} 場，其中打滿 12 局的 ${val.ties.observed_after_12} 場；模型賽前預期 ${val.ties.expected_pregame} 場。${esc(val.ties.note)}。另外 ${v.scope.excluded_short_games.length} 場因雨提前結束的比賽不列入評估。</div>
      </section>

      <details class="more" data-key="wp-method"><summary>方法與假設</summary><div class="more-body">
        <div class="grid-2">
          <div class="panel"><h3>怎麼算</h3><ul class="reading">${v.method.steps.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>
          <div class="panel"><h3>沒有算進去的</h3><ul class="reading">${v.method.assumptions.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>
        </div>
        <p class="small muted">目前規則：${esc(v.method.current_rules)}。程式：<code>win_prob.py</code>（模型）・<code>wp_eval.py</code>（驗證）・<code>wp_tactics.py</code>（戰術換算）。</p>
      </div></details>
      ${footer()}`;

    main.querySelectorAll("[data-wphalf]").forEach((btn) => btn.addEventListener("click", () => { S.wpHalf = btn.dataset.wphalf; renderWP(); }));
    main.querySelectorAll("[data-wp]").forEach((btn) => btn.addEventListener("click", () => {
      const [inn, dd] = btn.dataset.wp.split(",").map(Number);
      S.inning = inn; S.diff = dd; S.half = tbl.half === 0 ? "top" : "bottom"; S.outs = 0;
      S.r1 = false; S.r3 = false; S.r2 = S.tiebreak && inn >= 10;
      location.hash = "#query";
    }));
  }

  // ---------------- Data & method view ----------------
  async function renderData() {
    const main = $("#main");
    let m, q;
    try { [m, q] = await Promise.all([get("/api/meta"), get("/api/quality")]); } catch (e) { main.innerHTML = errorBox(e); return; }
    const maxV = Math.max(...m.funnel.map((f) => Math.abs(f.value)).filter((v) => v > 2000));
    const funnel = m.funnel.map((f, i) => {
      const minus = f.value < 0;
      const w = minus ? Math.max(0.6, (Math.abs(f.value) / maxV) * 100 * 20) : (f.value / maxV) * 100;
      const cls = minus ? "minus" : i === m.funnel.length - 1 ? "total" : "";
      return `<div class="fstep ${cls}"><span>${esc(f.label)}</span><div class="bar" style="width:${Math.min(100, w)}%"></div><span class="v">${minus ? "−" : ""}${int(Math.abs(f.value))} <span class="small muted" style="font-family:var(--text);font-weight:400">${f.unit}</span></span></div>`;
    }).join("");
    const sc = q.source_comparison;
    const W = 760, H = 120, x0 = 0.78, x1 = 1.0, X = (r) => 20 + ((r - x0) / (x1 - x0)) * (W - 40);
    let svg = `<svg class="tactic-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="本專案 RE 與來源 RE 的比值">
      <rect x="${X(0.85)}" y="14" width="${X(0.95) - X(0.85)}" height="64" fill="var(--bin-1)"/>
      <text x="${X(0.9)}" y="12" text-anchor="middle">0.85–0.95</text>`;
    [0.8, 0.85, 0.9, 0.95, 1.0].forEach((t) => (svg += `<line x1="${X(t)}" x2="${X(t)}" y1="80" y2="86" stroke="var(--muted)"/><text x="${X(t)}" y="102" text-anchor="middle">${t.toFixed(2)}</text>`));
    sc.cells.forEach((c, i) => {
      const y = 26 + (i % 6) * 9;
      svg += `<circle cx="${X(c.ratio)}" cy="${y}" r="5.5" fill="var(--navy)" stroke="#fff" stroke-width="2" data-tip="${stateLabel(c.outs, c.bases)}<br>本專案 ${f3(c.RE)}｜來源 ${f3(c.src_RE)}<br>比值 <b>${c.ratio.toFixed(3)}</b>"/>`;
    });
    svg += `<line x1="${X(sc.weighted_ratio)}" x2="${X(sc.weighted_ratio)}" y1="14" y2="80" stroke="var(--orange)" stroke-width="2.5"/>
      <text x="${X(sc.weighted_ratio) + 6}" y="76" style="fill:var(--orange);font-weight:700">加權 ${sc.weighted_ratio.toFixed(3)}</text></svg>`;
    const statusTag = { "已驗證": "good", "已建立": "good", "觀察": "navy", "未驗證": "", "尚未建立": "warn" };
    const rt = q.record_type_counts;
    const rtName = { plate_appearance: "一般打席", baserunning_inning_end: "跑壘出局結束半局", tiebreak_runner_placeholder: "突破僵局占位", substitution_only: "純換人", game_ended_mid_pa: "比賽在打席中結束" };
    main.innerHTML = `
      <h1>資料從哪裡來、怎麼算</h1>
      <section class="block" style="margin-top:8px"><h2>名詞小抄</h2>
        <dl class="glossary">
          <dt>得分期望值（RE）</dt><dd>從某個出局數、壘況到這半局結束，歷史上平均還能得幾分。例如 0.80 分，不是 80% 會得分。</dd>
          <dt>勝率（贏球機會）</dt><dd>從現在的局數、上下半局、比分、出局和壘況打下去，贏球的機會。假設兩隊都是聯盟平均水準。中職有和局，網站上的贏球機會都把和局算半場勝（也叫勝率當量），所以各處的數字可以直接加減比較。</dd>
          <dt>損益兩平（門檻）</dt><dd>盜壘這類有成功有失敗的選擇，成功率至少要多少，嘗試才不會比不做還差。</dd>
          <dt>犧牲觸擊／短打動作</dt><dd>犧牲觸擊是打者出局、換跑者前進。「有短打動作」是投球紀錄裡出現觸擊，包含失敗或改打的情況。</dd>
          <dt>突破僵局</dt><dd>2024 年起，延長賽每個半局從無人出局、二壘有人開始。</dd>
          <dt>樣本、標準誤、95% 區間</dt><dd>樣本是歷史上發生幾次；標準誤和 95% 區間表示數字大概會差多少，次數越多越可靠。</dd>
          <dt>選擇偏誤</dt><dd>教練會挑情況下戰術，所以「有短打的打席得分比較少」不一定是短打造成的。</dd>
        </dl></section>
      <p class="lede">${esc(m.source)}，${esc(m.scope)}：${Object.entries(m.games_by_season).map(([y, n]) => `${y} 年 ${n} 場`).join("、")}，共 ${int(m.n_games)} 場（主隊勝 ${m.game_outcomes.home_win}、客隊勝 ${m.game_outcomes.away_win}、和局 ${m.game_outcomes.tie}）。</p>
      <section class="block"><h2>從 ${int(m.n_games)} 場比賽，逐步對帳到 ${int(m.n_valid_observations)} 筆有效觀察</h2>
        <div class="panel funnel">${funnel}</div>
        <p class="small muted">虛線框為排除量（按比例放大顯示）。只計入打滿三出局的半局；延長賽保留。</p></section>

      <section class="block"><h2>資料流程</h2>
        <div class="pipe">
          <div><b>A. 匯入與品質檢查</b>逐場讀檔、建立 game_id、展開主客隊打席、標記特殊紀錄<br><code>data_processor.py</code></div>
          <div><b>B. RE 引擎</b>重建半局、計算剩餘得分與 24 格 RE、各季表<br><code>re_engine.py</code></div>
          <div><b>C. 情境與戰術</b>結果分布、狀態轉移、觸擊比較、盜壘重建、戰術比較<br><code>scenario.py・steals.py・tactics.py</code></div>
          <div><b>D. 勝率模型</b>半局得分分布、逐半局推算、以比賽為單位交叉驗證<br><code>win_prob.py・wp_eval.py・wp_tactics.py</code></div>
          <div><b>E. API 與網站</b>FastAPI 端點與本網站<br><code>main.py・frontend/</code></div>
        </div></section>

      <section class="block"><h2>公式</h2>
        <p>剩餘得分</p><div class="formula">Rᵢ = 半局最終得分 − 打席前已得分</div>
        <p>得分期望值與標準誤</p><div class="formula">RE(o, b) = 平均 Rᵢ　　SE = s ÷ √n</div>
        <p>壘況編碼</p><div class="formula">b = 1·一壘 + 2·二壘 + 4·三壘</div>
        <p>損益兩平成功率（V 可以是 RE，也可以是勝率）</p><div class="formula">p* = (V原狀態 − V失敗) ÷ (V成功 − V失敗)</div>
        <p>勝率（逐半局推算）</p><div class="formula">W(局, 上下, 出局, 壘, 分差) = Σᵣ q(r ∣ 出局, 壘) · W(半局結束, 分差 ± r)</div>
        <p class="small muted">半局最終得分優先取下一個半局第一個打席的打席前比分；全場最後半局才用最後一筆結束比分。標準誤假設觀察互相獨立，同半局打席彼此相關，實際不確定性可能更大。</p></section>

      <section class="block"><h2>和來源 RE 欄位比對：24 格全部偏低，但幅度均勻</h2>
        <p class="lede">本專案 ÷ 來源 RE（資料最後 90 天、樣本 ≥ 20）。${sc.cells_ratio_085_095} 格落在 0.85–0.95；各季比值 ${Object.entries(sc.by_season_ratio).map(([y, r]) => `${y}：${r.toFixed(3)}`).join("、")}，越晚的賽季差距越大。較像整體得分環境不同，而不像算法錯誤（推測，待驗證）。</p>
        <div class="panel">${svg}</div></section>

      <section class="block"><h2>假說登記表</h2>
        <p class="lede">已驗證、觀察中、尚未建立，分開標示，不把推測寫成結論。</p>
        <div class="panel">${q.hypotheses.map((h) => `<div class="hyp"><span class="id">${h.id}</span><div><h3>${esc(h.title)} <span class="tag ${statusTag[h.status] || ""}">${h.status}</span></h3>
          <p>${esc(h.evidence)}</p><p class="small muted">下一步：${esc(h.next)}</p></div></div>`).join("")}</div></section>

      <section class="block"><h2>紀錄型態</h2>
        <div class="panel table-wrap"><table><thead><tr><th>型態</th><th>說明</th><th class="r">筆數</th></tr></thead><tbody>
        ${Object.entries(rt).map(([k, n]) => `<tr><td>${rtName[k] || k}</td><td class="muted small">${k}</td><td class="n">${int(n)}</td></tr>`).join("")}</tbody></table>
        <p class="small muted">讀檔錯誤 ${q.errors.length} 個、重複 game_id ${q.duplicates.length} 個；任一不為 0 時會阻止正式匯出。</p></div></section>

      <section class="block"><h2>授權與引用</h2>
        <p>資料來自 <a href="${m.source_url}" target="_blank" rel="noopener">Rebas 野球革命 Open Data</a>，授權為 ODC-By。對外展示衍生數據時請標示來源。部分資料為人工記錄，非球場儀器量測。</p></section>
      ${footer()}`;
  }

  // ---------------- Shell ----------------
  function footer() {
    return `<footer class="foot">資料：Rebas 野球革命 Open Data（ODC-By）｜中華職棒 2023–2026 例行賽 1,380 場。本站呈現歷史統計與簡化模型，供教練與球迷參考，不替教練做決定。</footer>`;
  }
  function errorBox(e) {
    return `<div class="error"><b>讀不到分析資料。</b><br>${esc(e.message)}<br><span class="small">請在專案資料夾執行 <code>python -m uvicorn main:app --app-dir src</code> 後，用 http://127.0.0.1:8000 開啟本頁。</span></div>`;
  }
  const route = () => (location.hash.replace(/^#\/?/, "") || "query").split("?")[0];
  const VIEWS = { query: renderQuery, wp: renderWP, re: renderRE, steal: renderSteal, bunt: renderBunt, data: renderData };
  function navigate() {
    const r = VIEWS[route()] ? route() : "query";
    document.querySelectorAll(".tabs a").forEach((a) => a.setAttribute("aria-current", a.getAttribute("href") === `#${r}` ? "page" : "false"));
    const full = r !== "query";
    $("#shell").classList.toggle("full", full);
    $("#board").hidden = full;
    if (!full) renderBoard();
    $("#main").innerHTML = `<p class="loading">載入資料中…</p>`;
    VIEWS[r]();
    window.scrollTo(0, 0);
  }
  if (STATIC) { const pill = $("#mode-pill"); pill.hidden = false; pill.textContent = "離線版"; }
  // 手機：輸入面板在上方，提供「看建議」按鈕直接捲到結果
  const jump = $("#jump");
  function updateJump() {
    const small = window.innerWidth <= 960;
    const top = $("#main").getBoundingClientRect().top;
    jump.hidden = !(small && route() === "query" && top > window.innerHeight - 40);
  }
  jump.addEventListener("click", () => { $("#main").scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); });
  window.addEventListener("scroll", updateJump, { passive: true });
  window.addEventListener("resize", updateJump);
  window.addEventListener("hashchange", () => setTimeout(updateJump, 50));
  setTimeout(updateJump, 50);
  window.addEventListener("hashchange", navigate);
  navigate();
})();
