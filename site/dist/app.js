/* Pharma Event Radar front-end. Reads data/*.json (see docs/data_contract.md).
   No dependencies. All data-derived strings pass through esc() before entering HTML. */
"use strict";
const D = {};
const $ = (s, el = document) => el.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const safeUrl = (u) => (/^https?:\/\//i.test(u || "") ? esc(u) : "#");
const lab = (t) => String(t || "").replace(/_/g, " ");
const fmt = (x, d = 2) => (x === null || x === undefined || Number.isNaN(x) ? "–" : Number(x).toFixed(d));
const pct = (x, d = 1) => (x === null || x === undefined ? "–" : (100 * x).toFixed(d) + "%");
const POL = { "1": "positive", "0": "neutral", "-1": "negative" };
const state = { type: "", polarity: "", entity: "", from: "", to: "", q: "", canonical: true, limit: 100 };

async function load() {
  const names = ["meta", "events", "clusters", "signals", "eventstudy", "sources", "quality", "brief"];
  const res = await Promise.all(names.map((n) => fetch(`data/${n}.json`).then((r) => r.json())));
  names.forEach((n, i) => (D[n] = res[i]));
  D.entityName = Object.fromEntries(D.meta.entities.map((e) => [e.id, e.name]));
  D.byId = Object.fromEntries(D.events.events.map((e) => [e.id, e]));
  $("#market-name").textContent = "· " + D.meta.market.name;
  $("#disclaimer").textContent = D.meta.disclaimer;
  $("#generated").textContent = "generated " + String(D.meta.generated_at).slice(0, 16).replace("T", " ") + " UTC";
  const b = $("#banner");
  const msgs = [];
  if (D.meta.demo) msgs.push("DEMO BUILD from saved fixtures - not a live view of the market.");
  if ((D.meta.synthetic_components || []).length) msgs.push("Contains SYNTHETIC data in: " + D.meta.synthetic_components.join(", ") + " (clearly not real observations).");
  if (msgs.length) { b.hidden = false; b.textContent = msgs.join(" "); }
  window.addEventListener("hashchange", route);
  route();
}

function route() {
  const page = (location.hash || "#events").slice(1).split("/")[0];
  document.querySelectorAll("#tabs a").forEach((a) => a.classList.toggle("active", a.getAttribute("href") === "#" + page));
  ({ events: pageEvents, stories: pageStories, signals: pageSignals, eventstudy: pageEventStudy, brief: pageBrief, sources: pageSources, quality: pageQuality }[page] || pageEvents)();
}

/* ------------------------------------------------------------------ events */
function polHtml(e) {
  return (e.polarity || []).map((p) => `<span class="chip pol p${p.polarity}" title="${esc(p.role + ": " + p.basis)}">${esc(D.entityName[p.entity_id] || p.entity_id)}</span>`).join(" ");
}
function eventCard(e) {
  const comps = Object.entries(e.importance_components || {}).map(([k, v]) => `<tr><td>${esc(lab(k))}</td><td class="num">${fmt(v)}</td><td class="num">${fmt((e.importance_weights || {})[k])}</td><td><span class="bar" style="width:${Math.round(80 * v)}px"></span></td></tr>`).join("");
  const votes = Object.entries(e.rule_votes || {}).map(([k, v]) => `${esc(k)} → ${esc(lab(v))}`).join("; ") || "none";
  const probs = Object.entries(e.model_probs || {}).map(([k, v]) => `${esc(lab(k))} ${fmt(v)}`).join(", ") || "n/a";
  const members = e.cluster_size > 1 ? (D.clusters.clusters.find((c) => c.cluster_id === e.cluster_id) || { members: [] }).members : [];
  const car = e.car ? Object.entries(e.car).map(([sym, w]) => `${esc(sym)}: ` + Object.entries(w).map(([k, v]) => `CAR${esc(k)} ${pct(v)}`).join(", ")).join(" · ") : "";
  return `<article class="card"><h3><a href="${safeUrl(e.url)}" rel="noopener" target="_blank">${esc(e.title)}</a></h3>
  <div class="meta"><span>${esc(e.date)}</span><span class="chip">${esc(lab(e.type))}</span><span>${esc(e.publisher || e.source_id)} · ${esc(lab(e.tier_label))}</span>
  <span>importance ${e.importance === null ? "–" : fmt(e.importance, 0)}</span>${e.cluster_size > 1 ? `<span>${e.cluster_size} sources</span>` : ""}${e.synthetic ? '<span class="chip">SYNTHETIC</span>' : ""}</div>
  <p>${esc(e.summary)}</p><div>${polHtml(e)}</div>
  <details><summary>Detail: sources, classification, importance</summary>
  <p><strong>All source links.</strong> ${(members.length ? members : [{ url: e.url, publisher: e.publisher || e.source_id, tier_label: e.tier_label }]).map((m) => `<a href="${safeUrl(m.url)}" rel="noopener" target="_blank">${esc(m.publisher)}</a> <span class="muted">(${esc(lab(m.tier_label))})</span>`).join(" · ")}</p>
  <p><strong>Type.</strong> ${esc(lab(e.type))} by <em>${esc(e.type_method)}</em>, confidence ${fmt(e.type_confidence)}. Rule votes: ${votes}. Model: ${probs}.</p>
  <p><strong>Polarity basis.</strong> ${(e.polarity || []).map((p) => `${esc(D.entityName[p.entity_id] || p.entity_id)}: ${POL[p.polarity]} (${esc(p.role)}; ${esc(p.basis)})`).join("; ") || "no linked entity"}</p>
  ${car ? `<p><strong>Market reaction.</strong> ${car}</p>` : ""}
  <table><thead><tr><th>Importance component</th><th class="num">value</th><th class="num">weight</th><th></th></tr></thead><tbody>${comps}</tbody></table>
  </details></article>`;
}
function filtered() {
  const q = state.q.toLowerCase();
  return D.events.events.filter((e) =>
    (!state.canonical || e.is_canonical) && (!state.type || e.type === state.type) &&
    (!state.entity || (e.entities || []).some((x) => x.id === state.entity)) &&
    (!state.polarity || (e.polarity || []).some((p) => String(p.polarity) === state.polarity && (!state.entity || p.entity_id === state.entity))) &&
    (!state.from || e.date >= state.from) && (!state.to || e.date <= state.to) &&
    (!q || (e.title + " " + e.summary).toLowerCase().includes(q)));
}
function pageEvents() {
  const types = D.meta.taxonomy.event_types;
  const ents = D.meta.entities.slice().sort((a, b) => a.name.localeCompare(b.name));
  $("#app").innerHTML = `<h1>Event stream</h1><p class="muted">${D.meta.counts.events} items in ${D.meta.counts.stories} stories${D.meta.date_range ? `, ${esc(D.meta.date_range[0])} to ${esc(D.meta.date_range[1])}` : ""}. One card per story unless “all items” is ticked.</p>
  <div class="filters">
   <label>Type<select id="f-type"><option value="">all</option>${types.map((t) => `<option value="${esc(t)}">${esc(lab(t))}</option>`).join("")}</select></label>
   <label>Entity<select id="f-entity"><option value="">all</option>${ents.map((x) => `<option value="${esc(x.id)}">${esc(x.name)} (${esc(x.type)})</option>`).join("")}</select></label>
   <label>Polarity<select id="f-pol"><option value="">any</option><option value="1">positive</option><option value="-1">negative</option><option value="0">neutral</option></select></label>
   <label>From<input type="date" id="f-from"></label><label>To<input type="date" id="f-to"></label>
   <label>Search<input type="search" id="f-q" placeholder="title or summary"></label>
   <label>Sort<select id="f-sort"><option value="date">newest</option><option value="importance">importance</option></select></label>
   <label><span>&nbsp;</span><span><input type="checkbox" id="f-all"> all items (incl. duplicates)</span></label>
  </div><p id="count" class="muted"></p><div id="list"></div>`;
  const bind = (id, key, ev = "change", f = (el) => el.value) => { const el = $(id); if (key in state && typeof state[key] === "string") el.value = state[key]; el.addEventListener(ev, () => { state[key] = f(el); state.limit = 100; draw(); }); };
  bind("#f-type", "type"); bind("#f-entity", "entity"); bind("#f-pol", "polarity"); bind("#f-from", "from"); bind("#f-to", "to"); bind("#f-q", "q", "input");
  $("#f-all").checked = !state.canonical; $("#f-all").addEventListener("change", (e) => { state.canonical = !e.target.checked; draw(); });
  $("#f-sort").addEventListener("change", draw);
  function draw() {
    const rows = filtered();
    const byImp = $("#f-sort").value === "importance";
    rows.sort((a, b) => (byImp ? (b.importance || 0) - (a.importance || 0) : b.date.localeCompare(a.date) || (b.importance || 0) - (a.importance || 0)));
    $("#count").textContent = `${rows.length} matching`;
    $("#list").innerHTML = rows.slice(0, state.limit).map(eventCard).join("") + (rows.length > state.limit ? `<p><button id="more">Show more</button></p>` : "");
    const m = $("#more"); if (m) m.addEventListener("click", () => { state.limit += 100; draw(); });
  }
  draw();
}

/* ------------------------------------------------------------------ stories */
function pageStories() {
  const cs = D.clusters.clusters;
  $("#app").innerHTML = `<h1>Story clusters</h1><p class="muted">${cs.length} stories reported by more than one source. The first row of each is the canonical item (most authoritative source, then earliest).</p>` +
    (cs.length ? cs.slice(0, 200).map((c) => `<div class="card"><h3>${esc(c.title)}</h3><div class="meta"><span>${esc(c.date)}</span><span class="chip">${esc(lab(c.type))}</span><span>${c.size} items</span></div>
    <table><tbody>${c.members.map((m) => `<tr><td>${m.is_canonical ? "★" : ""}</td><td>${esc(m.date)}</td><td>${esc(m.publisher)} <span class="muted">(${esc(lab(m.tier_label))})</span></td><td><a href="${safeUrl(m.url)}" rel="noopener" target="_blank">${esc(m.title)}</a></td></tr>`).join("")}</tbody></table></div>`).join("") : `<p class="note">No multi-source stories in this build.</p>`);
}

/* ------------------------------------------------------------------ charts */
function tipOn(el, htmlFn) {
  const tip = $("#tip");
  el.addEventListener("mousemove", (ev) => { tip.hidden = false; tip.innerHTML = htmlFn(ev); tip.style.left = Math.min(ev.clientX + 14, innerWidth - 300) + "px"; tip.style.top = ev.clientY + 14 + "px"; });
  el.addEventListener("mouseleave", () => (tip.hidden = true));
}
function axis(W, H, m, xs, ys, xl, yl, xt, yt) {
  let g = "";
  yt.forEach((v) => { const y = ys(v); g += `<line x1="${m.l}" x2="${W - m.r}" y1="${y}" y2="${y}" stroke="var(--line)"/><text x="${m.l - 6}" y="${y + 4}" text-anchor="end">${v}</text>`; });
  xt.forEach((v) => { const x = xs(v); g += `<text x="${x}" y="${H - m.b + 16}" text-anchor="middle">${v}</text>`; });
  g += `<text x="${(W + m.l - m.r) / 2}" y="${H - 4}" text-anchor="middle">${esc(xl)}</text><text transform="translate(12,${(H - m.b + m.t) / 2}) rotate(-90)" text-anchor="middle">${esc(yl)}</text>`;
  return g;
}
const ticks = (lo, hi, n = 5) => { const step = Math.pow(10, Math.floor(Math.log10((hi - lo) / n || 1))); const s = [1, 2, 5, 10].map((k) => k * step).find((k) => (hi - lo) / k <= n) || step * 10; const out = []; for (let v = Math.ceil(lo / s) * s; v <= hi + 1e-9; v += s) out.push(Number(v.toFixed(6))); return out; };

function volcano(pairs) {
  const W = 760, H = 380, m = { l: 64, r: 16, t: 14, b: 40 };
  const pts = pairs.filter((p) => p.ic !== null && p.neg_log10_p !== null).map((p) => ({ ...p, y: Math.sqrt(Math.max(0, p.neg_log10_p)) }));
  if (!pts.length) return "<p class='note'>No pairs to plot.</p>";
  const xlo = Math.min(-1, ...pts.map((p) => p.ic)), xhi = Math.max(1, ...pts.map((p) => p.ic)) + 0.2, yhi = Math.max(2, ...pts.map((p) => p.y)) * 1.04;
  const xs = (v) => m.l + ((v - xlo) / (xhi - xlo)) * (W - m.l - m.r), ys = (v) => H - m.b - (v / yhi) * (H - m.t - m.b);
  const yt = [0, 2, 10, 50, 200, 1000, 5000, 20000].filter((v) => Math.sqrt(v) <= yhi);
  let g = ""; yt.forEach((v) => { const y = ys(Math.sqrt(v)); g += `<line x1="${m.l}" x2="${W - m.r}" y1="${y}" y2="${y}" stroke="var(--line)"/><text x="${m.l - 6}" y="${y + 4}" text-anchor="end">${v}</text>`; });
  ticks(xlo, xhi).forEach((v) => { g += `<text x="${xs(v)}" y="${H - m.b + 16}" text-anchor="middle">${v}</text>`; });
  g += `<text x="${(W + m.l - m.r) / 2}" y="${H - 4}" text-anchor="middle">Information Component (log2 observed / expected, shrunk)</text><text transform="translate(12,${(H - m.b + m.t) / 2}) rotate(-90)" text-anchor="middle">−log10 p (χ², square-root scale)</text>`;
  const dots = pts.map((p, i) => `<circle data-i="${i}" cx="${xs(p.ic).toFixed(1)}" cy="${ys(p.y).toFixed(1)}" r="${p.on_watchlist ? 6 : 4.5}" fill="${p.signal ? "var(--series-1)" : "var(--neutral)"}" fill-opacity="${p.signal ? 0.85 : 0.45}" stroke="${p.on_watchlist ? "var(--text-primary)" : "var(--surface-1)"}" stroke-width="${p.on_watchlist ? 1.5 : 1}"/>`).join("");
  const top = pts.filter((p) => p.signal).sort((a, b) => b.y - a.y).slice(0, 3).map((p, k) => { const right = xs(p.ic) > W * 0.6; return `<text class="lbl" x="${xs(p.ic) + (right ? -9 : 9)}" y="${Math.max(m.t + 10, ys(p.y) + 4) + k * 13}" text-anchor="${right ? "end" : "start"}">${esc(p.drug_name)} · ${esc(String(p.reaction).toLowerCase())}</text>`; }).join("");
  const svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Volcano plot of drug-reaction pairs">${g}
  <line x1="${xs(0)}" x2="${xs(0)}" y1="${m.t}" y2="${H - m.b}" stroke="var(--text-secondary)" stroke-dasharray="3 3"/>${dots}${top}</svg>
  <div class="legend"><span><i style="background:var(--series-1)"></i>meets screening rule</span><span><i style="background:var(--neutral)"></i>does not</span><span><i style="background:transparent;border:1.5px solid var(--text-primary)"></i>on the market watch-list</span></div>`;
  setTimeout(() => document.querySelectorAll("#volcano circle").forEach((c) => tipOn(c, () => { const p = pts[+c.dataset.i]; return `<strong>${esc(p.drug_name)} · ${esc(p.reaction)}</strong><br>reports ${p.a} (expected ${fmt(p.expected, 1)})<br>IC ${fmt(p.ic)} [IC025 ${fmt(p.ic025)}]<br>ROR ${fmt(p.ror)} (${fmt(p.ror_lo)}–${fmt(p.ror_hi)})<br>PRR ${fmt(p.prr)} · EB05 ${fmt(p.eb05)}<br>−log10 p ${fmt(p.neg_log10_p, 1)} · q ${p.q_value < 1e-4 ? p.q_value.toExponential(1) : fmt(p.q_value, 4)}`; })), 0);
  return svg;
}
function lineChart(id, xsLabels, series, band, yl, zero = true, vline = null) {
  const W = 760, H = 300, m = { l: 52, r: 16, t: 12, b: 40 };
  const all = series.flatMap((s) => s.values).concat(band ? band.lo.concat(band.hi) : []).filter((v) => v !== null && Number.isFinite(v));
  if (!all.length) return "<p class='note'>No data to plot.</p>";
  let lo = Math.min(...all, zero ? 0 : Infinity), hi = Math.max(...all, zero ? 0 : -Infinity); if (hi === lo) hi = lo + 1; const pad = (hi - lo) * 0.08; lo -= pad; hi += pad;
  const n = xsLabels.length, xs = (i) => m.l + (n > 1 ? (i / (n - 1)) * (W - m.l - m.r) : 0), ys = (v) => H - m.b - ((v - lo) / (hi - lo)) * (H - m.t - m.b);
  const path = (vals) => vals.map((v, i) => (v === null ? "" : `${i && vals[i - 1] !== null ? "L" : "M"}${xs(i).toFixed(1)},${ys(v).toFixed(1)}`)).join("");
  const step = Math.max(1, Math.ceil(n / 10));
  let g = ""; ticks(lo, hi).forEach((v) => { g += `<line x1="${m.l}" x2="${W - m.r}" y1="${ys(v)}" y2="${ys(v)}" stroke="var(--line)"/><text x="${m.l - 6}" y="${ys(v) + 4}" text-anchor="end">${v}</text>`; });
  xsLabels.forEach((l, i) => { if (i % step === 0) g += `<text x="${xs(i)}" y="${H - m.b + 16}" text-anchor="middle">${esc(l)}</text>`; });
  g += `<text transform="translate(12,${(H - m.b + m.t) / 2}) rotate(-90)" text-anchor="middle">${esc(yl)}</text>`;
  if (zero) g += `<line x1="${m.l}" x2="${W - m.r}" y1="${ys(0)}" y2="${ys(0)}" stroke="var(--text-secondary)"/>`;
  if (vline !== null && vline >= 0) g += `<line x1="${xs(vline)}" x2="${xs(vline)}" y1="${m.t}" y2="${H - m.b}" stroke="var(--text-secondary)" stroke-dasharray="3 3"/><text x="${xs(vline) + 4}" y="${m.t + 10}">day 0</text>`;
  if (band) { const up = band.hi.map((v, i) => `${i ? "L" : "M"}${xs(i).toFixed(1)},${ys(v).toFixed(1)}`).join(""); const dn = band.lo.map((v, i) => `L${xs(n - 1 - i).toFixed(1)},${ys(band.lo[n - 1 - i]).toFixed(1)}`).join(""); g += `<path d="${up}${dn}Z" fill="var(--band)"/>`; }
  series.forEach((s) => { g += `<path d="${path(s.values)}" fill="none" stroke="${s.color}" stroke-width="2" stroke-linejoin="round"/>`; });
  g += `<line id="${id}-x" y1="${m.t}" y2="${H - m.b}" stroke="var(--text-secondary)" visibility="hidden"/><rect id="${id}-hit" x="${m.l}" y="${m.t}" width="${W - m.l - m.r}" height="${H - m.t - m.b}" fill="transparent"/>`;
  setTimeout(() => { const hit = $(`#${id}-hit`); if (!hit) return; const cross = $(`#${id}-x`);
    tipOn(hit, (ev) => { const r = hit.getBoundingClientRect(); const i = Math.max(0, Math.min(n - 1, Math.round(((ev.clientX - r.left) / r.width) * (n - 1)))); cross.setAttribute("x1", xs(i)); cross.setAttribute("x2", xs(i)); cross.setAttribute("visibility", "visible");
      return `<strong>${esc(xsLabels[i])}</strong><br>` + series.map((s) => `${esc(s.name)}: ${s.fmt(s.values[i])}`).join("<br>") + (band ? `<br>${esc(band.name)}: ${series[0].fmt(band.lo[i])} to ${series[0].fmt(band.hi[i])}` : ""); });
    hit.addEventListener("mouseleave", () => cross.setAttribute("visibility", "hidden")); }, 0);
  return `<svg viewBox="0 0 ${W} ${H}" role="img">${g}</svg>`;
}

