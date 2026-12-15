/* Pharma Event Radar front-end. Reads data/*.json (see docs/data_contract.md).
   No dependencies, no network requests beyond this folder. Every data-derived string
   passes through esc() before it enters HTML. Design notes: docs/design/DECISIONS.md. */
"use strict";
const D = {};
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const safeUrl = (u) => (/^https?:\/\//i.test(u || "") ? esc(u) : "#");
const lab = (t) => String(t || "").replace(/_/g, " ");
const TIER = { company_pr: "company PR", company_filing: "company filing", trade_press: "trade press" };
const tier = (t) => TIER[t] || lab(t);
/* keep short hyphenated tokens such as GLP-1 on one line in headlines */
const headline = (t) => esc(t).split(" ").map((w) => (/^[^\s]{2,14}$/.test(w) && /[A-Za-z0-9]-[A-Za-z0-9]/.test(w) ? `<span class="nowrap">${w}</span>` : w)).join(" ");
const emph = (t) => esc(t).replace(/\*([A-Za-z][A-Za-z ]{0,30})\*/g, "<em>$1</em>");
const cap = (s) => { s = String(s || ""); return s.charAt(0).toUpperCase() + s.slice(1); };
const isNum = (x) => x !== null && x !== undefined && !Number.isNaN(Number(x));
const fmt = (x, d = 2) => (isNum(x) ? Number(x).toFixed(d) : "–");
const pct = (x, d = 1) => (isNum(x) ? (100 * x).toFixed(d) + "%" : "–");
const int = (x) => (isNum(x) ? Math.round(Number(x)).toLocaleString("en-US") : "–");
const qfmt = (q) => (!isNum(q) ? "–" : q < 1e-4 ? "<0.0001" : fmt(q, 4));
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const ymd = (s) => { const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(s || "")); return m ? [+m[1], +m[2], +m[3]] : null; };
const fdate = (s, long = false) => { const p = ymd(s); return p ? `${p[2]} ${long ? MONTHS[p[1] - 1] : MONTHS[p[1] - 1].slice(0, 3)} ${p[0]}` : esc(s || "–"); };
const fstamp = (s) => { const p = ymd(s); const t = /T(\d{2}:\d{2})/.exec(String(s || "")); return p ? `${fdate(s)}${t ? ", " + t[1] + " UTC" : ""}` : "–"; };
const span = (a, b) => { const p = ymd(a), q = ymd(b); if (!p || !q) return ""; if (p[0] === q[0] && p[1] === q[1]) return `${p[2]} to ${q[2]} ${MONTHS[q[1] - 1]} ${q[0]}`; if (p[0] === q[0]) return `${p[2]} ${MONTHS[p[1] - 1]} to ${q[2]} ${MONTHS[q[1] - 1]} ${q[0]}`; return `${fdate(a, true)} to ${fdate(b, true)}`; };
const iso = (d) => d.toISOString().slice(0, 10);
const utc = (s) => { const p = ymd(s); return new Date(Date.UTC(p[0], p[1] - 1, p[2])); };
const POL = { "1": "positive", "0": "neutral", "-1": "negative" };
const state = { type: "", polarity: "", entity: "", from: "", to: "", q: "", canonical: true, sort: "date", limit: 60 };
let current = "";

