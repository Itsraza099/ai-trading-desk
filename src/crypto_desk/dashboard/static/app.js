/* crypto-desk dashboard. Plain JS, no framework. Polls the local read-only API every 30s. */
(() => {
  "use strict";
  const LW = window.LightweightCharts;
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const C = { pos: css("--pos"), neg: css("--neg"), accent: css("--accent"), text: css("--text"), t2: css("--text-2"),
              muted: css("--muted"), line: css("--line"), line2: css("--line-2"), surface: css("--surface") };
  const TZ = "Europe/London";
  const POLL_MS = 30000;
  const state = { page: "overview", ov: null, coin: "BTC", tf: "15m", acct: "all", ghosts: true, decFilter: "all",
                  prev: {}, hidden: new Set(), charts: {} };

  // ---------------------------------------------------------------- formatting
  const nf = (d) => new Intl.NumberFormat("en-GB", { minimumFractionDigits: d, maximumFractionDigits: d });
  const n2 = nf(2), n1 = nf(1), n0 = nf(0);
  const money = (x) => x == null ? "—" : n2.format(x);
  const signed = (x, f = n2) => x == null ? "—" : (x > 0 ? "+" : x < 0 ? "−" : "±") + f.format(Math.abs(x));
  const pct = (x) => x == null ? "—" : signed(x, n2) + "%";
  const cls = (x) => x > 0 ? "pos" : x < 0 ? "neg" : "mut";
  const px = (x) => x == null ? "—" : (x >= 1000 ? n1.format(x) : x >= 10 ? n2.format(x) : nf(4).format(x));
  const tLondon = (ms, opts = { hour: "2-digit", minute: "2-digit" }) =>
    ms ? new Intl.DateTimeFormat("en-GB", { timeZone: TZ, ...opts }).format(new Date(ms)) : "—";
  const dLondon = (ms) => tLondon(ms, { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
  const ago = (ms) => {
    if (!ms) return "never";
    const s = Math.max(0, (Date.now() - ms) / 1000);
    if (s < 90) return `${Math.round(s)}s ago`;
    if (s < 5400) return `${Math.round(s / 60)}m ago`;
    if (s < 172800) return `${Math.round(s / 3600)}h ago`;
    return `${Math.round(s / 86400)}d ago`;
  };
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const SETUP = { id_flush: "Liquidation flush", id_failed_break: "Failed breakout", id_pullback: "Trend pullback",
                  id_asia_break: "Asia-range breakout" };

  async function api(path) {
    const r = await fetch(path, { cache: "no-store" });
    if (!r.ok) throw new Error(`${path}: ${r.status}`);
    return r.json();
  }

  // ---------------------------------------------------------------- shell
  function clock() { $("#clock").textContent = tLondon(Date.now(), { hour: "2-digit", minute: "2-digit", second: "2-digit" }); }
  setInterval(clock, 1000); clock();

  const TITLES = { overview: "Control room", chart: "Live chart", decisions: "Decisions", ai: "AI scorecard" };
  function route() {
    const page = (location.hash || "#overview").slice(1);
    state.page = TITLES[page] ? page : "overview";
    $$(".page").forEach((p) => (p.hidden = p.id !== `page-${state.page}`));
    $$(".nav-link[data-page]").forEach((a) => a.classList.toggle("active", a.dataset.page === state.page));
    $("#page-title").textContent = TITLES[state.page];
    refresh();
  }
  window.addEventListener("hashchange", route);

  function tickIfChanged(el, key, value) {
    if (state.prev[key] !== undefined && state.prev[key] !== value) {
      el.classList.remove("tick"); void el.offsetWidth; el.classList.add("tick");
    }
    state.prev[key] = value;
  }

  function topbar(ov) {
    $("#demo-badge").hidden = !ov.demo;
    const hb = ov.heartbeat;
    const worst = hb.some((j) => j.status === "late") ? "late" : hb.every((j) => j.status === "idle") ? "down" : "ok";
    const st = $("#status");
    st.className = `status ${worst}`;
    const intr = hb.find((j) => j.job === "intraday");
    $("#status-text").textContent = worst === "ok" ? `Live · last run ${tLondon(intr && intr.last)}`
      : worst === "late" ? "A job is late" : "Not running";
    const a = ov.ai;
    $("#ai-pill").textContent = a.mode === "live" ? `AI $${n2.format(a.spent)} / $${n0.format(a.cap)}` : "AI stub";
  }

  // ---------------------------------------------------------------- control room
  function sparkSVG(values, color) {
    if (!values || values.length < 2) return `<svg class="spark" viewBox="0 0 120 40"><line x1="0" y1="20" x2="120" y2="20" stroke="${C.line2}" stroke-dasharray="2 3"/></svg>`;
    const lo = Math.min(...values), hi = Math.max(...values), span = hi - lo || 1;
    const pts = values.map((v, i) => `${(i / (values.length - 1)) * 118 + 1},${38 - ((v - lo) / span) * 34}`).join(" ");
    return `<svg class="spark" viewBox="0 0 120 40" preserveAspectRatio="none"><polyline points="${pts}" fill="none" stroke="${color}" stroke-width="1.5" vector-effect="non-scaling-stroke" stroke-linejoin="round"/></svg>`;
  }

  const nextLabel = (ms) => !ms ? "not scheduled yet" : ms < Date.now() ? "next check due now" : `next check ${tLondon(ms)}`;

  function cardHTML(a, nextRun) {
    const big = a.group === "intraday";
    const pos = a.positions.length;
    let meta;
    if (a.halted) meta = `<span class="halt">Halted · ${esc(a.halt_reason)}</span>`;
    else if (pos || a.orders) meta = `<span>${pos} open</span><span>${a.orders} resting order${a.orders === 1 ? "" : "s"}</span><span>${a.trades} closed</span>`;
    else meta = `<span>Flat</span><span class="mut">${a.trades ? `${a.trades} closed trades` : "no trades yet"}</span><span class="mut">${nextLabel(nextRun)}</span>`;
    return `<div class="card ${big ? "big" : ""}" data-acct="${a.id}">
      <div class="who"><span class="swatch" style="background:${a.color}"></span>${esc(a.label)}<span class="group">${a.group}</span></div>
      <div class="eq num" data-k="eq">${money(a.equity)}</div>
      ${sparkSVG(a.spark, a.color)}
      <div class="chg"><span class="${cls(a.pnl)}">${signed(a.pnl)} · ${pct(a.pnl_pct)}</span><span class="mut">today <span class="${cls(a.today)}">${signed(a.today)}</span></span></div>
      <div class="meta">${meta}</div>
    </div>`;
  }

  function renderCards(ov) {
    const hb = Object.fromEntries(ov.heartbeat.map((j) => [j.job, j]));
    const el = $("#cards");
    el.innerHTML = ov.accounts.map((a) => cardHTML(a, (hb[a.group] || {}).next)).join("");
    ov.accounts.forEach((a) => tickIfChanged($(`.card[data-acct="${a.id}"] .eq`, el), `eq:${a.id}`, a.equity));
  }

  function equityChart(ov) {
    const el = $("#eq-chart");
    if (!state.charts.eq) {
      const ch = LW.createChart(el, baseChartOpts({ rightPriceScale: { borderColor: C.line } }));
      state.charts.eq = { ch, series: {} };
      new ResizeObserver(() => ch.applyOptions({ width: el.clientWidth, height: el.clientHeight })).observe(el);
    }
    const { ch, series } = state.charts.eq;
    const entries = ov.accounts.map((a) => ({ id: a.id, label: a.label, color: a.color }))
      .concat([{ id: "hold_btc", label: "Hold BTC", color: C.muted, dashed: true }]);
    entries.forEach((e) => {
      const pts = (ov.equity[e.id] || []).map(([t, v]) => ({ time: Math.floor(t / 1000), value: v }));
      if (!series[e.id]) {
        series[e.id] = ch.addLineSeries({ color: e.color, lineWidth: e.dashed ? 1 : 2, lineStyle: e.dashed ? LW.LineStyle.Dashed : LW.LineStyle.Solid,
                                         priceLineVisible: false, lastValueVisible: !e.dashed, crosshairMarkerRadius: 3, title: "" });
      }
      series[e.id].setData(dedupe(pts));
      series[e.id].applyOptions({ visible: !state.hidden.has(e.id) });
    });
    ch.timeScale().fitContent();
    $("#eq-legend").innerHTML = entries.map((e) => `<button class="chip ${state.hidden.has(e.id) ? "off" : ""}" data-s="${e.id}">
      ${e.dashed ? '<span class="dash"></span>' : `<span class="swatch" style="background:${e.color}"></span>`}${esc(e.label)}</button>`).join("");
    $$("#eq-legend .chip").forEach((b) => b.onclick = () => {
      const s = b.dataset.s; state.hidden.has(s) ? state.hidden.delete(s) : state.hidden.add(s); equityChart(state.ov);
    });
  }

  function dedupe(pts) {
    const out = []; let last = -1;
    for (const p of pts) { if (p.time > last) { out.push(p); last = p.time; } }
    return out;
  }

  function renderHeartbeat(ov) {
    $("#heartbeat").innerHTML = ov.heartbeat.map((j) => {
      const color = j.status === "ok" ? C.pos : j.status === "late" ? C.accent : C.muted;
      return `<div class="row"><span class="stat-dot" style="background:${color}"></span>
        <div class="grow"><div>${j.job === "intraday" ? "Intraday · every 15 min" : "Daily · hourly"}</div>
        <div class="sub">last ${j.last ? tLondon(j.last) + " · " + ago(j.last) : "never"}${j.next ? " · " + (j.next < Date.now() ? "next due now" : "next " + tLondon(j.next)) : ""}</div></div>
        <div class="v ${j.errors_24h ? "neg" : "mut"}">${j.errors_24h ? j.errors_24h + " err" : "no errors"}</div></div>`;
    }).join("");
  }

  function renderAI(ov) {
    const a = ov.ai;
    $("#ai-mode").textContent = a.mode === "live" ? "live · hard cap" : "stub · no spend";
    const share = a.cap ? Math.min(1, a.spent / a.cap) : 0;
    const agents = Object.entries(a.by_agent).sort((x, y) => y[1].usd - x[1].usd)
      .map(([k, v]) => `<div class="row"><span class="k grow">${esc(k)}</span><span class="v mut">${v.calls} call${v.calls === 1 ? "" : "s"}</span><span class="v">$${nf(3).format(v.usd)}</span></div>`).join("");
    $("#ai-spend").innerHTML = `<div style="display:flex;align-items:baseline;gap:8px"><span class="big-num">$${n2.format(a.spent)}</span>
      <span class="sub num">of $${n2.format(a.cap)} this month</span></div>
      <div class="bar" style="height:6px;margin:10px 0 12px"><i style="width:${share * 100}%;background:${share >= .8 ? C.accent : C.t2}"></i><b style="left:80%"></b></div>
      ${agents || '<div class="sub">No live calls yet this month.</div>'}`;
  }

  function renderRisk(ov) {
    if (!ov.risk.length) { $("#risk").innerHTML = `<div class="sub">Intraday accounts not started yet.</div>`; return; }
    const acct = Object.fromEntries(ov.accounts.map((a) => [a.id, a]));
    $("#risk").innerHTML = ov.risk.map((r) => {
      const a = acct[r.account] || {};
      const exp = Math.min(1, r.exposure_x / r.max_lev);
      const day = Math.min(1, Math.abs(Math.min(0, r.day_pct)) / Math.abs(r.day_limit_pct));
      return `<div class="row" style="display:block">
        <div style="display:flex;align-items:center;gap:8px"><span class="swatch" style="background:${a.color}"></span>${esc(a.label || r.account)}
          <span class="mut num" style="margin-left:auto;font-size:12px">kill switch at $${money(r.kill_at)}</span></div>
        <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px;margin-top:8px">
          <div><div class="sub">Exposure</div><div class="num">${n2.format(r.exposure_x)}× <span class="mut">/ ${r.max_lev}×</span></div><div class="bar"><i style="width:${exp * 100}%"></i></div></div>
          <div><div class="sub">Today</div><div class="num ${cls(r.day_pct)}">${pct(r.day_pct)}</div><div class="bar"><i style="width:${day * 100}%;background:${C.neg}"></i></div></div>
          <div><div class="sub">From peak</div><div class="num ${cls(r.from_peak_pct)}">${pct(r.from_peak_pct)}</div></div>
        </div></div>`;
    }).join("");
  }

  function renderPositions(ov) {
    const rows = [];
    ov.accounts.forEach((a) => a.positions.forEach((p) => rows.push({ a, p })));
    if (!rows.length) {
      const intr = ov.heartbeat.find((j) => j.job === "intraday") || {};
      $("#positions").innerHTML = `<div class="empty"><div class="t">No open positions</div>
        <div class="num">last check ${tLondon(intr.last)} · ${nextLabel(intr.next)} · the scanner waits for a flush or failed breakout</div></div>`;
      return;
    }
    $("#positions").innerHTML = `<table><thead><tr><th>Account</th><th>Coin</th><th>Side</th><th class="r">Size</th><th class="r">Entry</th>
      <th class="r">Stop</th><th class="r">First target</th><th class="r">Opened</th></tr></thead><tbody>
      ${rows.map(({ a, p }) => `<tr><td><span class="swatch" style="display:inline-block;background:${a.color};margin-right:8px"></span>${esc(a.label)}</td>
        <td class="mono">${p.coin}</td><td><span class="side ${p.side}">${p.side.toUpperCase()}</span></td>
        <td class="r">${p.qty}</td><td class="r">${px(p.entry)}</td><td class="r neg">${px(p.stop)}</td><td class="r pos">${p.tp1 ? px(p.tp1) : '<span class="mut">trailing</span>'}</td>
        <td class="r mut">${dLondon(p.opened)}</td></tr>`).join("")}</tbody></table>`;
  }

  async function loadOverview() {
    const ov = await api("/api/overview");
    state.ov = ov;
    topbar(ov);
    if (state.page !== "overview") return ov;
    renderCards(ov); equityChart(ov); renderHeartbeat(ov); renderAI(ov); renderRisk(ov); renderPositions(ov);
    return ov;
  }

  // ---------------------------------------------------------------- live chart
  function baseChartOpts(extra = {}) {
    return {
      layout: { background: { type: "solid", color: "transparent" }, textColor: C.muted, fontFamily: "Geist Mono, monospace", fontSize: 11 },
      grid: { vertLines: { color: "rgba(255,255,255,0.025)" }, horzLines: { color: "rgba(255,255,255,0.035)" } },
      crosshair: { mode: LW.CrosshairMode.Normal, vertLine: { color: C.line2, labelBackgroundColor: "#1c1f24" },
                   horzLine: { color: C.line2, labelBackgroundColor: "#1c1f24" } },
      timeScale: { borderColor: C.line, timeVisible: true, secondsVisible: false,
                   tickMarkFormatter: (t) => tLondon(t * 1000, t % 86400 === 0 ? { day: "2-digit", month: "short" } : undefined) },
      localization: { timeFormatter: (t) => dLondon(t * 1000), priceFormatter: (p) => px(p) },
      rightPriceScale: { borderColor: C.line }, handleScroll: true, handleScale: true, ...extra,
    };
  }

  function ensurePxChart() {
    if (state.charts.px) return state.charts.px;
    const el = $("#px-chart");
    const ch = LW.createChart(el, baseChartOpts());
    const candles = ch.addCandlestickSeries({ upColor: C.pos, downColor: C.neg, borderVisible: false,
                                              wickUpColor: C.pos, wickDownColor: C.neg, priceLineColor: C.t2 });
    const vol = ch.addHistogramSeries({ priceScaleId: "vol", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false });
    ch.priceScale("vol").applyOptions({ scaleMargins: { top: 0.86, bottom: 0 } });
    new ResizeObserver(() => ch.applyOptions({ width: el.clientWidth, height: el.clientHeight })).observe(el);
    state.charts.px = { ch, candles, vol, lines: [], key: null };
    return state.charts.px;
  }

  const TF_S = { "15m": 900, "1h": 3600, "4h": 14400 };
  async function loadChart() {
    const coins = (state.ov && state.ov.coins) || ["BTC", "ETH"];
    $("#coin-seg").innerHTML = coins.map((c) => `<button data-coin="${c}" class="${c === state.coin ? "on" : ""}">${c}</button>`).join("");
    $$("#coin-seg button").forEach((b) => b.onclick = () => { state.coin = b.dataset.coin; loadChart(); });
    const P = ensurePxChart();
    const msg = $("#px-msg");
    const key0 = `${state.coin}:${state.tf}`;
    if (P.key !== key0) { msg.hidden = false; msg.innerHTML = `<span class="mono mut">Loading ${state.coin} ${state.tf} candles…</span>`; }
    const d = await api(`/api/chart?coin=${state.coin}&tf=${state.tf}`);
    if (!d.candles.length) { msg.hidden = false; msg.textContent = d.error ? `Couldn't load candles (${d.error}). Retrying in 30s.` : "No candles."; return; }
    msg.hidden = true;
    const step = TF_S[state.tf];
    P.candles.setData(d.candles.map((c) => ({ time: c[0] / 1000, open: c[1], high: c[2], low: c[3], close: c[4] })));
    P.vol.setData(d.candles.map((c) => ({ time: c[0] / 1000, value: c[5], color: c[4] >= c[1] ? "rgba(63,179,127,.25)" : "rgba(229,83,75,.25)" })));
    const first = d.candles[0][0] / 1000, last = d.candles[d.candles.length - 1][0] / 1000;
    const snap = (ms) => Math.floor(ms / 1000 / step) * step;
    const inRange = (t) => t >= first && t <= last + step;
    const keep = (acc) => state.acct === "all" || acc === state.acct;
    const markers = [];
    d.markers.filter((m) => keep(m.account) && m.ts && inRange(snap(m.ts))).forEach((m) => {
      const t = snap(m.ts), long = m.side === "long", tag = m.account === "id_ai" ? "AI" : "R";
      if (m.kind === "entry") markers.push({ time: t, position: long ? "belowBar" : "aboveBar", color: long ? C.pos : C.neg,
                                              shape: long ? "arrowUp" : "arrowDown", text: tag });
      else markers.push({ time: t, position: long ? "aboveBar" : "belowBar", color: m.pnl >= 0 ? C.pos : C.neg, shape: "circle",
                          text: `${tag} ${signed(m.pnl)}` });
    });
    if (state.ghosts) d.ghosts.filter((g) => inRange(snap(g.ts))).forEach((g) => {
      const res = g.plain_pnl == null ? "open" : `rules ${signed(g.plain_pnl)}`;
      markers.push({ time: snap(g.ts), position: g.direction === "long" ? "belowBar" : "aboveBar", color: C.accent,
                     shape: "circle", text: `veto · ${res}` });
    });
    markers.sort((a, b) => a.time - b.time);
    P.candles.setMarkers(markers);
    P.lines.forEach((l) => P.candles.removePriceLine(l)); P.lines = [];
    const LS = LW.LineStyle;
    d.lines.filter((l) => keep(l.account)).forEach((l) => {
      const spec = { stop: [C.neg, LS.Dashed, "stop"], target: [C.pos, LS.Dashed, "target"], entry: [C.t2, LS.Solid, "entry"],
                     order: [C.accent, LS.Dotted, "limit"] }[l.kind];
      P.lines.push(P.candles.createPriceLine({ price: l.price, color: spec[0], lineWidth: 1, lineStyle: spec[1], axisLabelVisible: true,
                                                title: `${l.account === "id_ai" ? "AI" : "R"} ${spec[2]}` }));
    });
    const key = `${state.coin}:${state.tf}`;
    if (P.key !== key) { P.ch.timeScale().fitContent(); P.key = key; }
    renderChartList(d);
  }

  function renderChartList(d) {
    const keep = (acc) => state.acct === "all" || acc === state.acct;
    const exits = d.markers.filter((m) => m.kind === "exit" && keep(m.account)).slice(-8).reverse();
    const ghosts = state.ghosts ? d.ghosts.slice(0, 6) : [];
    const open = d.lines.filter((l) => l.kind === "entry" && keep(l.account));
    let html = "";
    open.forEach((l) => html += `<div class="list-item"><div class="top"><span class="verdict">OPEN</span>${l.account === "id_ai" ? "AI" : "Rules"}<span class="when">${px(l.price)}</span></div></div>`);
    exits.forEach((m) => html += `<div class="list-item"><div class="top"><span class="side ${m.side}">${m.side.toUpperCase()}</span>
      ${m.account === "id_ai" ? "AI" : "Rules"} · <span class="mut">${esc(m.reason)}</span><span class="when">${dLondon(m.ts)}</span></div>
      <div class="num ${cls(m.pnl)}">${signed(m.pnl)} USD</div></div>`);
    ghosts.forEach((g) => html += `<div class="list-item"><div class="top"><span class="verdict veto">VETO</span>${esc(SETUP[g.setup] || g.setup)}<span class="when">${dLondon(g.ts)}</span></div>
      <div class="t2">${g.plain_pnl == null ? "Rules account still open / not filled" : `Rules account made <span class="num ${cls(g.plain_pnl)}">${signed(g.plain_pnl)}</span> on it`}</div></div>`);
    $("#chart-list").innerHTML = html || `<div class="empty"><div class="t">Nothing on ${state.coin} yet</div><div class="num">Trades, open stops and AI vetoes appear here.</div></div>`;
  }

  $$("#tf-seg button").forEach((b) => b.onclick = () => { $$("#tf-seg button").forEach((x) => x.classList.toggle("on", x === b)); state.tf = b.dataset.tf; loadChart(); });
  $$("#acct-seg button").forEach((b) => b.onclick = () => { $$("#acct-seg button").forEach((x) => x.classList.toggle("on", x === b)); state.acct = b.dataset.acct; loadChart(); });
  $("#ghost-toggle").onchange = (e) => { state.ghosts = e.target.checked; loadChart(); };

  // ---------------------------------------------------------------- decisions
  function chartRead(cr) {
    if (!cr) return "";
    const keys = [["trend", "Trend"], ["support_resistance", "Levels"], ["momentum", "Momentum"], ["volume", "Volume"], ["divergence", "Divergence"]];
    const items = keys.filter(([k]) => cr[k]).map(([k, l]) => `<dt>${l}</dt><dd>${esc(cr[k])}</dd>`).join("");
    return items ? `<details><summary>Full chart reading</summary><dl>${items}</dl></details>` : "";
  }

  function tradeLine(t) {
    if (!t) return "";
    if (t.status !== "closed") return `<div class="sub">Position open</div>`;
    return `<div class="big-num ${cls(t.pnl)}">${signed(t.pnl)}</div><div class="sub num">${t.r != null ? signed(t.r) + "R · " : ""}${esc(t.reason)}</div>`;
  }

  function decisionCard(c) {
    const ai = c.ai;
    const plain = c.plain;
    const dir = c.direction ? `<span class="side ${c.direction}">${c.direction.toUpperCase()}</span>` : "";
    const rules = c.kind === "daily_ai" ? `<p class="mut">Daily benchmark account</p>` :
      plain ? `<dl class="kv"><dt>Action</dt><dd>${plain.outcome === "ordered" ? "limit order" : esc(plain.outcome.replace("_", " "))}</dd>
        <dt>Entry</dt><dd>${px(plain.limit)}</dd><dt>Stop</dt><dd class="neg">${px(plain.stop)}</dd><dt>Target</dt><dd class="pos">${px(plain.tp1)}</dd>
        ${plain.lev ? `<dt>Risk</dt><dd>$${money(plain.risk_usd)} · ${plain.lev}×</dd>` : ""}</dl>` : `<p class="mut">—</p>`;
    let aiHTML = `<p class="mut">No AI review recorded.</p>`;
    if (ai) {
      const v = ai.verdict === "veto" ? "veto" : "approve";
      aiHTML = `<p class="why">${esc(ai.reasons || "")}</p>${chartRead(ai.chart_read)}
        ${ai.chart ? `<img class="thumb" src="/charts/${encodeURIComponent(ai.chart)}" alt="Chart the AI saw" loading="lazy">` : ""}`;
      aiHTML = `<h4>AI analyst <span class="verdict ${v}">${v === "veto" ? "VETOED" : (ai.decision === "tighten_stop" ? "APPROVED · TIGHTER STOP" : "APPROVED")}</span></h4>` + aiHTML;
    } else aiHTML = `<h4>AI analyst</h4>` + aiHTML;
    const plainT = plain && plain.trade, aiT = c.ai_trade && c.ai_trade.trade;
    let outcome = "";
    if (ai && ai.scored) outcome += `<div class="sub">24h later, in the trade's direction</div><div class="num ${cls(ai.move_pct)}">${pct(ai.move_pct)}</div>
      <div class="sub">${ai.correct == null ? "no claim to score" : ai.correct ? "AI call was right" : "AI call was wrong"}</div>`;
    else if (ai) outcome += `<div class="sub">AI call scored 24h after ${tLondon(c.ts)}</div>`;
    if (plainT) outcome += `<div style="margin-top:10px" class="sub">Rules trade</div>${tradeLine(plainT)}`;
    if (aiT && c.ai_trade.outcome === "ordered") outcome += `<div style="margin-top:10px" class="sub">AI-account trade</div>${tradeLine(aiT)}`;
    return `<article class="dcard">
      <div><div class="when">${dLondon(c.ts)}</div><div class="coin">${esc(c.coin)}</div>
        <div class="setup">${esc(SETUP[c.setup] || c.setup)}</div><div style="margin-top:8px">${dir}</div>
        ${c.price ? `<div class="sub num" style="margin-top:8px">@ ${px(c.price)}</div>` : ""}</div>
      <div><h4>Rules</h4>${(c.reasons || []).map((r) => `<p>${esc(r)}</p>`).join("")}${rules}</div>
      <div>${aiHTML}</div>
      <div class="outcome"><h4>Outcome</h4>${outcome || '<div class="sub">Pending</div>'}</div>
    </article>`;
  }

  async function loadDecisions() {
    const list = await api("/api/decisions?limit=80");
    const f = state.decFilter;
    const shown = list.filter((c) => f === "all" || (f === "daily" ? c.kind === "daily_ai" :
      c.kind === "intraday" && c.ai && (f === "veto" ? c.ai.verdict === "veto" : c.ai.verdict !== "veto")));
    $("#dec-count").textContent = `${shown.length} of ${list.length}`;
    const hb = state.ov ? state.ov.heartbeat.find((j) => j.job === "intraday") : null;
    $("#feed").innerHTML = shown.length ? shown.map(decisionCard).join("") :
      `<div class="empty"><div class="t">No decisions yet</div><div class="num">The scanner checks every 15 minutes · last ${tLondon(hb && hb.last)} · next ${tLondon(hb && hb.next)}</div></div>`;
    $$("#feed .thumb").forEach((img) => img.onclick = () => { const lb = $("#lightbox"); $("img", lb).src = img.src; lb.hidden = false; });
  }
  $$("#dec-filter button").forEach((b) => b.onclick = () => { $$("#dec-filter button").forEach((x) => x.classList.toggle("on", x === b)); state.decFilter = b.dataset.f; loadDecisions(); });
  $("#lightbox").onclick = () => ($("#lightbox").hidden = true);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") $("#lightbox").hidden = true; });

  // ---------------------------------------------------------------- AI scorecard
  async function loadAI() {
    const s = await api("/api/scorecard");
    const p = s.accounts.id_plain || {}, a = s.accounts.id_ai || {};
    const colors = Object.fromEntries(((state.ov && state.ov.accounts) || []).map((x) => [x.id, x.color]));
    const rows = [["Trades", "trades", (x) => x ?? 0, null], ["Win rate", "win_rate", (x) => x == null ? "—" : n1.format(x) + "%", 1],
                  ["Avg result per trade", "avg_r", (x) => x == null ? "—" : signed(x, nf(2)) + "R", 1],
                  ["Profit factor", "profit_factor", (x) => x == null ? "—" : n2.format(x), 1],
                  ["Fees paid", "fees", (x) => "$" + money(x), -1], ["Net P/L", "net", (x) => signed(x) , 1]];
    $("#h2h").innerHTML = `<table class="h2h"><thead><tr><th></th>
      <th class="r"><span class="swatch" style="display:inline-block;background:${colors.id_plain};margin-right:6px"></span>Rules only</th>
      <th class="r"><span class="swatch" style="display:inline-block;background:${colors.id_ai};margin-right:6px"></span>With AI</th></tr></thead><tbody>
      ${rows.map(([l, k, f, better]) => {
        const d = (a[k] != null && p[k] != null && better) ? (a[k] - p[k]) * better : null;
        return `<tr><td>${l}</td><td class="r">${f(p[k])}</td><td class="r">${f(a[k])}${d ? `<span class="delta ${cls(d)}">${d > 0 ? "▲" : "▼"}</span>` : ""}</td></tr>`;
      }).join("")}</tbody></table>
      ${!p.trades && !a.trades ? `<div class="sub" style="margin-top:12px">No closed intraday trades yet. Give it 3–4 weeks (~20 trades) before reading anything into this.</div>` : ""}`;

    const max = Math.max(s.losses_avoided, s.winners_blocked, s.ai_cost, 0.01);
    const bar = (v, c) => `<div class="track"><i style="left:0;width:${(v / max) * 100}%;background:${c}"></i></div>`;
    $("#value").innerHTML = `<div style="display:flex;align-items:baseline;gap:8px"><span class="big-num ${cls(s.net_value)}">${signed(s.net_value)}</span>
      <span class="sub">USD net value of the AI so far</span></div>
      <div class="wf">
        <div class="line"><span class="t2">Losses avoided</span>${bar(s.losses_avoided, C.pos)}<span class="num r pos">+${money(s.losses_avoided)}</span></div>
        <div class="line"><span class="t2">Winners blocked</span>${bar(s.winners_blocked, C.neg)}<span class="num r neg">−${money(s.winners_blocked)}</span></div>
        <div class="line"><span class="t2">AI bill (all time)</span>${bar(s.ai_cost, C.muted)}<span class="num r mut">−${money(s.ai_cost)}</span></div>
      </div>
      <div class="sub" style="margin-top:12px">${s.vetoes} vetoes, ${s.vetoes_resolved} resolved · based on what the rules-only account made on the exact setups the AI blocked.</div>`;

    const acc = s.accuracy;
    const accRow = (label, k, help) => {
      const x = acc[k]; const share = x ? x.right / x.scored : 0;
      return `<div class="row" style="display:block"><div style="display:flex;justify-content:space-between"><span>${label}</span>
        <span class="num">${x ? `${x.right}/${x.scored} · ${n0.format(share * 100)}%` : "—"}</span></div>
        <div class="bar"><i style="width:${share * 100}%;background:${C.accent}"></i><b style="left:50%"></b></div><div class="sub" style="margin-top:6px">${help}</div></div>`;
    };
    $("#accuracy").innerHTML = accRow("Approvals", "approve", "Right if price moved the trade's way over the next 24h.") +
      accRow("Vetoes", "veto", "Right if price did not move more than 2% the trade's way. The 50% line is a coin flip.");

    $("#lessons").innerHTML = s.lessons.length ? s.lessons.map((l) => `<div class="lesson"><span class="status-chip ${l.status}">${l.status}</span>
      <div><div>${esc(l.text)}</div><div class="sub">#${l.id} · ${l.scope} · ${esc(l.source || "")}${l.rule_change ? ` · suggests: ${esc(l.rule_change)}` : ""}</div></div>
      <span class="sub num">${dLondon(l.ts)}</span></div>`).join("") :
      `<div class="empty"><div class="t">No lessons yet</div><div class="num">The reviewer proposes one after each instructive closed trade.</div></div>`;

    $("#news").innerHTML = s.news.length ? `<table><thead><tr><th>Impact</th><th>Headline</th><th>Source</th><th>Coins</th><th class="r">Seen</th></tr></thead><tbody>
      ${s.news.map((n) => `<tr><td><span class="sev ${n.direction === "positive" ? "pos" : ""}">${[1, 2, 3].map((i) => `<i class="${i <= n.severity ? "on" : ""}"></i>`).join("")}</span></td>
        <td>${esc(n.title)}</td><td class="mut">${esc(n.source)}</td><td class="mono mut">${(n.coins || []).join(" ")}</td><td class="r mut">${dLondon(n.scored_ts)}</td></tr>`).join("")}</tbody></table>` :
      `<div class="empty"><div class="t">No significant headlines in the last 48h</div><div class="num">Only severity 2+ (major) news is kept here.</div></div>`;
  }

  // ---------------------------------------------------------------- loop
  function skeleton() {
    $("#cards").innerHTML = Array.from({ length: 5 }, (_, i) => `<div class="card ${i < 2 ? "big" : ""}"><div class="sk" style="height:12px;width:40%"></div>
      <div class="sk" style="height:30px;width:55%;margin-top:14px"></div><div class="sk" style="height:12px;width:70%;margin-top:10px"></div></div>`).join("");
  }

  let busy = false;
  async function refresh() {
    if (busy) return; busy = true;
    try {
      await loadOverview();
      if (state.page === "chart") await loadChart();
      if (state.page === "decisions") await loadDecisions();
      if (state.page === "ai") await loadAI();
    } catch (e) {
      $("#status").className = "status down"; $("#status-text").textContent = "Dashboard server not reachable";
      console.error(e);
    } finally { busy = false; }
  }
  skeleton();
  route();
  setInterval(refresh, POLL_MS);
})();