/* ------------------------------------------------------------------ signals */
function pageSignals() {
  const s = D.signals, meta = s.meta || {};
  if (!meta.available) { $("#app").innerHTML = `<h1>Safety signals</h1><p class="note">Not available: ${esc(meta.reason || "no data")}.</p>`; return; }
  const pairs = s.pairs.slice().sort((a, b) => (b.signal - a.signal) || (b.ic025 - a.ic025));
  const qkeys = Object.keys(s.quarterly || {});
  $("#app").innerHTML = `<h1>Safety signals (FAERS disproportionality)</h1>
  <p class="muted">FAERS data version ${esc(meta.faers_version)} · reports received since ${esc(meta.window_start)} · ${meta.n_pairs} drug–reaction pairs, ${meta.n_signals} meet the screening rule (${esc(meta.signal_rule)}). Background: ${esc(meta.background)}.</p>
  <div class="note"><strong>Read this first.</strong><ul>${(meta.caveats || []).map((c) => `<li>${esc(c)}</li>`).join("")}</ul></div>
  <h2>Volcano plot</h2><div id="volcano" class="card">${volcano(pairs)}</div>
  ${qkeys.length ? `<h2>Quarterly trend for watch-list pairs</h2><div class="filters"><label>Pair<select id="qsel">${qkeys.map((k) => `<option value="${esc(k)}">${esc((D.entityName[k.split("|")[0]] || k.split("|")[0]) + " · " + k.split("|")[1].toLowerCase())}</option>`).join("")}</select></label></div><div id="qchart" class="card"></div>` : ""}
  <h2>Table</h2><div class="scroll"><table><thead><tr><th>Drug</th><th>Reaction (MedDRA PT)</th><th class="num">Reports</th><th class="num">Expected</th><th class="num">PRR (95% CI)</th><th class="num">ROR (95% CI)</th><th class="num">IC [IC025]</th><th class="num">EBGM [EB05]</th><th class="num">q</th><th>Flags</th><th>Trend</th></tr></thead>
  <tbody>${pairs.map((p) => `<tr><td>${esc(p.drug_name)}</td><td>${esc(String(p.reaction).toLowerCase())}${p.on_watchlist ? " ★" : ""}</td><td class="num">${p.a}</td><td class="num">${fmt(p.expected, 1)}</td><td class="num">${fmt(p.prr)} (${fmt(p.prr_lo)}–${fmt(p.prr_hi)})</td><td class="num">${fmt(p.ror)} (${fmt(p.ror_lo)}–${fmt(p.ror_hi)})</td><td class="num">${fmt(p.ic)} [${fmt(p.ic025)}]</td><td class="num">${fmt(p.ebgm)} [${fmt(p.eb05)}]</td><td class="num">${p.q_value === null ? "–" : p.q_value < 1e-4 ? p.q_value.toExponential(1) : fmt(p.q_value, 4)}</td><td>${p.signal ? "screen+ " : ""}${p.n_flags}/4</td><td>${esc(lab(p.trend || ""))}${p.cp_quarter && p.cp_p_value < 0.05 ? ` (shift ${esc(p.cp_direction)} at ${esc(p.cp_quarter)})` : ""}</td></tr>`).join("")}</tbody></table></div>
  <p class="muted">★ on the market watch-list. Flags: Evans (PRR≥2, χ²≥4, n≥3), ROR lower bound &gt; 1, IC025 &gt; 0, EB05 ≥ 2.</p>`;
  const sel = $("#qsel");
  const drawQ = () => { const rows = s.quarterly[sel.value] || []; $("#qchart").innerHTML = lineChart("q", rows.map((r) => r.quarter), [{ name: "cumulative IC", color: "var(--series-1)", values: rows.map((r) => r.cum_ic), fmt: (v) => fmt(v) }], { name: "95% interval", lo: rows.map((r) => r.cum_ic025), hi: rows.map((r) => r.cum_ic975) }, "cumulative IC") + `<div class="legend"><span><i style="background:var(--series-1)"></i>cumulative IC</span><span><i style="background:var(--band)"></i>95% credibility interval</span></div>`; };
  if (sel) { sel.addEventListener("change", drawQ); drawQ(); }
}