/* ------------------------------------------------------------------ shell */
async function load() {
  const names = ["meta", "events", "clusters", "signals", "eventstudy", "sources", "quality", "brief"];
  const res = await Promise.all(names.map((n) => fetch(`data/${n}.json`).then((r) => { if (!r.ok) throw new Error(`data/${n}.json returned ${r.status}`); return r.json(); })));
  names.forEach((n, i) => (D[n] = res[i]));
  D.entityName = Object.fromEntries(D.meta.entities.map((e) => [e.id, e.name]));
  D.byId = Object.fromEntries(D.events.events.map((e) => [e.id, e]));
  D.cluster = Object.fromEntries(D.clusters.clusters.map((c) => [c.cluster_id, c]));
  $("#market-name").textContent = D.meta.market.name;
  $("#disclaimer").textContent = D.meta.disclaimer;
  $("#generated").textContent = "Built " + fstamp(D.meta.generated_at) + ".";
  const msgs = [];
  if (D.meta.demo) msgs.push("Demo build from saved fixtures. This is not a live view of the market.");
  if ((D.meta.synthetic_components || []).length) msgs.push("Contains SYNTHETIC data in: " + D.meta.synthetic_components.join(", ") + ". Those numbers are not real observations.");
  if (msgs.length) { const b = $("#banner"); b.hidden = false; b.textContent = msgs.join(" "); }
  window.addEventListener("hashchange", () => route(true));
  route(false);
}
const PAGES = { briefing: pageBriefing, stream: pageBriefing, events: pageBriefing, stories: pageStories, signals: pageSignals, eventstudy: pageEventStudy, brief: pageBrief, sources: pageSources, quality: pageQuality };
const TITLES = { briefing: "Briefing", stream: "Stream", stories: "Stories", signals: "Safety signals", eventstudy: "Event study", brief: "Weekly brief", sources: "Sources", quality: "Quality" };
function route(fromNav) {
  let page = (location.hash || "#briefing").slice(1).split("/")[0];
  if (page === "events") page = "stream";
  if (!PAGES[page]) page = "briefing";
  $$("#tabs a").forEach((a) => { if (a.getAttribute("href") === "#" + page) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
  document.title = `${TITLES[page]} · ${D.meta.market.name} · Pharma Event Radar`;
  $("#tip").hidden = true;
  const fn = PAGES[page];
  if (!(fn === pageBriefing && current === "briefing")) { fn(); current = fn === pageBriefing ? "briefing" : page; }
  fitTables();
  if (page === "stream") { const s = $("#stream"); if (s) s.scrollIntoView(); }
  else if (fromNav) window.scrollTo(0, 0);
  if (fromNav) $("#app").focus({ preventScroll: true });
}
(function theme() {
  const root = document.documentElement, btn = $("#theme-toggle"), mq = window.matchMedia("(prefers-color-scheme: dark)");
  const dark = () => (root.dataset.theme ? root.dataset.theme === "dark" : mq.matches);
  const paint = () => { btn.textContent = dark() ? "Light mode" : "Dark mode"; };
  btn.addEventListener("click", () => { const next = dark() ? "light" : "dark"; root.dataset.theme = next; try { localStorage.setItem("radar-theme", next); } catch (e) { /* private mode */ } paint(); });
  mq.addEventListener("change", paint); paint();
})();

/* wide tables scroll inside their frame; narrow ones let the header stick to the window */
function fitTables() { $$(".table-wrap").forEach((w) => { const t = $("table", w); if (!t) return; w.classList.remove("is-scroll"); w.classList.toggle("is-scroll", t.scrollWidth > w.clientWidth + 1); }); }
let rz; window.addEventListener("resize", () => { clearTimeout(rz); rz = setTimeout(() => { fitTables(); if (current === "briefing") drawStrip(); }, 150); });

/* ------------------------------------------------------------------ shared pieces */
const PM = { "1": '<svg class="pm p1" viewBox="0 0 10 10" aria-hidden="true"><path d="M5 .8 9.7 9.2H.3z"/></svg>', "-1": '<svg class="pm p-1" viewBox="0 0 10 10" aria-hidden="true"><path d="M5 9.2.3.8h9.4z"/></svg>', "0": '<svg class="pm p0" viewBox="0 0 10 10" aria-hidden="true"><circle cx="5" cy="5" r="3.6"/></svg>' };
function polHtml(e, max = 6) {
  const ps = e.polarity || [];
  const out = ps.slice(0, max).map((p) => `<span class="pol" title="${esc(`${POL[p.polarity]} for ${D.entityName[p.entity_id] || p.entity_id} (${p.role}): ${p.basis}`)}">${PM[String(p.polarity)] || PM["0"]}<span class="vh">${POL[p.polarity]} for </span>${esc(D.entityName[p.entity_id] || p.entity_id)}</span>`);
  if (ps.length > max) out.push(`<span class="pol muted">and ${ps.length - max} more</span>`);
  return out.join("");
}
const typeChip = (t) => `<span class="chip type">${esc(lab(t))}</span>`;
const chips = (e) => `<div class="chips">${typeChip(e.type)}${e.synthetic ? '<span class="chip syn">SYNTHETIC</span>' : ""}${polHtml(e)}</div>`;
const imp = (v) => (isNum(v) ? `<span class="imp" title="Importance ${fmt(v, 0)} of 100"><span class="vh">Importance </span>${fmt(v, 0)}<i style="--v:${Math.max(0, Math.min(100, v)).toFixed(0)}%"></i></span>` : "");
const POL_KEY = `<span class="pol-key"><span class="pol">${PM["1"]}positive</span><span class="pol">${PM["-1"]}negative</span><span class="pol">${PM["0"]}neutral</span></span>`;
const srcLine = (e) => `${esc(e.publisher || e.source_id)}, ${esc(tier(e.tier_label))}${e.cluster_size > 1 ? `. ${e.cluster_size} sources` : ""}`;

function tipShow(html, x, y) {
  const tip = $("#tip"); tip.innerHTML = html; tip.hidden = false;
  const w = tip.offsetWidth, h = tip.offsetHeight;
  let left = x + 14, top = y + 14;
  if (left + w > innerWidth - 8) left = x - w - 14;
  if (top + h > innerHeight - 8) top = y - h - 14;
  tip.style.left = Math.max(6, left) + "px"; tip.style.top = Math.max(6, top) + "px";
}
const tipHide = () => { $("#tip").hidden = true; };
function tipOn(el, htmlFn, onLeave) {
  el.addEventListener("pointermove", (ev) => { const h = htmlFn(ev); if (h) tipShow(h, ev.clientX, ev.clientY); else tipHide(); });
  el.addEventListener("pointerleave", () => { tipHide(); if (onLeave) onLeave(); });
}

/* a sortable, pageable table built from column definitions; cells return escaped HTML */
function table(host, o) {
  const st = { sort: o.sort || null, dir: o.dir || -1, page: 0, rows: o.rows };
  const size = o.pageSize || 0;
  host.innerHTML = `<div class="table-wrap"><table class="${o.cls || ""}"><thead><tr>${o.cols.map((c, i) => `<th scope="col" class="${c.num ? "num" : ""}" data-i="${i}"${c.w ? ` style="width:${c.w}"` : ""}>${c.val ? `<button type="button">${c.h}</button>` : c.h}</th>`).join("")}</tr></thead><tbody></tbody></table></div>${size ? '<div class="pager"></div>' : ""}`;
  const tbody = $("tbody", host), pager = $(".pager", host);
  function draw() {
    let rows = st.rows.slice();
    if (st.sort !== null) { const v = o.cols[st.sort].val; rows.sort((a, b) => { const x = v(a), y = v(b); if (x === null || x === undefined) return 1; if (y === null || y === undefined) return -1; return (x > y ? 1 : x < y ? -1 : 0) * st.dir; }); }
    const total = rows.length, pages = Math.max(1, Math.ceil(total / (size || total || 1)));
    st.page = Math.min(st.page, pages - 1);
    if (size) rows = rows.slice(st.page * size, (st.page + 1) * size);
    tbody.innerHTML = rows.length ? rows.map((r) => `<tr${o.rowAttr ? " " + o.rowAttr(r) : ""}>${o.cols.map((c) => `<td class="${[c.num ? "num" : "", c.cls || ""].join(" ").trim()}"${c.l === false ? "" : ` data-l="${esc(c.l || c.h.replace(/<[^>]+>/g, " ").trim())}"`}>${c.cell(r)}</td>`).join("")}</tr>`).join("") : `<tr><td colspan="${o.cols.length}" class="muted">${esc(o.empty || "Nothing matches.")}</td></tr>`;
    $$("thead th", host).forEach((th) => { const i = +th.dataset.i; if (st.sort === i) th.setAttribute("aria-sort", st.dir > 0 ? "ascending" : "descending"); else th.removeAttribute("aria-sort"); });
    if (pager) { pager.innerHTML = `<button class="btn" type="button" data-d="-1"${st.page === 0 ? " disabled" : ""}>Previous</button><span>Page ${st.page + 1} of ${pages}, ${int(total)} rows</span><button class="btn" type="button" data-d="1"${st.page >= pages - 1 ? " disabled" : ""}>Next</button>`; }
    if (o.after) o.after(host);
    fitTables();
  }
  $("thead", host).addEventListener("click", (ev) => { const b = ev.target.closest("th button"); if (!b) return; const i = +b.parentElement.dataset.i; st.dir = st.sort === i ? -st.dir : o.cols[i].num ? -1 : 1; st.sort = i; st.page = 0; draw(); });
  if (pager) pager.addEventListener("click", (ev) => { const b = ev.target.closest("button[data-d]"); if (!b || b.disabled) return; st.page += +b.dataset.d; draw(); host.scrollIntoView({ block: "nearest" }); });
  draw();
  return { set(rows) { st.rows = rows; st.page = 0; draw(); } };
}
const bars = (pairs, total) => { const max = Math.max(1, ...pairs.map((p) => p[1])); return `<div class="table-wrap"><table><thead><tr><th scope="col">${esc(total.h)}</th><th scope="col" class="num">Items</th><th scope="col" class="num">Share</th><th scope="col" aria-hidden="true"></th></tr></thead><tbody>${pairs.map(([k, v]) => `<tr><td class="name">${esc(lab(k))}</td><td class="num">${int(v)}</td><td class="num">${pct(v / total.n, 0)}</td><td class="bar-cell" style="width:38%"><i style="width:${((100 * v) / max).toFixed(1)}%"></i></td></tr>`).join("")}</tbody></table></div>`; };

/* ------------------------------------------------------------------ briefing (front page) */
function weekWindow() {
  const b = D.brief || {};
  let end = b.week_end, start = b.week_start;
  if (!ymd(end) || !ymd(start)) { end = (D.meta.date_range || [])[1] || iso(new Date()); const d = utc(end); d.setUTCDate(d.getUTCDate() - 7); start = iso(d); }
  return [start, end];
}
function topStories() {
  const b = D.brief || {};
  let items = (b.items || []).map((it) => ({ it, e: D.byId[it.event_id] })).filter((x) => x.e || x.it.title);
  let fallback = false;
  if (!items.length) {
    fallback = true;
    const last = (D.meta.date_range || [])[1];
    if (last) { const d = utc(last); d.setUTCDate(d.getUTCDate() - 30); const from = iso(d); items = D.events.events.filter((e) => e.is_canonical && e.date >= from).sort((a, c) => (c.importance || 0) - (a.importance || 0)).slice(0, 8).map((e) => ({ e, it: { title: e.title, date: e.date, type: e.type, importance: e.importance, what_changed: e.summary } })); }
  }
  return { items, fallback };
}
function pageBriefing() {
  const [ws, we] = weekWindow();
  const all = D.events.events;
  const inWeek = all.filter((e) => e.date >= ws && e.date <= we);
  const nStories = inWeek.filter((e) => e.is_canonical).length;
  const { items, fallback } = topStories();
  const lead = items[0], rest = items.slice(1);
  const ev = (x) => x.e || { title: x.it.title, url: "", type: x.it.type, polarity: [], publisher: "", tier_label: "", cluster_size: 1, date: x.it.date, importance: x.it.importance };
  const weights = lead && lead.e ? Object.keys(lead.e.importance_weights || {}).map(lab) : [];
  const sig = D.signals.meta || {};
  let h = `<h1 class="vh">Briefing: ${esc(D.meta.market.name)}</h1><section class="lead" aria-label="Lead story">
  <p class="dateline"><strong>Week of ${esc(span(ws, we))}.</strong> ${fallback ? "No stories entered the radar this week; these are the highest-scored stories of the last 30 days." : `${int(inWeek.length)} items in ${int(nStories)} stories entered the radar, ranked here by importance.`}</p><div class="row">`;
  if (lead) {
    const e = ev(lead);
    h += `<article class="lead-story"><h2><a href="${safeUrl(e.url)}" rel="noopener" target="_blank">${headline(e.title)}</a></h2>${chips(e)}
    ${lead.it.what_changed && lead.it.what_changed !== e.title ? `<p class="summary">${esc(lead.it.what_changed)}</p>` : ""}
    <p class="byline"><span><b>${esc(e.publisher || e.source_id || "")}</b>${e.tier_label ? ", " + esc(tier(e.tier_label)) : ""}</span><time datetime="${esc(e.date)}">${fdate(e.date)}</time>${imp(e.importance)}${e.cluster_size > 1 ? `<span>${e.cluster_size} sources</span>` : ""}<a href="#brief">What changed, so what, confidence</a></p></article>`;
  } else h += `<div class="empty lead-story"><h3>No events yet</h3><p>The stream is empty in this build. Check the <a href="#sources">source health</a> page.</p></div>`;
  h += `<aside class="note" aria-label="How to read this page"><ul>
    <li><strong>${esc(D.meta.disclaimer.split(". ")[0])}.</strong> ${esc(D.meta.disclaimer.split(". ").slice(1).join(". "))}</li>
    <li>Type, polarity and importance are assigned by rules and a text model, not by a person. Polarity is the rule's prior reading for each company or drug, not a measure of surprise. ${POL_KEY}</li>
    <li>Built ${fstamp(D.meta.generated_at)} from ${int(D.meta.counts.events)} items in ${int(D.meta.counts.stories)} stories${D.meta.date_range ? `, ${fdate(D.meta.date_range[0])} to ${fdate(D.meta.date_range[1])}` : ""}.</li>
  </ul></aside></div></section>`;

  if (rest.length) {
    h += `<section class="band" aria-labelledby="h-week"><div class="row"><h2 class="label" id="h-week">${fallback ? "Recent top stories" : "Also this week"}<small>ranked by importance</small></h2>
    <ol class="ranked" start="2">${rest.map((x, i) => { const e = ev(x); return `<li><span class="rank" aria-hidden="true">${i + 2}</span><h3><a href="${safeUrl(e.url)}" rel="noopener" target="_blank">${headline(e.title)}</a></h3>${chips(e)}<div class="side">${imp(e.importance)}<span>${esc(e.publisher || e.source_id || "")}, <time datetime="${esc(e.date)}">${fdate(e.date).slice(0, -5)}</time></span></div></li>`; }).join("")}</ol>
    <aside class="note"><ul><li><strong>Importance runs from 0 to 100.</strong> It is a weighted sum${weights.length ? " of " + esc(weights.join(", ")) : ""}. The weights are judgments recorded in the methodology, not estimates. Open any item in the stream to see its components.</li><li>The <a href="#brief">weekly brief</a> gives each story's rule-based reading, its confidence and every source link.</li></ul></aside></div></section>`;
  }

  h += `<section class="band" aria-labelledby="h-strip"><div class="row"><h2 class="label" id="h-strip">Timeline<small id="strip-sub">stories per week</small></h2>
  <figure class="fig strip"><div id="strip"></div><div class="legend"><span><i></i>stories per week</span><span><i style="background:var(--accent-fill)"></i>this week</span><span><i class="dot" style="background:var(--accent-fill)"></i>week with a story scored 75 or higher</span><button class="btn link" type="button" id="strip-toggle" aria-expanded="false">View as table</button></div><div id="strip-table" hidden></div></figure>
  <aside class="note"><ul><li><strong>Select a week to filter the stream.</strong> Counts follow what the sources expose: registries, filings and literature are backfilled, but news feeds only exist from the day ingestion began, so older weeks undercount news.</li></ul></aside></div></section>`;

  h += `<section class="band" aria-labelledby="h-sig"><div class="row"><h2 class="label" id="h-sig">Safety signals to watch<small>FAERS reporting, watch-list pairs</small></h2>${watchHtml()}
  <aside class="note"><ul><li><strong>Reports are not risk.</strong> ${esc((sig.caveats || ["Disproportionality on spontaneous reports is a screen, not an estimate of incidence or relative risk."])[0])}</li><li>IC is the Information Component: log2 of observed over expected reports, shrunk towards 0 when counts are small. The dashed line at 0 means reported as often as expected.</li>${sig.available ? `<li>${int(sig.n_signals)} of ${int(sig.n_pairs)} drug and reaction pairs meet the screening rule (${esc(sig.signal_rule)}). FAERS data version ${esc(sig.faers_version)}. <a href="#signals">All ${(sig.caveats || []).length} caveats and the full table</a>.</li>` : ""}</ul></aside></div></section>`;

  h += `<section class="band" aria-labelledby="h-src"><div class="row"><h2 class="label" id="h-src">Source health<small>last ingest</small></h2>${healthHtml()}
  <aside class="note"><ul><li><strong>A failed or blocked source is a coverage gap,</strong> not an absence of news. The client honours robots.txt and has no bypass, so a blocked host is reported as blocked. <a href="#sources">Every source, its licence and how its adapter was verified</a>.</li></ul></aside></div></section>`;

  const types = D.meta.taxonomy.event_types, ents = D.meta.entities.slice().sort((a, b) => a.name.localeCompare(b.name));
  h += `<section class="band" id="stream" aria-labelledby="h-stream"><div class="row"><h2 class="label" id="h-stream">Full stream<small>${int(D.meta.counts.events)} items in ${int(D.meta.counts.stories)} stories</small></h2>
  <div class="wide"><form class="filters" id="filters" role="search" aria-label="Filter the stream" onsubmit="return false">
   <label class="grow">Search<input type="search" id="f-q" placeholder="Title or summary" autocomplete="off"></label>
   <label>Type<select id="f-type"><option value="">All types</option>${types.map((t) => `<option value="${esc(t)}">${esc(cap(lab(t)))}</option>`).join("")}</select></label>
   <label>Company or drug<select id="f-entity"><option value="">All</option>${ents.map((x) => `<option value="${esc(x.id)}">${esc(x.name)} (${esc(x.type)})</option>`).join("")}</select></label>
   <label>Polarity<select id="f-pol"><option value="">Any</option><option value="1">Positive</option><option value="-1">Negative</option><option value="0">Neutral</option></select></label>
   <label>From<input type="date" id="f-from"></label><label>To<input type="date" id="f-to"></label>
   <label>Sort<select id="f-sort"><option value="date">Newest first</option><option value="importance">Most important first</option></select></label>
   <label class="check"><input type="checkbox" id="f-all"> Show duplicates within a story</label>
  </form><p class="count" id="count" aria-live="polite"></p><div class="stream" id="list"></div><div class="more" id="more"></div></div></div></section>`;
  $("#app").innerHTML = h;

  const bind = (id, key, evn = "change") => { const el = $(id); el.value = state[key]; el.addEventListener(evn, () => { state[key] = el.value; state.limit = 60; drawStream(); }); };
  bind("#f-type", "type"); bind("#f-entity", "entity"); bind("#f-pol", "polarity"); bind("#f-from", "from"); bind("#f-to", "to"); bind("#f-q", "q", "input"); bind("#f-sort", "sort");
  $("#f-all").checked = !state.canonical; $("#f-all").addEventListener("change", (e) => { state.canonical = !e.target.checked; drawStream(); });
  $("#list").addEventListener("toggle", (ev) => { const d = ev.target; if (d.tagName === "DETAILS" && d.open && !d.dataset.done) { d.dataset.done = "1"; $(".detail", d).innerHTML = detailHtml(D.byId[d.dataset.id]); } }, true);
  $("#more").addEventListener("click", (ev) => { if (ev.target.closest("button")) { state.limit += 60; drawStream(); } });
  $("#count").addEventListener("click", (ev) => { if (ev.target.closest("button")) { Object.assign(state, { type: "", polarity: "", entity: "", from: "", to: "", q: "", canonical: true, limit: 60 }); ["#f-type", "#f-entity", "#f-pol", "#f-from", "#f-to", "#f-q"].forEach((id) => ($(id).value = "")); $("#f-all").checked = false; drawStream(); drawStrip(); } });
  $("#strip-toggle").addEventListener("click", (ev) => { const t = $("#strip-table"); t.hidden = !t.hidden; ev.target.setAttribute("aria-expanded", String(!t.hidden)); ev.target.textContent = t.hidden ? "View as table" : "Hide table"; fitTables(); });
  $("#strip-table").addEventListener("click", (ev) => { const b = ev.target.closest("button[data-from]"); if (b) pickWeek(b.dataset.from, b.dataset.to); });
  drawStrip(); drawStream();
}
function filtered() {
  const q = state.q.trim().toLowerCase();
  return D.events.events.filter((e) =>
    (!state.canonical || e.is_canonical) && (!state.type || e.type === state.type) &&
    (!state.entity || (e.entities || []).some((x) => x.id === state.entity)) &&
    (!state.polarity || (e.polarity || []).some((p) => String(p.polarity) === state.polarity && (!state.entity || p.entity_id === state.entity))) &&
    (!state.from || e.date >= state.from) && (!state.to || e.date <= state.to) &&
    (!q || (e.title + " " + (e.summary || "")).toLowerCase().includes(q)));
}
function drawStream() {
  const rows = filtered(), byImp = state.sort === "importance";
  rows.sort((a, b) => (byImp ? (b.importance || 0) - (a.importance || 0) || b.date.localeCompare(a.date) : b.date.localeCompare(a.date) || (b.importance || 0) - (a.importance || 0)));
  const active = state.type || state.entity || state.polarity || state.from || state.to || state.q.trim() || !state.canonical;
  $("#count").innerHTML = `<span><b>${int(rows.length)}</b> ${state.canonical ? "stories" : "items"} match${rows.length === 1 && state.canonical ? "es" : ""}${state.from || state.to ? `, ${state.from ? "from " + fdate(state.from) : ""}${state.to ? " to " + fdate(state.to) : ""}` : ""}.</span>${active ? '<button class="btn" type="button">Clear filters</button>' : ""}`;
  $("#list").innerHTML = rows.length ? rows.slice(0, state.limit).map(evRow).join("") : `<div class="empty" style="margin-top:1rem"><h3>Nothing matches these filters</h3><p>Widen the dates or clear the search. The stream only holds what the sources on the <a href="#sources">source health</a> page delivered.</p></div>`;
  $("#more").innerHTML = rows.length > state.limit ? `<button class="btn solid" type="button">Show 60 more</button><span>Showing ${int(Math.min(state.limit, rows.length))} of ${int(rows.length)}</span>` : rows.length ? `<span>End of list: ${int(rows.length)} shown.</span>` : "";
}
function evRow(e) {
  return `<article class="ev"><div class="when"><time datetime="${esc(e.date)}">${fdate(e.date)}</time>${imp(e.importance)}</div>
  <h3><a href="${safeUrl(e.url)}" rel="noopener" target="_blank">${headline(e.title)}</a></h3>${chips(e)}
  ${e.summary && e.summary !== e.title ? `<p class="summary">${esc(e.summary)}</p>` : ""}
  <p class="src">${srcLine(e)}</p>
  <details data-id="${esc(e.id)}"><summary>Sources, classification and score</summary><div class="detail"></div></details></article>`;
}
function detailHtml(e) {
  if (!e) return "";
  const comps = Object.entries(e.importance_components || {}).map(([k, v]) => `<tr><td>${esc(cap(lab(k)))}</td><td class="num">${fmt(v)}</td><td class="num">${fmt((e.importance_weights || {})[k])}</td><td class="bar-cell" style="width:8rem"><i style="width:${Math.round(100 * Math.max(0, Math.min(1, v)))}%"></i></td></tr>`).join("");
  const votes = Object.entries(e.rule_votes || {}).map(([k, v]) => `${esc(k)} says ${esc(lab(v))}`).join("; ") || "none fired";
  const probs = Object.entries(e.model_probs || {}).map(([k, v]) => `${esc(lab(k))} ${fmt(v)}`).join(", ") || "not available";
  const members = e.cluster_size > 1 && D.cluster[e.cluster_id] ? D.cluster[e.cluster_id].members : [{ url: e.url, publisher: e.publisher || e.source_id, tier_label: e.tier_label }];
  const car = e.car ? Object.entries(e.car).map(([sym, w]) => `${esc(sym)}: ` + Object.entries(w).map(([k, v]) => `CAR ${esc(k)} ${pct(v)}`).join(", ")).join("; ") : "";
  return `<p><b>Sources.</b> ${members.map((m) => `<a href="${safeUrl(m.url)}" rel="noopener" target="_blank">${esc(m.publisher)}</a> <span class="muted">(${esc(tier(m.tier_label))})</span>`).join(", ")}</p>
  <p><b>Type.</b> ${esc(cap(lab(e.type)))}, decided by ${esc(e.type_method)} with confidence ${fmt(e.type_confidence)}. Rule votes: ${votes}. Text model: ${probs}.</p>
  <p><b>Polarity.</b> ${(e.polarity || []).map((p) => `${esc(D.entityName[p.entity_id] || p.entity_id)}: ${POL[p.polarity]} (${esc(p.role)}; ${esc(p.basis)})`).join("; ") || "No market company or drug is linked to this item."}</p>
  ${car ? `<p><b>Market reaction.</b> ${car}</p>` : ""}
  <table class="mini"><thead><tr><th scope="col">Importance component</th><th scope="col" class="num">Value</th><th scope="col" class="num">Weight</th><th scope="col" aria-hidden="true"></th></tr></thead><tbody>${comps}</tbody></table>`;
}

/* timeline strip: one thin column per week, this week in the accent, a blip for a high-scoring story */
function weeks() {
  const narrow = ($("#strip") ? $("#strip").clientWidth : 800) < 560, n = narrow ? 26 : 52;
  const end = utc((D.meta.date_range || [])[1] > weekWindow()[1] ? D.meta.date_range[1] : weekWindow()[1]);
  const mon = new Date(end); mon.setUTCDate(mon.getUTCDate() - ((mon.getUTCDay() + 6) % 7));
  const out = [];
  for (let i = n - 1; i >= 0; i--) { const s = new Date(mon); s.setUTCDate(s.getUTCDate() - 7 * i); const e = new Date(s); e.setUTCDate(e.getUTCDate() + 6); out.push({ from: iso(s), to: iso(e), n: 0, top: null }); }
  const first = out[0].from, idx = (d) => Math.floor((utc(d) - utc(first)) / 6048e5);
  D.events.events.forEach((e) => { if (!e.is_canonical || e.date < first) return; const w = out[idx(e.date)]; if (!w) return; w.n++; if (!w.top || (e.importance || 0) > (w.top.importance || 0)) w.top = e; });
  return out;
}
function drawStrip() {
  const host = $("#strip"); if (!host) return;
  const ws = weeks(), W = Math.max(280, host.clientWidth), H = 104, m = { t: 26, b: 22 }, slot = W / ws.length, bw = Math.max(3, Math.min(22, slot - 2));
  const max = Math.max(1, ...ws.map((w) => w.n)), y = (v) => H - m.b - (v / max) * (H - m.t - m.b);
  const peak = ws.reduce((a, w, i) => (w.n > ws[a].n ? i : a), 0), last = ws.length - 1;
  $("#strip-sub").textContent = `stories per week, last ${ws.length} weeks`;
  let g = `<line class="base" x1="0" x2="${W}" y1="${H - m.b + 0.5}" y2="${H - m.b + 0.5}"/>`;
  let prevMonth = -1, lastLabelX = -99;
  ws.forEach((w, i) => {
    const x = i * slot + (slot - bw) / 2, top = y(w.n), hh = H - m.b - top, sel = state.from === w.from && state.to === w.to;
    const d = ymd(w.from);
    if (d[1] !== prevMonth) { prevMonth = d[1]; const lx = i * slot; if (lx - lastLabelX > 44 && lx < W - 30) { g += `<text x="${lx.toFixed(1)}" y="${H - 5}">${MONTHS[d[1] - 1].slice(0, 3)}${d[1] === 1 || lastLabelX < 0 ? " " + d[0] : ""}</text>`; lastLabelX = lx; } }
    g += `<rect class="hit" data-i="${i}" x="${(i * slot).toFixed(1)}" y="0" width="${slot.toFixed(1)}" height="${H - m.b}"/>`;
    if (w.n) g += `<path class="col${i === last ? " now" : ""}${sel ? " sel" : ""}" d="M${x.toFixed(1)},${H - m.b}v${(-Math.max(1, hh - 2)).toFixed(1)}q0,-2 2,-2h${(bw - 4).toFixed(1)}q2,0 2,2v${Math.max(1, hh - 2).toFixed(1)}z" pointer-events="none"/>`;
    const blip = w.top && (w.top.importance || 0) >= 75;
    if (blip) g += `<circle class="blip" cx="${(x + bw / 2).toFixed(1)}" cy="${(top - 8).toFixed(1)}" r="4" pointer-events="none"/>`;
    if (i === peak || i === last) g += `<text class="val" x="${Math.max(8, Math.min(W - 8, x + bw / 2)).toFixed(1)}" y="${(top - (blip ? 17 : 5)).toFixed(1)}" text-anchor="middle">${w.n}</text>`;
  });
  host.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Stories per week for the last ${ws.length} weeks; the table view lists every week">${g}</svg>`;
  $$(".hit", host).forEach((r) => {
    const w = ws[+r.dataset.i];
    tipOn(r, () => `<strong>Week of ${esc(span(w.from, w.to))}</strong>${w.n} ${w.n === 1 ? "story" : "stories"}${w.top ? `<br><span class="k">Top:</span> ${esc(w.top.title.slice(0, 120))} (${fmt(w.top.importance, 0)})` : ""}`);
    r.addEventListener("click", () => pickWeek(w.from, w.to));
  });
  $("#strip-table").innerHTML = `<div class="table-wrap" style="margin-top:.6rem"><table class="stack"><thead><tr><th scope="col">Week</th><th scope="col" class="num">Stories</th><th scope="col">Highest-scored story</th><th scope="col" class="num">Score</th></tr></thead><tbody>${ws.slice().reverse().map((w) => `<tr><td data-l="Week"><button class="btn link" type="button" data-from="${w.from}" data-to="${w.to}">${esc(span(w.from, w.to))}</button></td><td class="num" data-l="Stories">${w.n}</td><td data-l="Top story">${w.top ? esc(w.top.title) : ""}</td><td class="num" data-l="Score">${w.top ? fmt(w.top.importance, 0) : ""}</td></tr>`).join("")}</tbody></table></div>`;
}
function pickWeek(from, to) {
  const same = state.from === from && state.to === to;
  state.from = same ? "" : from; state.to = same ? "" : to; state.limit = 60;
  $("#f-from").value = state.from; $("#f-to").value = state.to;
  drawStream(); drawStrip();
  if (!same) $("#stream").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
}

/* safety signals to watch: newest and rising first, each with its IC interval on one shared scale */
/* a change point counts when its FDR-adjusted q (or, in older builds, its p) is below 0.05 */
const cpSig = (p) => (isNum(p.cp_q_value) ? p.cp_q_value < 0.05 : isNum(p.cp_p_value) && p.cp_p_value < 0.05);
function watchList() {
  const ps = (D.signals.pairs || []).filter((p) => p.on_watchlist && p.signal && isNum(p.ic));
  const rising = (p) => p.cp_direction === "up" && cpSig(p);
  const rank = (p) => (p.trend === "newly_emerging" ? 0 : rising(p) ? 1 : 2);
  return ps.sort((a, b) => rank(a) - rank(b) || (rank(a) === 1 ? String(b.cp_quarter).localeCompare(String(a.cp_quarter)) : 0) || (b.ic025 || 0) - (a.ic025 || 0));
}
const trendText = (p) => { const bits = []; if (p.trend && p.trend !== "none") bits.push(cap(lab(p.trend))); if (p.caveat) bits.push(esc(cap(p.caveat))); else if (p.cp_quarter && cpSig(p)) bits.push(`share of reports shifted ${esc(p.cp_direction)} in ${esc(String(p.cp_quarter).replace("Q", " Q"))}`); return bits.join(". ") || "No trend call"; };
function forest(p, lo, hi, axis) {
  const W = 240, x = (v) => 8 + ((v - lo) / (hi - lo)) * (W - 16);
  if (axis) { let t = ""; for (let v = Math.ceil(lo); v <= hi; v += 2) t += `<text x="${x(v).toFixed(1)}" y="14" text-anchor="middle">${v}</text>`; return `<svg class="forest" viewBox="0 0 ${W} 22" aria-hidden="true">${t}</svg>`; }
  return `<svg class="forest" viewBox="0 0 ${W} 22" role="img" aria-label="IC ${fmt(p.ic)}, 95% interval ${fmt(p.ic025)} to ${fmt(p.ic975)}"><line class="track" x1="8" x2="${W - 8}" y1="11" y2="11"/><line class="zero" x1="${x(0).toFixed(1)}" x2="${x(0).toFixed(1)}" y1="1" y2="21"/><line class="ci" x1="${x(Math.max(lo, p.ic025)).toFixed(1)}" x2="${x(Math.min(hi, p.ic975)).toFixed(1)}" y1="11" y2="11"/><circle class="pt" cx="${x(p.ic).toFixed(1)}" cy="11" r="4.5"/></svg>`;
}
function watchHtml() {
  const meta = D.signals.meta || {};
  if (!meta.available) return `<div class="empty"><h3>No safety-signal table in this build</h3><p>${esc(cap(meta.reason || "the signals stage did not run"))}.</p></div>`;
  const ps = watchList().slice(0, 6);
  if (!ps.length) return `<div class="empty"><h3>No watch-list pair meets the screening rule</h3><p>${int(meta.n_pairs)} pairs were screened. <a href="#signals">See the full table</a>.</p></div>`;
  const lo = Math.min(-0.5, ...ps.map((p) => p.ic025)), hi = Math.max(2, Math.ceil(Math.max(...ps.map((p) => p.ic975)) + 0.3));
  return `<div><div class="watch"><div class="watch-head"><span>Drug and reaction (MedDRA term)</span><span>IC with 95% interval${forest(null, lo, hi, true)}</span><span>Reports</span><span>Trend</span></div><ul>${ps.map((p) => `<li><span class="pair">${esc(p.drug_name)} <span>and ${esc(String(p.reaction).toLowerCase())}</span></span>${forest(p, lo, hi)}<span class="counts"><b>${int(p.a)}</b> observed, ${fmt(p.expected, 1)} expected</span><span class="trend">${trendText(p)}</span></li>`).join("")}</ul></div>
  <p class="more"><a href="#signals">All ${int(meta.n_pairs)} pairs, quarterly trends and methods</a></p></div>`;
}
function srcState(s) { const h = s.health; if (!s.enabled) return "off"; if (!h) return "never"; if (h.ok) return "ok"; if (h.skipped_reason) return "skipped"; return "failed"; }
const SRC_LABEL = { ok: "Ran clean", failed: "Failed", skipped: "Skipped", off: "Disabled", never: "Never run" };
const stMark = (k) => `<span class="st ${k === "ok" ? "" : k === "failed" ? "bad" : "idle"}">${SRC_LABEL[k]}</span>`;
function healthHtml() {
  const rows = D.sources.sources || [], by = { ok: [], failed: [], skipped: [], off: [], never: [] };
  rows.forEach((s) => by[srcState(s)].push(s));
  const enabled = rows.filter((s) => s.enabled).length;
  const runAt = rows.map((s) => (s.health || {}).run_at).filter(Boolean).sort().pop();
  const short = (t, n = 110) => { t = String(t || "").replace(/^RuntimeError:\s*/, ""); return t.length > n ? t.slice(0, n - 1) + "…" : t; };
  const item = (s, why) => `${esc(s.name)}${why ? ` <span class="why">(${esc(short(why))})</span>` : ""}`;
  const idle = by.skipped.concat(by.never, by.off);
  return `<div><p class="dateline" style="margin-bottom:.6rem"><strong>${by.ok.length} of ${enabled} enabled sources ran clean</strong>${runAt ? ` on the last ingest, ${fstamp(runAt)}` : ""}. ${by.failed.length ? `${by.failed.length} failed.` : "None failed."}</p><dl class="health">
  ${by.failed.length ? `<div><dt>${stMark("failed")}</dt><dd>${by.failed.map((s) => item(s, s.health.error)).join("; ")}</dd></div>` : ""}
  ${idle.length ? `<div><dt><span class="st idle">Not run</span></dt><dd>${idle.map((s) => item(s, (s.health || {}).skipped_reason ? "skipped: " + s.health.skipped_reason : !s.enabled ? "disabled; adapter " + s.status : "never run")).join("; ")}</dd></div>` : ""}
  <div><dt>${stMark("ok")}</dt><dd>${by.ok.map((s) => `${esc(s.name)}${s.health.records_new ? ` <span class="why">(${int(s.health.records_new)} new)</span>` : ""}`).join("; ") || "None"}</dd></div></dl></div>`;
}

/* ------------------------------------------------------------------ stories */
function pageStories() {
  const cs = D.clusters.clusters; let limit = 40;
  $("#app").innerHTML = `<header class="page-head"><h1>Stories</h1><p class="standfirst">${int(cs.length)} stories were reported by more than one source. Items are grouped by text similarity; the marked row is the canonical item, chosen as the most authoritative source and then the earliest.</p></header>
  <section class="band"><div class="row"><h2 class="label">Multi-source stories<small>newest first</small></h2><div class="wide"><div id="stories" style="border-top:2px solid var(--ink)"></div><div class="more" id="more"></div></div></div></section>`;
  const draw = () => {
    $("#stories").innerHTML = cs.length ? cs.slice(0, limit).map((c) => `<article class="story"><h3>${esc(c.title)}</h3><p class="byline"><time datetime="${esc(c.date)}">${fdate(c.date)}</time>${typeChip(c.type)}<span>${c.size} items</span>${imp(c.importance)}</p>
    <div class="table-wrap"><table class="stack"><thead><tr><th scope="col" style="width:7.5rem">Date</th><th scope="col" style="width:17rem">Source</th><th scope="col">Item</th></tr></thead><tbody>${c.members.map((m) => `<tr><td class="nowrap" data-l="Date">${fdate(m.date)}</td><td data-l="Source">${m.is_canonical ? '<span class="lede-mark" title="Canonical item"></span><span class="vh">Canonical item: </span> ' : ""}${esc(m.publisher)}<small>${esc(tier(m.tier_label))}</small></td><td data-l="Item"><a href="${safeUrl(m.url)}" rel="noopener" target="_blank">${esc(m.title)}</a></td></tr>`).join("")}</tbody></table></div></article>`).join("") : `<div class="empty" style="margin-top:1rem"><h3>No multi-source stories in this build</h3><p>Every item in the stream came from a single source.</p></div>`;
    $("#more").innerHTML = cs.length > limit ? `<button class="btn solid" type="button">Show 40 more</button><span>Showing ${limit} of ${int(cs.length)}</span>` : "";
    fitTables();
  };
  $("#more").addEventListener("click", (ev) => { if (ev.target.closest("button")) { limit += 40; draw(); } });
  draw();
}

/* ------------------------------------------------------------------ charts */
const ticks = (lo, hi, n = 5) => { const step = Math.pow(10, Math.floor(Math.log10((hi - lo) / n || 1))); const s = [1, 2, 5, 10].map((k) => k * step).find((k) => (hi - lo) / k <= n) || step * 10; const out = []; for (let v = Math.ceil(lo / s) * s; v <= hi + 1e-9; v += s) out.push(Number(v.toFixed(6))); return out; };
const plotW = (host) => Math.max(300, Math.min(1100, host.clientWidth - 24));

function volcano(host, pairs) {
  const pts = pairs.filter((p) => isNum(p.ic) && isNum(p.neg_log10_p)).map((p) => ({ ...p, y: Math.log10(1 + Math.max(0, p.neg_log10_p)) }));
  if (!pts.length) { host.innerHTML = `<p class="muted">No pairs to plot.</p>`; return; }
  const W = plotW(host), small = W < 520, H = small ? 320 : 400, m = { l: small ? 44 : 58, r: 14, t: 14, b: 44 };
  const xlo = Math.min(-1, ...pts.map((p) => p.ic)), xhi = Math.max(1, ...pts.map((p) => p.ic)) + 0.2, yhi = Math.max(1, ...pts.map((p) => p.y)) * 1.05;
  const xs = (v) => m.l + ((v - xlo) / (xhi - xlo)) * (W - m.l - m.r), ys = (v) => H - m.b - (v / yhi) * (H - m.t - m.b);
  const yt = [0, 1, 10, 100, 1000, 10000, 100000, 1000000].filter((v) => Math.log10(1 + v) <= yhi);
  let g = "";
  yt.forEach((v) => { const y = ys(Math.log10(1 + v)); g += `<line class="gridline" x1="${m.l}" x2="${W - m.r}" y1="${y}" y2="${y}"/><text x="${m.l - 6}" y="${y + 4}" text-anchor="end">${v.toLocaleString("en-US")}</text>`; });
  ticks(xlo, xhi, small ? 4 : 7).forEach((v) => { g += `<text x="${xs(v)}" y="${H - m.b + 16}" text-anchor="middle">${v}</text>`; });
  g += `<line class="axisline" x1="${m.l}" x2="${W - m.r}" y1="${H - m.b}" y2="${H - m.b}"/><text x="${(W + m.l - m.r) / 2}" y="${H - 6}" text-anchor="middle">${small ? "Information Component (IC)" : "Information Component: log2 of observed over expected reports, shrunk"}</text><text transform="translate(12,${(H - m.b + m.t) / 2}) rotate(-90)" text-anchor="middle">−log10 p (log scale)</text>`;
  g += `<line class="ref" x1="${xs(0)}" x2="${xs(0)}" y1="${m.t}" y2="${H - m.b}"/><text x="${xs(0) + 5}" y="${m.t + 10}">IC 0: as expected</text>`;
  const order = pts.map((p, i) => i).sort((a, b) => pts[a].signal - pts[b].signal || pts[a].on_watchlist - pts[b].on_watchlist);
  g += order.map((i) => { const p = pts[i]; return `<circle class="dot ${p.signal ? "sig" : "non"}${p.on_watchlist ? " watchring" : ""}" data-i="${i}" cx="${xs(p.ic).toFixed(1)}" cy="${ys(p.y).toFixed(1)}" r="${(p.on_watchlist ? 5.5 : 4.5) - (small ? 1 : 0)}"/>`; }).join("");
  const top = pts.filter((p) => p.signal).sort((a, b) => b.y - a.y).slice(0, small ? 2 : 3);
  let lastY = -99;
  g += top.map((p) => { const right = xs(p.ic) > W * 0.55; let y = Math.max(m.t + 24, ys(p.y) + 4); if (Math.abs(y - lastY) < 14) y = lastY + 14; lastY = y; return `<text class="lbl" x="${xs(p.ic) + (right ? -10 : 10)}" y="${y}" text-anchor="${right ? "end" : "start"}">${esc(p.drug_name)}, ${esc(String(p.reaction).toLowerCase())}</text>`; }).join("");
  g += `<rect class="over" x="${m.l}" y="${m.t}" width="${W - m.l - m.r}" height="${H - m.t - m.b}" fill="transparent"/>`;
  host.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Volcano plot of ${pts.length} drug and reaction pairs; every value is in the table below">${g}</svg>`;
  const svg = $("svg", host), over = $(".over", host); let hl = null;
  const clear = () => { if (hl) hl.classList.remove("hl"); hl = null; };
  tipOn(over, (ev) => {
    const r = svg.getBoundingClientRect(), k = W / r.width, px = (ev.clientX - r.left) * k, py = (ev.clientY - r.top) * k;
    let best = -1, bd = 26 * 26;
    pts.forEach((p, i) => { const dx = xs(p.ic) - px, dy = ys(p.y) - py, d2 = dx * dx + dy * dy; if (d2 < bd) { bd = d2; best = i; } });
    clear(); if (best < 0) return "";
    hl = $(`circle[data-i="${best}"]`, host); if (hl) hl.classList.add("hl");
    const p = pts[best];
    return `<strong>${esc(p.drug_name)}, ${esc(String(p.reaction).toLowerCase())}</strong>${int(p.a)} reports <span class="k">(${fmt(p.expected, 1)} expected)</span><br>IC ${fmt(p.ic)} <span class="k">95% interval ${fmt(p.ic025)} to ${fmt(p.ic975)}</span><br>ROR ${fmt(p.ror)} <span class="k">(${fmt(p.ror_lo)} to ${fmt(p.ror_hi)})</span><br>PRR ${fmt(p.prr)}, EB05 ${fmt(p.eb05)}<br>q ${qfmt(p.q_value)}${p.signal ? "<br>Meets the screening rule" : ""}${p.on_watchlist ? "<br>On the watch-list" : ""}`;
  }, clear);
}
function lineChart(host, id, xsLabels, series, band, yl, zero = true, vline = null) {
  const all = series.flatMap((s) => s.values).concat(band ? band.lo.concat(band.hi) : []).filter((v) => v !== null && Number.isFinite(v));
  if (!all.length) { host.innerHTML = `<p class="muted">No data to plot for this selection.</p>`; return; }
  const W = plotW(host), small = W < 520, H = small ? 260 : 320, m = { l: small ? 44 : 54, r: small ? 40 : 56, t: 14, b: 30 };
  let lo = Math.min(...all, zero ? 0 : Infinity), hi = Math.max(...all, zero ? 0 : -Infinity); if (hi === lo) hi = lo + 1; const pad = (hi - lo) * 0.08; lo -= pad; hi += pad;
  const n = xsLabels.length, xs = (i) => m.l + (n > 1 ? (i / (n - 1)) * (W - m.l - m.r) : 0), ys = (v) => H - m.b - ((v - lo) / (hi - lo)) * (H - m.t - m.b);
  const path = (vals) => vals.map((v, i) => (v === null ? "" : `${i && vals[i - 1] !== null ? "L" : "M"}${xs(i).toFixed(1)},${ys(v).toFixed(1)}`)).join("");
  const step = Math.max(1, Math.ceil(n / (small ? 5 : 10)));
  let g = "";
  ticks(lo, hi).forEach((v) => { g += `<line class="gridline" x1="${m.l}" x2="${W - m.r}" y1="${ys(v)}" y2="${ys(v)}"/><text x="${m.l - 6}" y="${ys(v) + 4}" text-anchor="end">${series[0].tick ? series[0].tick(v) : v}</text>`; });
  xsLabels.forEach((l, i) => { if (i % step === 0) g += `<text x="${xs(i)}" y="${H - m.b + 17}" text-anchor="middle">${esc(l)}</text>`; });
  g += `<text transform="translate(12,${(H - m.b + m.t) / 2}) rotate(-90)" text-anchor="middle">${esc(yl)}</text>`;
  if (zero) g += `<line class="axisline" x1="${m.l}" x2="${W - m.r}" y1="${ys(0)}" y2="${ys(0)}"/>`;
  if (vline !== null && vline >= 0) g += `<line class="ref" x1="${xs(vline)}" x2="${xs(vline)}" y1="${m.t}" y2="${H - m.b}"/><text x="${xs(vline) + 5}" y="${m.t + 10}">day 0</text>`;
  if (band) { const up = band.hi.map((v, i) => `${i ? "L" : "M"}${xs(i).toFixed(1)},${ys(v).toFixed(1)}`).join(""); const dn = band.lo.map((v, i) => `L${xs(n - 1 - i).toFixed(1)},${ys(band.lo[n - 1 - i]).toFixed(1)}`).join(""); g += `<path class="bandfill" d="${up}${dn}Z"/>`; }
  series.forEach((s) => { g += `<path class="series" d="${path(s.values)}"/>`; let li = n - 1; while (li > 0 && s.values[li] === null) li--; if (s.values[li] !== null) g += `<circle cx="${xs(li)}" cy="${ys(s.values[li])}" r="4" fill="var(--accent-fill)" stroke="var(--sheet)" stroke-width="2"/><text class="lbl" x="${xs(li) + 8}" y="${ys(s.values[li]) + 4}">${s.fmt(s.values[li])}</text>`; });
  g += `<line id="${id}-x" class="cross" y1="${m.t}" y2="${H - m.b}" visibility="hidden"/><rect id="${id}-hit" x="${m.l}" y="${m.t}" width="${W - m.l - m.r}" height="${H - m.t - m.b}" fill="transparent"/>`;
  host.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(yl)} by ${esc(xsLabels[0])} to ${esc(xsLabels[n - 1])}; the table view lists every value">${g}</svg>`;
  const hit = $(`#${id}-hit`), cross = $(`#${id}-x`);
  tipOn(hit, (ev) => { const r = hit.getBoundingClientRect(); const i = Math.max(0, Math.min(n - 1, Math.round(((ev.clientX - r.left) / r.width) * (n - 1)))); cross.setAttribute("x1", xs(i)); cross.setAttribute("x2", xs(i)); cross.setAttribute("visibility", "visible");
    return `<strong>${esc(xsLabels[i])}</strong>` + series.map((s) => `${s.fmt(s.values[i])} <span class="k">${esc(s.name)}</span>`).join("<br>") + (band ? `<br>${series[0].fmt(band.lo[i])} to ${series[0].fmt(band.hi[i])} <span class="k">${esc(band.name)}</span>` : ""); }, () => cross.setAttribute("visibility", "hidden"));
}

/* ------------------------------------------------------------------ signals */
function pageSignals() {
  const s = D.signals, meta = s.meta || {};
  if (!meta.available) { $("#app").innerHTML = `<header class="page-head"><h1>Safety signals</h1></header><section class="band"><div class="row"><h2 class="label">Status</h2><div class="empty"><h3>No safety-signal table in this build</h3><p>${esc(cap(meta.reason || "the signals stage did not run"))}.</p><p>When FAERS counts are available this page shows a disproportionality screen for each drug and reaction pair, with its caveats.</p></div></div></section>`; return; }
  const pairs = s.pairs.slice();
  const qkeys = Object.keys(s.quarterly || {});
  const pairName = (k) => `${D.entityName[k.split("|")[0]] || k.split("|")[0]}, ${k.split("|")[1].toLowerCase()}`;
  const drugs = [...new Set(pairs.map((p) => p.drug_name))].sort();
  const f = { q: "", drug: "", sig: false, watch: false };
  const hasCal = pairs.some((p) => isNum(p.ror_cal)), nc = meta.negative_controls || null, ncRows = nc && nc.per_drug ? Object.entries(nc.per_drug) : [];
  $("#app").innerHTML = `<header class="page-head"><h1>Safety signals</h1><p class="standfirst">A disproportionality screen of FAERS spontaneous reports: for each drug and reaction, how much more often the pair is reported than the rest of the database would predict.</p></header>
  <section class="band"><div class="row"><h2 class="label">Read this first</h2>
    <div class="callout"><h2>Reports are not risk</h2><ul>${(meta.caveats || []).map((c) => `<li>${emph(c)}</li>`).join("")}</ul></div>
    <aside class="note"><ul><li><strong>FAERS data version ${esc(meta.faers_version)}.</strong> Reports received since ${esc(String(meta.window_start).replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3"))}; ${int(meta.n_total_reports)} reports in the background (${esc(meta.background)}).</li><li>${int(meta.n_signals)} of ${int(meta.n_pairs)} pairs meet the screening rule: ${esc(meta.signal_rule)}.</li><li>Drug matching: ${esc(meta.drug_match)}.</li>${meta.synthetic ? "<li><strong>SYNTHETIC background counts.</strong> Demo data only.</li>" : ""}</ul></aside></div></section>
  <section class="band"><div class="row"><h2 class="label">All pairs at once</h2>
    <figure class="fig wide"><h3>Strength of disproportionality against statistical evidence</h3><p class="cap">Each dot is one drug and reaction pair. Further right means reported more often than expected; higher means stronger evidence against chance. Hover for the numbers; the table below holds every value.</p>
    <div class="plot" id="volcano"></div><div class="legend"><span><i class="dot" style="background:var(--accent-fill)"></i>meets the screening rule</span><span><i class="dot" style="opacity:.6"></i>does not</span><span><i class="ring"></i>on the market watch-list</span></div></figure></div></section>
  ${qkeys.length ? `<section class="band"><div class="row"><h2 class="label">Trend by quarter<small>watch-list pairs</small></h2>
    <figure class="fig wide"><div class="filters"><label>Drug and reaction<select id="qsel">${qkeys.map((k) => `<option value="${esc(k)}">${esc(pairName(k))}</option>`).join("")}</select></label></div>
    <h3 id="qtitle" style="margin-top:.9rem"></h3><p class="cap">Cumulative Information Component with its 95% credibility interval. An interval that sits above 0 means the pair has been reported more often than expected up to that quarter.</p>
    <div class="plot" id="qchart"></div><div class="legend"><span><i class="line"></i>cumulative IC</span><span><i style="background:var(--band);width:1rem"></i>95% credibility interval</span><button class="btn link" type="button" id="qtoggle" aria-expanded="false">View as table</button></div><div id="qtable" hidden></div></figure></div></section>` : ""}
  ${ncRows.length ? `<section class="band"><div class="row"><h2 class="label">Negative-control check<small>how much noise to expect</small></h2>
    <figure class="fig"><h3>Reactions with no known link to these drugs do not sit at a ratio of 1</h3><p class="cap">For each drug, the reporting odds ratio was computed for ${(nc.reactions || []).length || "a set of"} reactions chosen as unrelated (colds, sprains, toothache and similar). Their spread is the noise floor: a ratio inside the null range cannot be told apart from an unrelated reaction.</p>
    <div class="table-wrap" style="margin-top:.6rem"><table><thead><tr><th scope="col">Drug</th><th scope="col" class="num">Controls</th><th scope="col" class="num">Controls that meet the screening rule</th><th scope="col" class="num">Median ROR of controls</th><th scope="col" class="num">Null range, 95%</th></tr></thead><tbody>${ncRows.map(([d, v]) => `<tr><td class="name">${esc(D.entityName[d] || d)}</td><td class="num">${int(v.n_controls)}</td><td class="num">${int(v.n_screen_positive)}</td><td class="num">${fmt(v.median_ror)}</td><td class="num">${fmt(v.null_ror_lo)} to ${fmt(v.null_ror_hi)}</td></tr>`).join("")}</tbody></table></div></figure>
    <aside class="note"><ul><li><strong>The calibrated ROR in the table divides out this bias and widens the interval.</strong> ${esc(cap(nc.method || ""))}.</li>${nc.selected_by ? `<li>Control reactions selected by: ${esc(nc.selected_by)}.</li>` : ""}</ul></aside></div></section>` : ""}
  <section class="band"><div class="row flat"><h2 class="label">Every pair<small>${int(pairs.length)} drug and reaction pairs</small></h2><div>
    <form class="filters" role="search" aria-label="Filter the signal table" onsubmit="return false"><label class="grow">Search<input type="search" id="s-q" placeholder="Drug or reaction" autocomplete="off"></label>
    <label>Drug<select id="s-drug"><option value="">All drugs</option>${drugs.map((d) => `<option>${esc(d)}</option>`).join("")}</select></label>
    <label class="check"><input type="checkbox" id="s-sig"> Meets the screening rule</label><label class="check"><input type="checkbox" id="s-watch"> On the watch-list</label></form>
    ${meta.table_note ? `<div class="callout slim" style="margin-top:.8rem"><p><strong>Before reading any row.</strong> ${esc(meta.table_note)}</p></div>` : ""}
    <p class="count" id="s-count" aria-live="polite"></p><div id="s-table" style="margin-top:.6rem"></div>
    <p class="note" style="margin-top:.7rem">Flags out of 4: Evans (PRR at least 2, chi-square at least 4, at least 3 reports), lower bound of ROR above 1, lower bound of IC (IC025) above 0, lower bound of EBGM (EB05) at least 2. A filled mark is on the market watch-list. PRR, ROR, IC and EBGM are four views of the same reporting ratio, not four independent tests.</p></div></div></section>`;
  volcano($("#volcano"), pairs);
  const tb = table($("#s-table"), { pageSize: 50, sort: hasCal ? 6 : 5, dir: -1, rows: pairs, empty: "No pair matches these filters.", cols: [
    { h: "Drug", w: "7.5rem", val: (p) => p.drug_name, cls: "name", cell: (p) => esc(p.drug_name) },
    { h: "Reaction <small>MedDRA preferred term</small>", w: "16rem", val: (p) => p.reaction, cell: (p) => `${p.on_watchlist ? '<span class="lede-mark" title="On the watch-list"></span><span class="vh">Watch-list: </span> ' : ""}${esc(String(p.reaction).toLowerCase())}${p.is_negative_control ? ' <span class="chip">negative control</span>' : ""}${p.caveat ? `<small>Caveat: ${esc(p.caveat)}.</small>` : ""}` },
    { h: "Reports <small>expected</small>", num: true, val: (p) => p.a, cell: (p) => `${int(p.a)}<small>${fmt(p.expected, 1)}</small>` },
    { h: "PRR <small>95% interval</small>", num: true, val: (p) => p.prr, cell: (p) => `${fmt(p.prr)}<small>${fmt(p.prr_lo)} to ${fmt(p.prr_hi)}</small>` },
    { h: "ROR <small>95% interval</small>", num: true, val: (p) => p.ror, cell: (p) => `${fmt(p.ror)}<small>${fmt(p.ror_lo)} to ${fmt(p.ror_hi)}</small>${isNum(p.ror_noclass) ? `<small>class excluded ${fmt(p.ror_noclass)}</small>` : ""}` },
    ...(hasCal ? [{ h: "ROR, calibrated <small>95% interval</small>", num: true, val: (p) => p.ror_cal, cell: (p) => (isNum(p.ror_cal) ? `${fmt(p.ror_cal)}<small>${fmt(p.ror_cal_lo)} to ${fmt(p.ror_cal_hi)}</small>` : "–") }] : []),
    { h: "IC <small>lower bound</small>", num: true, val: (p) => p.ic025, cell: (p) => `${fmt(p.ic)}<small>${fmt(p.ic025)}</small>` },
    { h: "EBGM <small>lower bound</small>", num: true, val: (p) => p.eb05, cell: (p) => `${fmt(p.ebgm)}<small>${fmt(p.eb05)}</small>` },
    { h: "Screen <small>flags of 4, q</small>", val: (p) => (p.signal ? 10 : 0) + p.n_flags, cls: "nowrap", cell: (p) => `${p.signal ? '<span class="flag">Meets rule</span>' : '<span class="muted">Below rule</span>'}<small>${p.n_flags} of 4, q ${qfmt(p.q_value)}</small>` },
    { h: "Trend", w: "11rem", val: (p) => p.trend || "", cell: (p) => (p.trend && p.trend !== "none" ? esc(cap(lab(p.trend))) : "") + (p.cp_quarter && cpSig(p) ? `<small>shift ${esc(p.cp_direction)} in ${esc(String(p.cp_quarter).replace("Q", " Q"))}</small>` : p.trend && p.trend !== "none" ? "" : '<span class="muted">Not tracked</span>') },
  ] });
  const apply = () => { const q = f.q.trim().toLowerCase(); const rows = pairs.filter((p) => (!q || (p.drug_name + " " + p.reaction).toLowerCase().includes(q)) && (!f.drug || p.drug_name === f.drug) && (!f.sig || p.signal) && (!f.watch || p.on_watchlist)); tb.set(rows); $("#s-count").innerHTML = `<span><b>${int(rows.length)}</b> of ${int(pairs.length)} pairs. Sorted by the IC lower bound at first; select a column heading to re-sort.</span>`; };
  $("#s-q").addEventListener("input", (e) => { f.q = e.target.value; apply(); }); $("#s-drug").addEventListener("change", (e) => { f.drug = e.target.value; apply(); });
  $("#s-sig").addEventListener("change", (e) => { f.sig = e.target.checked; apply(); }); $("#s-watch").addEventListener("change", (e) => { f.watch = e.target.checked; apply(); });
  apply();
  const sel = $("#qsel");
  if (sel) {
    const drawQ = () => { const rows = s.quarterly[sel.value] || []; $("#qtitle").textContent = cap(pairName(sel.value));
      lineChart($("#qchart"), "q", rows.map((r) => String(r.quarter).replace("Q", " Q")), [{ name: "cumulative IC", values: rows.map((r) => r.cum_ic), fmt: (v) => fmt(v) }], { name: "95% interval", lo: rows.map((r) => r.cum_ic025), hi: rows.map((r) => r.cum_ic975) }, "Cumulative IC");
      $("#qtable").innerHTML = `<div class="table-wrap" style="margin-top:.6rem"><table><thead><tr><th scope="col">Quarter</th><th scope="col" class="num">Reports in quarter</th><th scope="col" class="num">Drug reports</th><th scope="col" class="num">Quarter IC</th><th scope="col" class="num">Cumulative IC</th><th scope="col" class="num">95% interval</th></tr></thead><tbody>${rows.map((r) => `<tr><td>${esc(String(r.quarter).replace("Q", " Q"))}</td><td class="num">${int(r.a)}</td><td class="num">${int(r.n_drug)}</td><td class="num">${fmt(r.ic)}</td><td class="num">${fmt(r.cum_ic)}</td><td class="num">${fmt(r.cum_ic025)} to ${fmt(r.cum_ic975)}</td></tr>`).join("")}</tbody></table></div>`; fitTables(); };
    sel.addEventListener("change", drawQ); drawQ();
    $("#qtoggle").addEventListener("click", (ev) => { const t = $("#qtable"); t.hidden = !t.hidden; ev.target.setAttribute("aria-expanded", String(!t.hidden)); ev.target.textContent = t.hidden ? "View as table" : "Hide table"; fitTables(); });
  }
}

/* ------------------------------------------------------------------ event study */
function pageEventStudy() {
  const es = D.eventstudy, st = es.status || {}, cfg = st.config || {};
  const method = `<dl class="facts"><div><dt>Model</dt><dd>Market model${(st.factors || []).length ? " (" + esc(st.factors.join(" + ")) + ")" : cfg.benchmark ? ` against ${esc(cfg.benchmark)}${cfg.sector ? " and " + esc(cfg.sector) : ""}` : ""}</dd></div><div><dt>Estimation window</dt><dd>Trading days ${esc((cfg.estimation_window || []).join(" to "))} before the event${cfg.min_est_obs ? `, at least ${esc(cfg.min_est_obs)} observations` : ""}</dd></div><div><dt>Event windows</dt><dd>${(cfg.windows || []).map((w) => `[${w[0]}, ${w[1] >= 0 ? "+" : ""}${w[1]}]`).join(" and ") || "–"} trading days around day 0</dd></div></dl>`;
  if (!st.available) {
    $("#app").innerHTML = `<header class="page-head"><h1>Event study</h1><p class="standfirst">How the subject company's share price moved around each event, measured as a cumulative abnormal return against a market model.</p></header>
    <section class="band"><div class="row"><h2 class="label">Status</h2><div class="empty"><h3>Not run in this build</h3><p>${esc(cap(st.reason || "the event-study stage did not run"))}.</p><p>No price series is published or simulated here. When the registered analysis has run, this page lists the abnormal return for each event with its test statistics and a chart of the days around it.</p></div>
    <aside class="note"><ul>${st.note ? `<li><strong>Withdrawn numbers.</strong> ${esc(st.note)}</li>` : `<li><strong>The event study has not yet been run on real prices.</strong> The <a href="#sources">source health</a> page records why each price provider was skipped.</li>`}</ul></aside></div></section>
    <section class="band"><div class="row"><h2 class="label">Method, as configured</h2>${method}</div></section>`; return;
  }
  const w0 = "[-1,+1]";
  const rows = es.events.filter((r) => r.role === "subject" && r.window === w0).sort((a, b) => String(b.event_date).localeCompare(String(a.event_date)));
  const R = es.results || null, flow = R ? R.flow : {}, des = R ? R.design : {}, pre = R ? R.preregistration : null;
  const repo = "https://github.com/EmmaZhao422/pharma-event-radar/blob/main/";
  const polM = (v) => PM[String(v > 0 ? 1 : v < 0 ? -1 : 0)] + `<span class="vh">${v > 0 ? "positive" : v < 0 ? "negative" : "neutral"}</span>`;
  const spct = (x, d = 2) => (isNum(x) ? (x > 0 ? "+" : "") + (100 * x).toFixed(d) + "%" : "–");
  const verdict = (r) => (r.group === "ALL" ? "pooled, not in the family" : !r.inferential ? "too few events to test" : isNum(r.q_value) && r.q_value < (des.q_level || 0.05) ? "significant" : isNum(r.kp_p) && r.kp_p < 0.05 ? "nominal, does not survive correction" : "not significant");
  const groupCols = (withQ) => [
    { h: "Group", val: (r) => r.group, cls: "name", cell: (r) => esc(lab(r.group)) }, { h: "N", num: true, val: (r) => r.n, cell: (r) => int(r.n) }, { h: "Days", num: true, val: (r) => r.n_dates, cell: (r) => int(r.n_dates) },
    { h: "Mean CAR", num: true, val: (r) => r.mean_car, cell: (r) => spct(r.mean_car) }, { h: "95% interval", num: true, cell: (r) => (isNum(r.ci_lo) ? `<span class="nowrap">${spct(r.ci_lo)} to ${spct(r.ci_hi)}</span>` : "–") },
    { h: "Median", num: true, val: (r) => r.median_car, cell: (r) => spct(r.median_car) }, { h: "BMP t", num: true, val: (r) => r.bmp_t, cell: (r) => fmt(r.bmp_t) }, { h: "KP t", num: true, val: (r) => r.kp_t, cell: (r) => fmt(r.kp_t) },
    { h: "KP p", num: true, val: (r) => r.kp_p, cell: (r) => fmt(r.kp_p, 3) }, { h: "Sign p", num: true, val: (r) => r.sign_p, cell: (r) => fmt(r.sign_p, 3) }, { h: "Rank p", num: true, val: (r) => r.rank_p, cell: (r) => fmt(r.rank_p, 3) },
    ...(withQ ? [{ h: "FDR q", num: true, val: (r) => r.q_value, cell: (r) => (r.group === "ALL" ? "n/a" : fmt(r.q_value, 3)) }, { h: "Reading", cell: (r) => (verdict(r) === "significant" ? `<strong>${verdict(r)}</strong>` : esc(verdict(r))) }] : [])];
  const cov = ((es.status || {}).prices || {}).symbols || {};
  const covText = Object.keys(cov).sort().map((s) => (cov[s].resolved ? `${esc(s)} (${int(cov[s].rows)} days)` : `${esc(s)} unresolved`)).join(", ");
  const regSections = !R ? "" : `
  <section class="band"><div class="row"><h2 class="label">Read this first</h2><div class="prose"><ul>${R.statements.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>
  <p class="byline">Run of ${esc(String(st.generated_at || "").slice(0, 16).replace("T", " "))} UTC on real daily adjusted closes${((st.prices || {}).providers || []).length ? " (" + esc(st.prices.providers.join(", ")) + ")" : ""}, ${esc((st.price_range || []).join(" to "))}. The analysis was fixed in writing before any price was fetched: <a href="${repo}${esc(pre.path)}">pre-registration</a> (commit <a href="https://github.com/EmmaZhao422/pharma-event-radar/commit/${esc(pre.commit)}"><code>${esc(pre.commit)}</code></a>). Longer reading: <a href="${repo}docs/eventstudy_results.md">first results</a>, <a href="${repo}data/derived/eventstudy_report.md">full tables of this run</a>.</p></div>
  <aside class="note"><ul><li><strong>Sample.</strong> ${int(flow.analysed)} subject observations analysed; ${int(flow.dropped_from_primary)} dropped from the primary sample (${int(flow.confounded)} with another story of the same firm within ±${esc(des.confound_days)} trading days, ${int(flow.date_ambiguous)} with an ambiguous date); primary sample ${int(flow.primary)}.</li><li><strong>Raw prices are not published.</strong> Only derived statistics are. Symbols: ${covText || "–"}. Novo Nordisk is measured on its NYSE ADR (NVO), Roche on its OTC ADR (RHHBY).</li><li>Types with fewer than ${esc(des.min_group_n)} events are not tested. q is the Benjamini–Hochberg adjustment across the event types of one table; only q below ${esc(des.q_level)} is called significant.</li></ul></aside></div></section>
  <section class="band"><div class="row"><h2 class="label">By event type<small>CAR [−1,+1], primary sample</small></h2><div class="wide"><p class="fig cap" style="margin-bottom:.6rem">Mean cumulative abnormal return of the subject company. The interval is a bootstrap that resamples whole calendar days. KP is the Kolari and Pynnönen adjustment of the BMP statistic for cross-correlation; its p-value is the one corrected for multiple testing.</p><div id="es-type"></div>
  <h3 style="margin:1.4rem 0 .4rem">Signed by the polarity assigned beforehand</h3><p class="fig cap" style="margin-bottom:.6rem">Each return multiplied by the polarity the rules gave the event before any price was seen; neutral events are left out. A positive mean says the rules predict direction.</p><div id="es-type-signed"></div>
  <h3 style="margin:1.4rem 0 .4rem">Secondary window, CAR [0,+5]</h3><div id="es-type-w2"></div></div></div></section>
  <section class="band"><div class="row"><h2 class="label">Largest moves<small>by |CAR [−1,+1]|, confounded events included</small></h2><div class="wide"><p class="fig cap" style="margin-bottom:.6rem">Single-event p-values are not adjusted for the number of events looked at; among ${int(flow.analysed)} events some large t values occur by chance. Flags say when another story of the same firm is close by.</p><div id="es-top"></div></div></div></section>
  <section class="band"><div class="row"><h2 class="label">Rival spillovers<small>pre-specified sets, CAR [−1,+1]</small></h2><div class="wide"><p class="fig cap" style="margin-bottom:.6rem">${R.spillovers.sets.map((s) => `<strong>${esc(s.id)}</strong> ${esc(s.label)}`).join("; ")}. "Signed" multiplies the rival's return by the subject's polarity: a negative mean reads as competitive, a positive mean as class-wide. ${int(flow.rival_contaminated)} of ${int(flow.rival_observations)} rival observations were dropped because the rival had its own event within ±${esc(des.confound_days)} days. Lilly's own announcements are largely missing from the sources, so S1 and S2 are not comparable with each other.</p><div id="es-spill"></div></div></div></section>
  <section class="band"><div class="row"><h2 class="label">Robustness</h2><div class="wide"><p class="fig cap" style="margin-bottom:.6rem">The primary table again under other choices: a one-factor market model (M2), market-adjusted returns (M3), confounded events included, and placebo dates ${esc((des.placebo_shifts || []).join(" and "))} trading days before each event, where nothing should show.</p><div id="es-robust"></div></div></div></section>
  <section class="band"><div class="row"><h2 class="label">Direction checks<small>named before the run</small></h2><div class="wide"><div id="es-sanity"></div><p class="fig cap" style="margin-top:.6rem">The reported directions are an AI author's recollection of public reporting. The returns are this study's estimates and were not compared with a published figure.</p></div></div></section>`;
  $("#app").innerHTML = `<header class="page-head"><h1>Event study</h1><p class="standfirst">How the subject company's share price moved around each event, measured as a cumulative abnormal return against a market model.</p></header>
  ${st.synthetic_prices ? `<section class="band"><div class="row"><h2 class="label">Read this first</h2><div class="callout"><h2>SYNTHETIC prices</h2><ul><li>This build uses generated demo prices. Every number on this page only demonstrates the mechanics and says nothing about a real company.</li></ul></div></div></section>` : ""}
  ${st.synthetic_prices ? "" : regSections}
  <section class="band"><div class="row"><h2 class="label">Selected event</h2><figure class="fig"><h3 id="es-title">Select an event in the table below</h3><p class="cap" id="es-cap"></p><div class="plot" id="eschart"></div><div class="legend"><span><i class="line"></i>cumulative abnormal return</span><span><i style="background:var(--band);width:1rem"></i>range expected with no event (±1.96σ√t)</span></div></figure>
  <aside class="note"><ul><li><strong>${int(st.n_subject)} subject observations,</strong> ${int(st.n_subject_unconfounded)} of them in the primary (unconfounded) sample, and ${int(st.n_rival)} rival observations. Prices ${esc((st.price_range || []).join(" to "))}.</li><li>Polarity is assigned before prices are looked at. Event dates and types are assigned automatically and are not human-verified. A return is a market reaction, not a verdict on the event, and nothing here is investment advice.</li></ul></aside></div></section>
  <section class="band"><div class="row"><h2 class="label">Events<small>subject company, window ${w0}</small></h2><div class="wide" id="es-table"></div></div></section>
  ${st.synthetic_prices && R ? `<section class="band"><div class="row"><h2 class="label">By event type<small>demo</small></h2><div class="wide" id="es-type"></div></div></section>` : ""}
  <section class="band"><div class="row"><h2 class="label">Method</h2>${method}</div></section>`;
  const draw = (k) => { const p = es.paths[k]; if (!p) return; $$("#es-table tr.sel").forEach((x) => x.classList.remove("sel")); const tr = $$("#es-table tr[data-k]").find((x) => x.dataset.k === k); if (tr) tr.classList.add("sel");
    const ev = D.byId[p.event_id] || { title: "" }, band = 1.96 * p.sigma;
    $("#es-title").textContent = `${p.symbol}: ${ev.title}`; $("#es-cap").textContent = `Day 0 is ${fdate(p.day0)}. Cumulative abnormal return from day ${p.days[0]}, in log-return terms.`;
    lineChart($("#eschart"), "es", p.days.map((d) => (d > 0 ? "+" : "") + d), [{ name: "cumulative abnormal return", values: p.car, fmt: (v) => pct(v, 2), tick: (v) => pct(v, 0) }], { name: "no-event range", lo: p.days.map((d, i) => -band * Math.sqrt(i + 1)), hi: p.days.map((d, i) => band * Math.sqrt(i + 1)) }, "Cumulative abnormal return", true, p.days.indexOf(0)); };
  table($("#es-table"), { pageSize: 25, rows, empty: "No subject-company observations.", rowAttr: (r) => `data-k="${esc(r.event_id + ":" + r.symbol)}"`, cols: [
    { h: "Date", val: (r) => r.event_date, cell: (r) => `<span class="nowrap">${fdate(r.event_date)}</span>` }, { h: "Ticker", val: (r) => r.symbol, cls: "name", cell: (r) => esc(r.symbol) },
    { h: "Event", val: (r) => r.title, cell: (r) => `<button class="btn link" type="button" data-k="${esc(r.event_id + ":" + r.symbol)}" style="text-align:left;padding:0">${esc(String(r.title).slice(0, 120))}</button><small>${esc(lab(r.event_type))}</small>` },
    { h: "Polarity", val: (r) => r.polarity, cell: (r) => polM(r.polarity) }, { h: "CAR", num: true, val: (r) => r.car, cell: (r) => spct(r.car, 1) }, { h: "t", num: true, val: (r) => r.t_stat, cell: (r) => fmt(r.t_stat) },
    { h: "p", num: true, val: (r) => r.p_value, cell: (r) => fmt(r.p_value, 3) }, { h: "Placebo p", num: true, val: (r) => r.placebo_p, cell: (r) => fmt(r.placebo_p, 3) }, { h: "Flags", cell: (r) => esc(String(r.flags || "").replace(/\|/g, ", ").replace(/_/g, " ")) }] });
  $("#es-table").addEventListener("click", (ev) => { const b = ev.target.closest("[data-k]"); if (b) { draw(b.dataset.k); if (ev.target.closest("button")) $("#es-title").scrollIntoView({ block: "center" }); } });
  if (R && $("#es-type")) table($("#es-type"), { rows: R.by_type.raw_primary, empty: "No groups.", cols: groupCols(true) });
  if (R && $("#es-type-signed")) {
    table($("#es-type-signed"), { rows: R.by_type.signed_primary, empty: "No groups.", cols: groupCols(true) });
    table($("#es-type-w2"), { rows: R.by_type.raw_secondary, empty: "No groups.", cols: groupCols(true) });
    table($("#es-top"), { rows: R.top_events, empty: "No events.", cols: [
      { h: "Date", val: (r) => r.event_date, cell: (r) => `<span class="nowrap">${fdate(r.event_date)}</span>` }, { h: "Ticker", val: (r) => r.symbol, cls: "name", cell: (r) => esc(r.symbol) },
      { h: "Event", cell: (r) => `${r.url ? `<a href="${esc(r.url)}" rel="noopener">${esc(String(r.title).slice(0, 130))}</a>` : esc(String(r.title).slice(0, 130))}<small>${esc(lab(r.event_type))}</small>` },
      { h: "Polarity", val: (r) => r.polarity, cell: (r) => polM(r.polarity) }, { h: "CAR", num: true, val: (r) => r.car, cell: (r) => spct(r.car) }, { h: "t", num: true, val: (r) => r.t_stat, cell: (r) => fmt(r.t_stat) },
      { h: "p", num: true, val: (r) => r.p_value, cell: (r) => fmt(r.p_value, 3) }, { h: "Placebo p", num: true, val: (r) => r.placebo_p, cell: (r) => fmt(r.placebo_p, 3) }, { h: "Flags", cell: (r) => esc((r.flags || []).join(", ").replace(/_/g, " ")) || "–" }] });
    table($("#es-spill"), { rows: R.spillovers.rows, empty: "No pre-specified set has observations.", cols: groupCols(true) });
    const tag = (rows2, name) => (rows2 || []).map((r) => ({ ...r, variant: name }));
    const rb = R.robustness, robust = [...tag(R.by_type.raw_primary, "Primary (M1)"), ...tag(rb.M2, "M2: one-factor market model"), ...tag(rb.M3, "M3: market-adjusted"), ...tag(rb.including_confounded, "Confounded included (M1)"), ...Object.keys(rb.placebo || {}).flatMap((k) => tag(rb.placebo[k], `Placebo, ${k} days earlier`))].filter((r) => r.group === "ALL" || r.inferential);
    table($("#es-robust"), { rows: robust, empty: "No rows.", cols: [{ h: "Variant", val: (r) => r.variant, cls: "name", cell: (r) => esc(r.variant) }, ...groupCols(false)] });
    $("#es-sanity").innerHTML = `<div class="table-wrap"><table><thead><tr><th scope="col">Event</th><th scope="col">Reported direction</th><th scope="col" class="num">CAR [−1,+1]</th><th scope="col" class="num">Day-0 abnormal return</th><th scope="col">Agrees</th><th scope="col">Label and flags</th></tr></thead><tbody>${R.sanity_checks.map((c) => `<tr><td>${c.url ? `<a href="${esc(c.url)}" rel="noopener">${esc(c.label)}</a>` : esc(c.label)}<small>${fdate(c.event_date)}, ${esc(c.symbol)}</small></td><td>${esc(c.expected)}</td><td class="num">${c.found ? spct(c.car) : "not in the sample"}</td><td class="num">${c.found ? spct(c.ar_day0) : "–"}</td><td>${c.found ? (c.agrees ? "yes" : "<strong>no</strong>") : "–"}</td><td>${c.found ? esc(lab(c.event_type) + ", polarity " + (c.polarity > 0 ? "+1" : c.polarity) + ((c.flags || []).length ? ", " + c.flags.join(", ").replace(/_/g, " ") : "")) : "–"}</td></tr>`).join("")}</tbody></table></div>`;
    fitTables();
  }
  if (rows.length) draw(rows[0].event_id + ":" + rows[0].symbol);
}

/* ------------------------------------------------------------------ brief, sources, quality */
function pageBrief() {
  const b = D.brief || {}, items = b.items || [];
  $("#app").innerHTML = `<header class="page-head"><p class="dateline">${esc(b.market || D.meta.market.name)}${b.week_end ? `, week of ${esc(span(b.week_start, b.week_end))}` : ""}</p><h1>Weekly brief</h1><p class="standfirst">${esc(b.summary || "")}</p>${b.summary_source === "llm" ? '<p class="dateline" style="margin-top:.5rem">The summary paragraph was drafted by a language model from the items below.</p>' : ""}</header>
  <section class="band"><div class="row"><h2 class="label">Top stories<small>ranked by importance</small></h2>
  <div style="border-top:2px solid var(--ink)">${items.map((it, i) => { const e = D.byId[it.event_id]; return `<article class="brief-item"><span class="rank" aria-hidden="true">${i + 1}</span><h3>${esc(it.title)}</h3>
   <p class="byline"><time datetime="${esc(it.date)}">${fdate(it.date)}</time>${typeChip(it.type)}${imp(it.importance)}</p>${e && (e.polarity || []).length ? `<div class="chips" style="margin-top:.4rem">${polHtml(e)}</div>` : ""}
   <dl><div><dt>What changed</dt><dd>${esc(it.what_changed)}</dd></div><div><dt>So what</dt><dd>${esc(it.so_what)}</dd></div><div><dt>Confidence</dt><dd>${esc(cap(it.confidence))}</dd></div>
   <div><dt>Sources</dt><dd class="sans" style="font-family:var(--sans);font-stretch:90%;font-size:.95rem">${(it.sources || []).map((s) => `<a href="${safeUrl(s.url)}" rel="noopener" target="_blank">${esc(s.publisher)}</a>`).join(", ")}</dd></div></dl></article>`; }).join("") || `<div class="empty" style="margin-top:1rem"><h3>No stories this week</h3><p>No in-market event was recorded between the two dates above.</p></div>`}</div>
  <aside class="note"><ul><li><strong>${esc((b.disclaimer || D.meta.disclaimer).split(". ")[0])}.</strong> ${esc((b.disclaimer || D.meta.disclaimer).split(". ").slice(1).join(". "))}</li><li>"So what" is a rule-generated reading of who an event helps or hurts. It is not analysis and not advice.</li><li>Also available as <a href="brief/latest.md">Markdown</a> and <a href="brief/latest.html">plain HTML</a>.</li></ul></aside></div></section>
  <section class="band"><div class="row"><h2 class="label">Safety signals</h2><div class="prose"><p>${esc(b.signals_note || "")}</p><p class="byline"><a href="#signals">Open the signal table</a></p></div></div></section>
  <section class="band"><div class="row"><h2 class="label">Market reaction</h2><div class="prose"><p>${esc(b.eventstudy_note || "")}</p><p class="byline"><a href="#eventstudy">Open the event study</a></p></div></div></section>`;
}
function pageSources() {
  const rows = D.sources.sources, n = { ok: 0, failed: 0, skipped: 0, off: 0, never: 0 };
  rows.forEach((s) => n[srcState(s)]++);
  const blocked = rows.filter((s) => s.status === "blocked").length, untested = rows.filter((s) => s.status === "untested-live").length;
  $("#app").innerHTML = `<header class="page-head"><h1>Sources</h1><p class="standfirst">${rows.length} sources, in order of authority. The result column is the last ingest; the adapter column says how the adapter itself was verified when it was written.</p></header>
  <section class="band"><div class="row flat"><h2 class="label">Source health<small>as of ${fstamp(D.sources.generated_at)}</small></h2>
  <div><p class="dateline" style="margin-bottom:.7rem"><strong>${n.ok} ran clean, ${n.failed} failed, ${n.skipped + n.off + n.never} not run.</strong> ${blocked} adapters are marked blocked and ${untested} have not been tested live.</p><div id="src-table"></div>
  <p class="note" style="margin-top:.7rem"><strong>A failed, blocked or disabled source is a coverage gap.</strong> The stream cannot show what these sources would have carried, and the gap is not random: it depends on which hosts allow automated access. The client honours robots.txt and has no bypass.</p></div></div></section>`;
  table($("#src-table"), { cls: "stack", rows, cols: [
    { h: "Source", l: false, w: "17rem", cls: "name", cell: (s) => `<a href="${safeUrl(s.docs_url || s.homepage)}" rel="noopener" target="_blank">${esc(s.name)}</a><small>${esc(s.id)}, ${esc(s.kind)}</small>` },
    { h: "Tier", cell: (s) => esc(cap(tier(s.tier_label))) },
    { h: "Last ingest", cls: "nowrap", cell: (s) => stMark(srcState(s)) },
    { h: "Last success", cell: (s) => `<span class="nowrap">${fstamp((s.health || {}).last_success_at)}</span>` },
    { h: "New", num: true, cell: (s) => (isNum((s.health || {}).records_new) ? int(s.health.records_new) : "–") },
    { h: "Events", num: true, cell: (s) => int(s.n_events) },
    { h: "Adapter", cls: "nowrap", cell: (s) => `<span class="${s.status === "blocked" ? "miss" : ""}">${esc(cap(lab(s.status.replace(/-/g, " "))))}</span>` },
    { h: "Detail", cls: "any", cell: (s) => { const h = s.health || {}; const why = h.error || h.skipped_reason || s.status_note || ""; return `${why ? esc(why) : ""}<small>${emph(s.license_note || "")}</small>${s.backfill_note ? `<small>Backfill: ${emph(s.backfill_note)}</small>` : ""}`; } }] });
}
function pageQuality() {
  const q = D.quality, c = q.classifier, g = q.gold, d = q.dedup;
  const ev = [];
  if (g) {
    const notes = g.notes || [], pick = (re) => notes.filter((t) => re.test(t)).join(" ");
    ev.push([fmt(g.accuracy, 2), `Accuracy of the event-type label on the ${g.n}-item gold set`, pick(/accuracy|interval/i) || notes[0] || "A development-set figure."]);
    ev.push([fmt(g.kappa, 2), "Cohen's kappa between the pipeline and the gold labels", pick(/kappa as agreement/i) || "Agreement between two automated labelers until a person relabels the gold set."]);
    ev.push([fmt(g.macro_f1, 2), "Macro-F1 across event types on the gold set", "Classes with one or two examples swing this figure; see the per-item table below."]);
    if (g.polarity_agreement && g.polarity_agreement.n) ev.push([pct(g.polarity_agreement.accuracy, 0), `Subject-polarity agreement (${g.polarity_agreement.n} items)`, "Polarity is the weakest label. It is a prior reading, not a measure of surprise."]);
  }
  if (c && c.cv) ev.push([fmt(c.cv.macro_f1, 2), `Text model, cross-validated macro-F1 (${int(c.cv.n)} weakly labeled items)`, (c.cv.notes || []).join(". ") + "."]);
  if (d && d.gold_pairs) ev.push([fmt(d.gold_pairs.f1, 2), `Deduplication F1 on ${d.gold_pairs.n_pairs} labeled pairs (precision ${fmt(d.gold_pairs.precision, 2)}, recall ${fmt(d.gold_pairs.recall, 2)})`, cap(d.gold_pairs.note || "") + "."]);
  let h = `<header class="page-head"><h1>Quality</h1><p class="standfirst">What has been measured about the labels on this site, and how far each figure can be trusted.</p></header>
  <section class="band"><div class="row"><h2 class="label">Read this first</h2><div class="callout"><h2>These are development-set numbers</h2><ul>${g && (g.notes || []).some((t) => /development set|held-out/i.test(t)) ? "" : "<li>The gold set was labeled by an AI model and was then used to revise the rules, so each figure is an upper bound on what a held-out, human-labeled test would show.</li>"}${g ? (g.notes || []).map((n) => `<li>${esc(n)}</li>`).join("") : ""}</ul></div>
  <aside class="note"><ul><li>The first version of the code was written by an AI model in one day and has not been reviewed line by line by a person. The repository README lists what still needs a human check.</li></ul></aside></div></section>`;
  if (ev.length) h += `<section class="band"><div class="row"><h2 class="label">Evidence</h2><div class="wide"><table class="evidence"><thead><tr><th scope="col">Figure</th><th scope="col">What it counts</th><th scope="col">How to read it</th></tr></thead><tbody>${ev.map((r) => `<tr><th scope="row">${esc(r[0])}</th><td>${esc(r[1])}</td><td>${esc(r[2])}</td></tr>`).join("")}</tbody></table></div></div></section>`;
  const ho = q.heldout;
  h += `<section class="band"><div class="row"><h2 class="label">Held-out test</h2>${ho ? `<div class="prose"><p>${esc(ho.summary || cap(ho.status || ""))}</p>${ho.overall ? `<dl class="facts" style="margin-top:.8rem"><div><dt>Items scored</dt><dd>${int(ho.overall.n)} of ${int(ho.n_sheet)} drawn</dd></div><div><dt>Accuracy</dt><dd>${fmt(ho.overall.accuracy)}${ho.overall.accuracy_ci95 ? `, 95% interval ${fmt(ho.overall.accuracy_ci95[0])} to ${fmt(ho.overall.accuracy_ci95[1])}` : ""}</dd></div><div><dt>Cohen's kappa</dt><dd>${fmt(ho.overall.kappa)}${ho.overall.kappa_ci95 ? `, 95% interval ${fmt(ho.overall.kappa_ci95[0])} to ${fmt(ho.overall.kappa_ci95[1])}` : ""}</dd></div><div><dt>Status</dt><dd>${esc(cap(ho.status || ""))}</dd></div>${ho.classifier_fingerprint && ho.classifier_fingerprint.unchanged === false ? "<div><dt>Protocol</dt><dd>The classifier changed after the sample was drawn; read these figures as a deviation from the protocol.</dd></div>" : ""}</dl>` : ""}</div>` : `<div class="empty"><h3>No held-out sample has been scored</h3><p>Until a frozen random sample is labeled by a person and scored, every figure on this page is a development-set figure.</p></div>`}</div></section>`;
  if (c) {
    const sorted = (o) => Object.entries(o || {}).sort((a, b) => b[1] - a[1]);
    h += `<section class="band"><div class="row"><h2 class="label">Labels in the stream<small>${int(c.n_events)} items</small></h2><div class="wide two-col">
      <figure class="fig"><h3>Items by event type</h3><p class="cap">Registrations and literature dominate because those sources are backfilled.</p><div style="margin-top:.6rem">${bars(sorted(c.by_type), { h: "Event type", n: c.n_events })}</div></figure>
      <figure class="fig"><h3>How the type was decided</h3><p class="cap">"Structured" means the type follows from the source itself, such as a recall feed. "None" means no rule or model was confident.</p><div style="margin-top:.6rem">${bars(sorted(c.by_method), { h: "Method", n: c.n_events })}</div>
      <p class="cap" style="margin-top:.9rem">${c.model_fitted ? `Text model trained on ${int(c.n_train)} weakly labeled items${c.model_calibrated ? ", calibrated" : ", not calibrated"}. Classes too small to learn: ${esc((c.model_skipped_classes || []).map(lab).join(", ") || "none")}.` : "Not enough weakly labeled data to train the text model in this build."}${c.cv ? ` Cross-validation on weak labels: accuracy ${fmt(c.cv.accuracy, 3)}, Brier ${fmt(c.cv.brier, 3)}, expected calibration error ${fmt(c.cv.ece, 3)}.` : ""}</p></figure></div></div></section>
    <section class="band"><div class="row"><h2 class="label">Labeling rules<small>${Object.keys(c.lf_coverage || {}).length} functions</small></h2><div id="lf"></div><aside class="note"><ul><li>Coverage is the share of items a rule fires on. Accuracy is estimated by the label model from agreement between rules, not measured against human labels.</li></ul></aside></div></section>`;
    if (c.cv && (c.cv.reliability || []).length) h += `<section class="band"><div class="row"><h2 class="label">Calibration<small>text model, out of fold</small></h2><div class="table-wrap"><table><thead><tr><th scope="col">Confidence bin</th><th scope="col" class="num">Items</th><th scope="col" class="num">Mean confidence</th><th scope="col" class="num">Accuracy against weak labels</th></tr></thead><tbody>${c.cv.reliability.map((r) => `<tr><td>${fmt(r.bin_lo, 1)} to ${fmt(r.bin_hi, 1)}</td><td class="num">${int(r.n)}</td><td class="num">${fmt(r.mean_confidence)}</td><td class="num">${fmt(r.accuracy)}</td></tr>`).join("")}</tbody></table></div><aside class="note"><ul><li>A calibrated model has accuracy close to mean confidence in every row. The labels here are weak labels, so this checks agreement with the rules, not truth.</li></ul></aside></div></section>`;
  }
  if (g) h += `<section class="band"><div class="row"><h2 class="label">Gold items<small>${g.n} items, ${(g.rows || []).filter((r) => r.gold !== r.predicted).length} disagreements</small></h2><div class="wide"><form class="filters" onsubmit="return false"><label class="check"><input type="checkbox" id="g-miss"> Only disagreements</label></form><div id="gold" style="margin-top:.6rem"></div></div></div></section>`;
  if (d) h += `<section class="band"><div class="row"><h2 class="label">Deduplication</h2><div class="prose"><p>${int(d.n_events)} items were grouped into ${int(d.n_clusters)} stories. ${int(d.n_multi_member)} stories have more than one source, and the largest has ${int(d.largest)} items.</p></div></div></section>`;
  $("#app").innerHTML = h;
  if (c && $("#lf")) table($("#lf"), { sort: 1, dir: -1, rows: Object.keys(c.lf_coverage || {}).map((k) => ({ k, cov: c.lf_coverage[k], acc: (c.lf_accuracy_est || {})[k] })), cols: [
    { h: "Rule", val: (r) => r.k, cls: "name", cell: (r) => esc(r.k) }, { h: "Coverage", num: true, val: (r) => r.cov, cell: (r) => pct(r.cov) }, { h: "Estimated accuracy", num: true, val: (r) => r.acc, cell: (r) => fmt(r.acc) }] });
  if (g && $("#gold")) {
    const tb = table($("#gold"), { cls: "stack", rows: g.rows || [], cols: [
      { h: "Gold item", l: false, cell: (r) => esc(r.title) }, { h: "Gold label", val: (r) => r.gold, cell: (r) => esc(lab(r.gold)) },
      { h: "Predicted", val: (r) => r.predicted, cell: (r) => (r.gold === r.predicted ? esc(lab(r.predicted)) : `<span class="miss">✕ ${esc(lab(r.predicted))}</span>`) }, { h: "Decided by", val: (r) => r.method, cell: (r) => esc(r.method) }] });
    $("#g-miss").addEventListener("change", (e) => tb.set((g.rows || []).filter((r) => !e.target.checked || r.gold !== r.predicted)));
  }
}
load().catch((e) => { $("#app").innerHTML = `<div class="empty" style="margin-block:2rem"><h3>Could not load the data files</h3><p>${esc(e.message)}. Serve this folder over HTTP, for example <code>python -m http.server -d site/dist</code>.</p></div>`; });