/* ------------------------------------------------------------------ event study */
function pageEventStudy() {
  const es = D.eventstudy, st = es.status || {};
  if (!st.available) { $("#app").innerHTML = `<h1>Event study</h1><p class="note">Not available: ${esc(st.reason || "not run")}.</p><p class="muted">Method: market model on [${(st.config || {}).estimation_window || ""}] trading days, windows ${JSON.stringify((st.config || {}).windows || [])}. See docs/methodology.md.</p>`; return; }
  const w0 = "[-1,+1]";
  const rows = es.events.filter((r) => r.role === "subject" && r.window === w0).sort((a, b) => String(b.event_date).localeCompare(String(a.event_date)));
  const sum = es.summary || [];
  $("#app").innerHTML = `<h1>Event study</h1>
  ${st.synthetic_prices ? `<p class="note"><strong>SYNTHETIC prices.</strong> This build uses generated demo prices, so every number on this page only demonstrates the mechanics.</p>` : ""}
  <p class="muted">Market model (${esc((st.factors || []).join(" + "))}) estimated on trading days [${st.config.estimation_window.join(", ")}]; ${st.n_subject} subject observations (${st.n_subject_unconfounded} unconfounded), ${st.n_rival} rival observations. Prices ${esc(st.price_range.join(" to "))}.</p>
  <h2>Cumulative abnormal return around the selected event</h2><div id="eschart" class="card"><p class="muted">Select an event in the table below.</p></div>
  <h2>Events (subject company, window ${w0})</h2><div class="scroll" style="max-height:26rem;overflow:auto"><table><thead><tr><th>Date</th><th>Ticker</th><th>Type</th><th>Event</th><th class="num">Polarity</th><th class="num">CAR</th><th class="num">t</th><th class="num">p</th><th class="num">placebo p</th><th>Flags</th></tr></thead>
  <tbody>${rows.map((r) => `<tr class="clickable" data-k="${esc(r.event_id + ":" + r.symbol)}"><td>${esc(r.event_date)}</td><td>${esc(r.symbol)}</td><td>${esc(lab(r.event_type))}</td><td>${esc(String(r.title).slice(0, 110))}</td><td class="num">${r.polarity > 0 ? "▲" : r.polarity < 0 ? "▼" : "●"}</td><td class="num">${pct(r.car)}</td><td class="num">${fmt(r.t_stat)}</td><td class="num">${fmt(r.p_value, 3)}</td><td class="num">${fmt(r.placebo_p, 3)}</td><td>${esc(String(r.flags || "").replace(/\|/g, ", "))}</td></tr>`).join("")}</tbody></table></div>
  <h2>Cross-sectional summary</h2><p class="muted">“signed by polarity” multiplies each CAR by the polarity assigned before looking at prices, so a positive mean says the rules predict direction. KP = Kolari–Pynnönen adjustment for cross-correlation.</p>
  <div class="scroll"><table><thead><tr><th>Sample</th><th>Group</th><th>Window</th><th class="num">N</th><th class="num">Mean CAR</th><th class="num">Median</th><th class="num">% &gt; 0</th><th class="num">Patell Z</th><th class="num">BMP t</th><th class="num">KP t</th><th class="num">Sign Z</th><th class="num">Rank Z</th><th class="num">Bootstrap 95% CI</th></tr></thead>
  <tbody>${sum.map((r) => `<tr><td>${esc(lab(r.sample))}</td><td>${esc(lab(r.group))}</td><td>${esc(r.window)}</td><td class="num">${r.n}</td><td class="num">${pct(r.mean_car)}</td><td class="num">${pct(r.median_car)}</td><td class="num">${pct(r.share_positive, 0)}</td><td class="num">${fmt(r.patell_z)}</td><td class="num">${fmt(r.bmp_t)}</td><td class="num">${fmt(r.kp_t)}</td><td class="num">${fmt(r.sign_z)}</td><td class="num">${fmt(r.rank_z)}</td><td class="num">${r.boot_lo === null ? "–" : pct(r.boot_lo) + " to " + pct(r.boot_hi)}</td></tr>`).join("")}</tbody></table></div>`;
  const draw = (k, tr) => { const p = es.paths[k]; if (!p) return; document.querySelectorAll("tr.sel").forEach((x) => x.classList.remove("sel")); if (tr) tr.classList.add("sel");
    const ev = D.byId[p.event_id] || { title: "" }; const band = 1.96 * p.sigma;
    $("#eschart").innerHTML = `<p><strong>${esc(p.symbol)}</strong> · ${esc(ev.title)} <span class="muted">(day 0 = ${esc(p.day0)})</span></p>` + lineChart("es", p.days.map((d) => (d > 0 ? "+" : "") + d), [{ name: "cumulative abnormal return", color: "var(--series-1)", values: p.car, fmt: (v) => pct(v, 2) }], { name: "±1.96σ√t (no-event band)", lo: p.days.map((d, i) => -band * Math.sqrt(i + 1)), hi: p.days.map((d, i) => band * Math.sqrt(i + 1)) }, "CAR (log return)", true, p.days.indexOf(0)) + `<div class="legend"><span><i style="background:var(--series-1)"></i>cumulative abnormal return from day ${p.days[0]}</span><span><i style="background:var(--band)"></i>band expected with no event</span></div>`; };
  document.querySelectorAll("tr.clickable").forEach((tr) => tr.addEventListener("click", () => draw(tr.dataset.k, tr)));
  const first = $("tr.clickable"); if (first) draw(first.dataset.k, first);
}

/* ------------------------------------------------------------------ brief, sources, quality */
function pageBrief() {
  const b = D.brief;
  $("#app").innerHTML = `<div class="brief"><h1>Weekly brief${b.week_end ? ` · ${esc(b.week_start)} to ${esc(b.week_end)}` : ""}</h1><p class="note">${esc(b.disclaimer || "")}</p><p>${esc(b.summary || "")}</p>
  ${(b.items || []).map((it, i) => `<div class="card"><h3>${i + 1}. ${esc(it.title)}</h3><div class="meta"><span>${esc(it.date)}</span><span class="chip">${esc(lab(it.type))}</span><span>importance ${it.importance === null ? "–" : fmt(it.importance, 0)}</span></div>
   <p><strong>What changed.</strong> ${esc(it.what_changed)}</p><p><strong>So what.</strong> ${esc(it.so_what)}</p><p><strong>Confidence.</strong> ${esc(it.confidence)}</p>
   <p><strong>Sources.</strong> ${it.sources.map((s) => `<a href="${safeUrl(s.url)}" rel="noopener" target="_blank">${esc(s.publisher)}</a>`).join(" · ")}</p></div>`).join("") || "<p class='note'>No stories this week.</p>"}
  <h2>Safety signals</h2><p>${esc(b.signals_note || "")}</p><h2>Market reaction</h2><p>${esc(b.eventstudy_note || "")}</p>
  <p class="muted"><a href="brief/latest.md">Markdown</a> · <a href="brief/latest.html">HTML</a></p></div>`;
}
function pageSources() {
  const rows = D.sources.sources;
  const st = (s) => { const h = s.health; if (!s.enabled) return `<span class="skip">disabled</span>`; if (!h) return `<span class="skip">never run</span>`; if (h.ok) return `<span class="ok">ok</span>`; if (h.skipped_reason) return `<span class="skip">skipped</span>`; return `<span class="bad">failed</span>`; };
  $("#app").innerHTML = `<h1>Source health</h1><p class="muted">Last ingest outcome per source. “Adapter status” says how the adapter itself was verified when it was written.</p>
  <div class="scroll"><table><thead><tr><th>Source</th><th>Tier</th><th>Last run</th><th>Last success</th><th>Result</th><th class="num">New</th><th class="num">Events</th><th>Adapter status</th><th>Detail</th></tr></thead><tbody>
  ${rows.map((s) => { const h = s.health || {}; return `<tr><td><a href="${safeUrl(s.docs_url || s.homepage)}" rel="noopener" target="_blank">${esc(s.name)}</a><br><span class="muted">${esc(s.id)}</span></td><td>${esc(lab(s.tier_label))}</td><td>${esc(String(h.run_at || "–").slice(0, 16).replace("T", " "))}</td><td>${esc(String(h.last_success_at || "–").slice(0, 16).replace("T", " "))}</td><td>${st(s)}</td><td class="num">${h.records_new ?? "–"}</td><td class="num">${s.n_events}</td><td>${esc(s.status)}</td><td>${esc(h.error || h.skipped_reason || s.status_note || "")}<br><span class="muted">${esc(s.license_note)}</span></td></tr>`; }).join("")}
  </tbody></table></div>`;
}
function pageQuality() {
  const q = D.quality, c = q.classifier, g = q.gold, d = q.dedup;
  const kv = (o) => Object.entries(o || {}).sort((a, b) => b[1] - a[1]).map(([k, v]) => `<tr><td>${esc(lab(k))}</td><td class="num">${typeof v === "number" && v < 1 && v > 0 ? fmt(v, 3) : esc(v)}</td></tr>`).join("");
  let h = `<h1>Quality & evaluation</h1>`;
  if (c) {
    h += `<div class="grid2"><div><h2>Events by type</h2><table><tbody>${kv(c.by_type)}</tbody></table></div><div><h2>How the type was decided</h2><table><tbody>${kv(c.by_method)}</tbody></table>
    <h2>Text model</h2><p class="muted">${c.model_fitted ? `Trained on ${c.n_train} weakly labeled items; calibrated: ${c.model_calibrated}. Classes too small to learn: ${esc((c.model_skipped_classes || []).map(lab).join(", ") || "none")}.` : "Not enough weakly labeled data to train the text model in this build."}</p>
    ${c.cv ? `<p>Stratified CV on weak labels: macro-F1 ${fmt(c.cv.macro_f1, 3)}, accuracy ${fmt(c.cv.accuracy, 3)}, Brier ${fmt(c.cv.brier, 3)}, ECE ${fmt(c.cv.ece, 3)} (n=${c.cv.n}).</p><p class="note">${esc((c.cv.notes || []).join(" "))}</p>` : ""}</div></div>
    <h2>Labeling functions</h2><div class="scroll"><table><thead><tr><th>Rule</th><th class="num">Coverage</th><th class="num">Estimated accuracy (label model)</th></tr></thead><tbody>${Object.keys(c.lf_coverage || {}).map((k) => `<tr><td>${esc(k)}</td><td class="num">${pct(c.lf_coverage[k])}</td><td class="num">${fmt(c.lf_accuracy_est[k])}</td></tr>`).join("")}</tbody></table></div>`;
    if (c.cv && c.cv.reliability) h += `<h2>Reliability (text model, out-of-fold)</h2><table><thead><tr><th>Confidence bin</th><th class="num">n</th><th class="num">mean confidence</th><th class="num">accuracy</th></tr></thead><tbody>${c.cv.reliability.map((r) => `<tr><td>${fmt(r.bin_lo, 1)}–${fmt(r.bin_hi, 1)}</td><td class="num">${r.n}</td><td class="num">${fmt(r.mean_confidence)}</td><td class="num">${fmt(r.accuracy)}</td></tr>`).join("")}</tbody></table>`;
  }
  if (g) h += `<h2>Agreement with the gold set</h2><p>n=${g.n}: accuracy ${fmt(g.accuracy, 3)}, macro-F1 ${fmt(g.macro_f1, 3)}, Cohen's κ ${fmt(g.kappa, 3)}${g.polarity_agreement && g.polarity_agreement.n ? `; subject polarity agreement ${pct(g.polarity_agreement.accuracy, 0)} (n=${g.polarity_agreement.n})` : ""}.</p><p class="note">${esc((g.notes || []).join(" "))}</p>
   <div class="scroll"><table><thead><tr><th>Gold item</th><th>Gold</th><th>Predicted</th><th>By</th></tr></thead><tbody>${(g.rows || []).map((r) => `<tr><td>${esc(r.title)}</td><td>${esc(lab(r.gold))}</td><td>${r.gold === r.predicted ? "" : "✕ "}${esc(lab(r.predicted))}</td><td>${esc(r.method)}</td></tr>`).join("")}</tbody></table></div>`;
  if (d) h += `<h2>Deduplication</h2><p>${d.n_events} items → ${d.n_clusters} stories (${d.n_multi_member} with more than one source; largest ${d.largest}).${d.gold_pairs ? ` Labeled pairs: precision ${fmt(d.gold_pairs.precision, 3)}, recall ${fmt(d.gold_pairs.recall, 3)}, F1 ${fmt(d.gold_pairs.f1, 3)} (n=${d.gold_pairs.n_pairs}; ${esc(d.gold_pairs.note)}).` : ""}</p>`;
  $("#app").innerHTML = h;
}
load().catch((e) => { $("#app").innerHTML = `<p class="note">Could not load data: ${esc(e.message)}. Serve this folder over HTTP (e.g. <code>python -m http.server -d site/dist</code>).</p>`; });
