/* NG-ONT explorer. Vanilla JS, no build step.
   Content comes from data.js (window.NGONT_DATA) and files.js (window.NGONT_FILES).
   Sections:
     1  helpers, acronym popovers, code blocks
     2  state, routing
     3  map geometry and edge routing
     4  map rendering, zoom and pan
     5  walkthrough engine and token animation
     6  player, inspector, mobile transit line and sheet
     7  views: upgrades, formats, anatomy, repo, glossary
     8  command palette, keyboard, export hook, init
*/
(function () {
"use strict";

const D = window.NGONT_DATA;
const FILES = window.NGONT_FILES || {};
const COMP = Object.fromEntries(D.components.map(c => [c.id, c]));
const TIER = Object.fromEntries(D.tiers.map(t => [t.k, t]));
const SHORT = { sop: "SOP file", db: "Columns", wiki: "Wiki", codes: "Codes", sheet: "Sheet", code: "Code", drift: "Changes", tune: "Tuning" };
const TRACKS = ["sop", "db", "wiki", "codes", "sheet", "code", "drift", "tune"].filter(k => D.tracks[k]);
const TRACK_UI = {
  sop:  { letter: "A", cls: "la", color: "#F2B705", on: "#0c0c0d" },
  db:   { letter: "B", cls: "lb", color: "#1F4FB8", on: "#ffffff" },
  tune: { letter: "C", cls: "lc", color: "#8A2F3B", on: "#ffffff" },
  code: { letter: "G", cls: "lg", color: "#A8327D", on: "#ffffff" },
  drift:{ letter: "H", cls: "lh", color: "#4B5563", on: "#ffffff" },
  wiki: { letter: "D", cls: "ld", color: "#1F7A6B", on: "#ffffff" },
  codes:{ letter: "E", cls: "le", color: "#6A4FA3", on: "#ffffff" },
  sheet:{ letter: "F", cls: "lf", color: "#C0561B", on: "#ffffff" }
};
const VIEWS = [["home", "Overview"], ["map", "Architecture"], ["upgrades", "Design choices"], ["formats", "Parsers by format"],
               ["anatomy", "Anatomy of a fact"], ["repo", "Project repo"], ["glossary", "Glossary"]];
const VIEW_IDS = VIEWS.map(v => v[0]);
const STEP_MS = 6500;
const GITHUB = "https://github.com/chandan84/ng-ont";

/* ============================================================
   1  Helpers
   ============================================================ */
const $ = (s, r) => (r || document).querySelector(s);
const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const pad2 = n => String(n).padStart(2, "0");
const reduced = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const mobileMQ = window.matchMedia("(max-width: 1099.98px)");
const isMobile = () => mobileMQ.matches;
const finePointer = () => window.matchMedia("(hover: hover) and (pointer: fine)").matches;
const trackName = k => D.tracks[k].name;
const trackLetter = k => TRACK_UI[k].letter;
const tracksOf = id => TRACKS.filter(k => D.tracks[k].steps.some(s => s[0] === id));
const catOfTier = k => {
  const cs = D.components.filter(c => c.t === k).map(c => c.cat);
  return cs.sort((a, b) => cs.filter(x => x === b).length - cs.filter(x => x === a).length)[0] || "pipe";
};
const CAT_NAME = { src: "Source and infrastructure", pipe: "Automated pipeline", gov: "Review and governed output" };

/* ---- acronyms ---- */
const AC = D.acronyms;
const acKeys = Object.keys(AC).filter(k => AC[k][1]).sort((a, b) => b.length - a.length);
const AC_RE = new RegExp("(?<![A-Za-z0-9_-])(" + acKeys.map(k => k.replace(/[.*+?^${}()|[\]\\\-]/g, "\\$&")).join("|") + ")(s?)(?![A-Za-z0-9_-])", "g");
/* Escape first, then wrap the first occurrence of each acronym in a dotted-underline button. */
function A(text) {
  const seen = new Set();
  return esc(text).replace(AC_RE, (m, k, pl) => {
    if (seen.has(k)) return m;
    seen.add(k);
    return '<button type="button" class="ab" data-ac="' + esc(k) + '" aria-expanded="false">' + esc(k) + "</button>" + pl;
  });
}

const pop = $("#pop");
let popFor = null, popTimer = 0, popHide = 0;
function showPop(btn) {
  const k = btn.dataset.ac, e = AC[k];
  if (!e) return;
  if (popFor && popFor !== btn) popFor.setAttribute("aria-expanded", "false");
  popFor = btn;
  btn.setAttribute("aria-expanded", "true");
  pop.innerHTML = '<div class="p-h"><b>' + esc(k) + "</b><span>" + esc(e[0]) + "</span></div><p>" + esc(e[1]) + "</p>" +
    (e[2] ? '<div class="p-in"><span class="micro">In this design</span>' + esc(e[2]) + "</div>" : "") +
    '<button type="button" class="link" data-gl="' + esc(k) + '">Open in glossary ↗</button>';
  pop.hidden = false;
  const r = btn.getBoundingClientRect(), pw = pop.offsetWidth, ph = pop.offsetHeight;
  let x = clamp(r.left, 8, window.innerWidth - pw - 8);
  let y = r.bottom + 8;
  if (y + ph > window.innerHeight - 8) y = Math.max(8, r.top - ph - 8);
  pop.style.left = x + "px"; pop.style.top = y + "px";
}
function hidePop() {
  pop.hidden = true;
  if (popFor) popFor.setAttribute("aria-expanded", "false");
  popFor = null;
}

/* ---- code ---- */
const LANG = { none: null, docker: "docker", makefile: "makefile", sparql: "sparql", turtle: "turtle" };
function hl(code, lang) {
  const L = lang in LANG ? LANG[lang] : lang;
  const P = window.Prism;
  if (L && P && P.languages[L]) { try { return P.highlight(code, P.languages[L], L); } catch (e) { /* fall through */ } }
  return esc(code);
}
const COPY = {}; let copyN = 0;
function copyBtn(text, label) {
  const id = "c" + (++copyN); COPY[id] = text;
  return '<button type="button" class="btn sm ghost" data-copy="' + id + '">' + (label || "Copy") + "</button>";
}
function codeBlock(code, lang, o) {
  o = o || {};
  const n = code.split("\n").length;
  const nums = o.lines ? '<pre class="ln" aria-hidden="true">' + Array.from({ length: n }, (_, i) => i + 1).join("\n") + "</pre>" : "";
  return '<div class="cb"><div class="cb-bar"><span class="l">' + esc(o.label || (lang === "none" ? "text" : lang)) + '</span><span class="sp"></span>' +
    (o.extra || "") + copyBtn(code) + '</div><div class="cb-body">' + nums +
    '<pre class="code"><code>' + hl(code, lang) + "</code></pre></div></div>";
}
async function doCopy(btn) {
  const text = COPY[btn.dataset.copy] || "";
  let ok = false;
  try { await navigator.clipboard.writeText(text); ok = true; }
  catch (e) {
    try {
      const ta = document.createElement("textarea");
      ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
      document.body.appendChild(ta); ta.select(); ok = document.execCommand("copy"); ta.remove();
    } catch (e2) { ok = false; }
  }
  toast(ok ? "Copied to clipboard" : "Copy is not available here; select the text instead");
}
let toastT = 0;
function toast(msg) {
  const t = $("#toast"); t.textContent = msg; t.classList.add("on");
  clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove("on"), 1800);
}

/* small markup helpers */
const tagChip = c => c.tag ? '<span class="tagc ' + c.tag + '">' + c.tag + "</span>" : "";
const compChip = (id, extra) => COMP[id] ? '<button type="button" class="chip" data-comp="' + id + '">' + esc(COMP[id].n) + (extra || "") + ' <span class="arr">↗</span></button>' : "";
const pip = k => '<span class="pip ' + TRACK_UI[k].cls + '" title="Line ' + trackLetter(k) + ": " + esc(trackName(k)) + '">' + trackLetter(k) + "</span>";
const fileChip = f => '<button type="button" class="chip mono" data-file="' + esc(f) + '">' + esc(f) + "</button>";
const upstreamRepos = () => {
  const m = new Map();
  D.components.forEach(c => { if (c.up) { if (!m.has(c.up.repo)) m.set(c.up.repo, { ...c.up, comps: [] }); m.get(c.up.repo).comps.push(c.id); } });
  return Array.from(m.values());
};

/* ============================================================
   2  State and routing
   ============================================================ */
const S = {
  view: "map", sel: null, selBy: null, tab: "overview", codeFile: null,
  track: null, step: 0, playing: false,
  repoFile: FILES["README.md"] ? "README.md" : Object.keys(FILES)[0], repoClosed: new Set(),
  glossQ: "", glossGroup: "All", glossFocus: null, upArea: "All",
  an: { stage: 0, playing: false, sc: 0 },
  tx: { mode: "all", unit: 0, sel: null },
  upSort: { col: "", dir: 0 },
  fm: "release",
  zoom: { k: 1, x: 0, y: 0, user: false }, sheet: false
};

/* scroll an element into view inside the active page without moving the fixed desktop frame */
function scrollToEl(el, where) {
  if (!el) return;
  const page = el.closest(".page");
  if (isMobile() || !page) { el.scrollIntoView({ block: where || "center", behavior: reduced() ? "auto" : "smooth" }); return; }
  const pr = page.getBoundingClientRect(), er = el.getBoundingClientRect();
  const top = page.scrollTop + er.top - pr.top - (where === "start" ? 16 : (pr.height - er.height) / 2);
  page.scrollTo({ top: Math.max(0, top), behavior: reduced() ? "auto" : "smooth" });
}
function setHash(name) { try { history.replaceState(null, "", "#" + name); } catch (e) { /* sandboxed */ } }

function go(view, o) {
  o = o || {};
  const swap = () => $$(".view").forEach(v => v.classList.toggle("on", v.id === "view-" + view));
  // Cinematic cross-fade between views where the View Transitions API exists
  if (S.view !== view && document.startViewTransition && !reduced()) document.startViewTransition(swap); else swap();
  S.view = view;
  $$("#tabs button").forEach(b => b.setAttribute("aria-selected", String(b.dataset.view === view)));
  if (view !== "map") { pause(); closeSheet(); }
  if (view !== "anatomy") stopAnatomy();
  document.body.classList.toggle("is-map", view === "map");
  if (view === "home") renderHome();
  if (view === "upgrades") renderUpgrades();
  if (view === "formats") renderFormats();
  if (view === "anatomy") renderAnatomy();
  if (view === "repo") renderRepo();
  if (view === "glossary") renderGlossary();
  if (view === "map") { requestAnimationFrame(() => { if (!S.zoom.user) fitMap(); }); updatePlayerVar(); }
  if (o.hash !== false) setHash(o.hashName || view);
  if (!o.keepScroll) { const v = $("#view-" + view); if (v) v.scrollTop = 0; window.scrollTo(0, 0); }
}
function fromHash() {
  const h = decodeURIComponent((location.hash || "").slice(1));
  if (VIEW_IDS.includes(h)) go(h, { hash: false });
  else if (COMP[h]) { go("map", { hash: false }); selectComp(h, "user", { noHash: true, noSheet: true }); }
  else go("home", { hash: false });
}

/* ============================================================
   3  Map geometry and edge routing
   ============================================================ */
const G = { CW: 206, LEFT: 12, H: 30, P: 43, TOP0: 78, BOT0: 456, CORR_TOP: 48, CORR_BOT: 660,
            W: 1092, HT: 676, ZT: [6, 320], ZB: [380, 670], CHAN: 350, MARGIN: 24, STEP: 7 };
/* id -> [screen column, row]. Top band flows left to right (tiers 1-4), bottom band right to left (tiers 5-8). */
const LAYOUT = {
  "code-sets": [0, 0], "sop-files": [0, 1], "wiki": [0, 2], "code-repo": [0, 3], "databases": [0, 4],
  "approval": [1, 1], "n8n": [1, 2], "secrets": [1, 3],
  "docling": [2, 0], "tables": [2, 1], "code-tree": [2, 2], "schemacrawler": [2, 4], "ontop": [2, 5],
  "linkml": [3, 1], "code-lift": [3, 2], "cache": [3, 3], "litellm": [3, 4],
  "gepa": [4, 1], "langextract": [4, 2], "align": [4, 3],
  "shacl": [4, 0], "eval": [4, 1], "drift": [4, 3],
  "draft": [3, 2], "reviewers": [3, 3],
  "release": [2, 1], "bucket": [2, 2], "git": [2, 3], "fuseki": [2, 4],
  "gaps": [1, 0], "lineage": [1, 1], "rules": [1, 2], "unity": [1, 3],
  "agents": [0, 3], "search": [0, 4]
};
const TIER_COLS = { 1: [0, 0], 2: [1, 1], 3: [2, 2], 4: [3, 4], 5: [4, 4], 6: [3, 3], 7: [2, 2], 8: [0, 1] };
const bandOf = t => (t <= 4 ? "top" : "bot");
let POS = {}, EDGES = [], SEGS = {}, MEASURE_FONT = '600 13px Inter, system-ui, sans-serif', ST_W = 150;

function computePositions() {
  const ctx = document.createElement("canvas").getContext("2d");
  ctx.font = MEASURE_FONT;
  POS = {};
  const used = {};
  D.components.forEach(c => {
    let lay = LAYOUT[c.id];
    if (!lay) { // fallback for components added later: stack at the end of the tier's first column
      const band = bandOf(c.t), col = TIER_COLS[c.t][0];
      const key = band + col; used[key] = (used[key] || 5) + 1;
      lay = [col, used[key]];
    }
    const band = bandOf(c.t), dir = band === "top" ? 1 : -1;
    const w = ST_W, tw = ctx.measureText(c.n).width, fs = Math.max(10.5, Math.min(13, 13 * (w - 30) / tw));
    POS[c.id] = { id: c.id, c: lay[0], r: lay[1], band, dir, w, fs,
      x: G.LEFT + lay[0] * G.CW + G.CW / 2, y: (band === "top" ? G.TOP0 : G.BOT0) + lay[1] * G.P };
  });
}
const gapX = g => g >= 4 ? G.LEFT + G.CW * 5 + G.MARGIN : G.LEFT + G.CW * (g + 1);

/* Lane registry: edges that share a key share a lane inside a gap, so fans read as one bus. */
function makeLanes(registry) {
  return {
    x(g, key) {
      const list = registry[g] || (registry[g] = []);
      if (!list.includes(key)) list.push(key);
      return gapX(g) + (list.indexOf(key) - (list.length - 1) / 2) * G.STEP;
    },
    y(key) {
      const list = registry.chan || (registry.chan = []);
      if (!list.includes(key)) list.push(key);
      return G.CHAN + (list.indexOf(key) - (list.length - 1) / 2) * G.STEP;
    }
  };
}
function tidy(pts) {
  const out = [];
  pts.forEach(p => { const l = out[out.length - 1]; if (!l || Math.abs(l[0] - p[0]) > .1 || Math.abs(l[1] - p[1]) > .1) out.push([+p[0].toFixed(1), +p[1].toFixed(1)]); });
  for (let i = out.length - 2; i > 0; i--) {
    const a = out[i - 1], b = out[i], c = out[i + 1];
    if ((a[0] === b[0] && b[0] === c[0]) || (a[1] === b[1] && b[1] === c[1])) out.splice(i, 1);
  }
  return out;
}
function passFree(s, t) {
  const lo = Math.min(s.c, t.c) + 1, hi = Math.max(s.c, t.c) - 1;
  return !Object.values(POS).some(p => p.band === s.band && p.c >= lo && p.c <= hi && Math.abs(p.y - s.y) < G.P * .8);
}
function routeEdge(e, L, inCount) {
  const s = POS[e[0]], t = POS[e[1]];
  if (!s || !t) return null;
  const fb = e[2] === "fb", H = G.H;
  const out = [s.x + s.dir * s.w / 2, s.y], inn = [t.x - t.dir * t.w / 2, t.y];
  const tKey = inCount[t.id] >= 2 ? "T" + t.id : "S" + s.id;
  if (fb) { // feedback: bottom band back up to the top band, via the right-hand margin
    const rs = [s.x + s.w / 2, s.y], rt = [t.x + t.w / 2, t.y], fx = L.x(4, "FB");
    if (s.c === 4) return tidy([rs, [fx, s.y], [fx, t.y], rt]);
    const gx = L.x(s.c, "FB" + s.id), cy = L.y("FB" + s.id);
    return tidy([rs, [gx, s.y], [gx, cy], [fx, cy], [fx, t.y], rt]);
  }
  if (s.band === t.band) {
    if (s.c === t.c) { const sg = Math.sign(t.y - s.y); return tidy([[s.x, s.y + sg * H / 2], [t.x, t.y - sg * H / 2]]); }
    if ((t.c - s.c) * s.dir > 0) {
      const gt = s.dir > 0 ? t.c - 1 : t.c, gs = s.dir > 0 ? s.c : s.c - 1;
      if (Math.abs(t.c - s.c) === 1 || passFree(s, t)) { const lx = L.x(gt, tKey); return tidy([out, [lx, s.y], [lx, t.y], inn]); }
      const cy = s.band === "top" ? G.CORR_TOP : G.CORR_BOT;
      const ls = L.x(gs, "S" + s.id), lt = L.x(gt, tKey);
      return tidy([out, [ls, s.y], [ls, cy], [lt, cy], [lt, t.y], inn]);
    }
    return tidy([out, inn]);
  }
  // cross band, top to bottom: down through a gap, along the channel, then the right margin into the target
  const mx = L.x(4, "T" + t.id);
  if (s.c === 4) return tidy([out, [mx, s.y], [mx, t.y], inn]);
  const sx = L.x(s.c, "S" + s.id), cy = L.y("S" + s.id);
  return tidy([out, [sx, s.y], [sx, cy], [mx, cy], [mx, t.y], inn]);
}
function roundedPath(pts, r) {
  r = r || 8;
  const f = n => +n.toFixed(1);
  let d = "M" + f(pts[0][0]) + " " + f(pts[0][1]);
  for (let i = 1; i < pts.length - 1; i++) {
    const p0 = pts[i - 1], p1 = pts[i], p2 = pts[i + 1];
    const l1 = Math.hypot(p1[0] - p0[0], p1[1] - p0[1]), l2 = Math.hypot(p2[0] - p1[0], p2[1] - p1[1]);
    const rr = Math.min(r, l1 / 2, l2 / 2);
    const a = [p1[0] + (p0[0] - p1[0]) * rr / l1, p1[1] + (p0[1] - p1[1]) * rr / l1];
    const b = [p1[0] + (p2[0] - p1[0]) * rr / l2, p1[1] + (p2[1] - p1[1]) * rr / l2];
    d += " L" + f(a[0]) + " " + f(a[1]) + " Q" + f(p1[0]) + " " + f(p1[1]) + " " + f(b[0]) + " " + f(b[1]);
  }
  const l = pts[pts.length - 1];
  return d + " L" + f(l[0]) + " " + f(l[1]);
}
function computeEdges() {
  const inCount = {};
  D.edges.forEach(e => { if (e[2] !== "fb") inCount[e[1]] = (inCount[e[1]] || 0) + 1; });
  const reg = {};
  D.edges.forEach(e => routeEdge(e, makeLanes(reg), inCount)); // pass 1 registers lanes
  const L = makeLanes(reg);
  EDGES = D.edges.map(e => {
    const pts = routeEdge(e, L, inCount);
    return pts ? { a: e[0], b: e[1], fb: e[2] === "fb", pts, d: roundedPath(pts) } : null;
  }).filter(Boolean);
  // track segments reuse the edge geometry, oriented along the walkthrough
  SEGS = {};
  TRACKS.forEach(k => {
    const st = D.tracks[k].steps; SEGS[k] = [];
    for (let i = 0; i < st.length - 1; i++) {
      const a = st[i][0], b = st[i + 1][0];
      const e = EDGES.find(x => x.a === a && x.b === b), er = EDGES.find(x => x.a === b && x.b === a);
      let pts = e ? e.pts : er ? er.pts.slice().reverse() : (POS[a] && POS[b] ? [[POS[a].x, POS[a].y], [POS[b].x, POS[b].y]] : null);
      SEGS[k].push(pts ? { pts, d: roundedPath(pts) } : null);
    }
  });
}
function pathBetween(a, b) { // oriented polyline from station a to station b, if an edge joins them
  const e = EDGES.find(x => x.a === a && x.b === b), er = EDGES.find(x => x.a === b && x.b === a);
  return e ? e.pts : er ? er.pts.slice().reverse() : null;
}
const portIn = id => { const p = POS[id]; return [p.x - p.dir * p.w / 2, p.y]; };

/* ============================================================
   4  Map rendering, zoom and pan
   ============================================================ */
const svgEl = $("#mapSvg"), stage = $("#mapStage");
let stationEls = {};

function buildMap() {
  computePositions(); computeEdges();
  const H = G.H;
  let z = "";
  // tier zones
  D.tiers.forEach(t => {
    const [c0, c1] = TIER_COLS[t.k] || [0, 0], band = bandOf(t.k), cat = catOfTier(t.k);
    const [y0, y1] = band === "top" ? G.ZT : G.ZB, x0 = G.LEFT + c0 * G.CW + 3, w = (c1 - c0 + 1) * G.CW - 6;
    z += '<rect class="zone ' + cat + '" x="' + x0 + '" y="' + y0 + '" width="' + w + '" height="' + (y1 - y0) + '" rx="8"/>' +
         '<text class="zlabel" x="' + (x0 + 12) + '" y="' + (y0 + 20) + '">' + esc(t.n) + "</text>";
  });
  z += '<text class="bandlabel" x="' + (G.LEFT + 8) + '" y="' + (G.CHAN - 8) + '">BUILD  →  TIERS 1 TO 4, LEFT TO RIGHT</text>' +
       '<text class="bandlabel" x="' + (G.LEFT + 8) + '" y="' + (G.CHAN + 20) + '">GOVERN AND USE  ←  TIERS 5 TO 8, RIGHT TO LEFT</text>';
  // rails
  let rails = "";
  EDGES.forEach(e => { rails += '<path class="rail' + (e.fb ? " fb" : "") + '" data-e="' + e.a + ">" + e.b + '" d="' + e.d + '"/>'; });
  // stations
  let st = "";
  D.components.forEach(c => {
    const p = POS[c.id], tr = tracksOf(c.id), ic = tr.length > 1, w = p.w;
    const chipW = c.tag === "upgraded" ? 68 : 36, cx = w / 2 - 10 - chipW;
    const lbl = c.n + ", tier " + c.t + " " + (TIER[c.t] ? TIER[c.t].n : "") + "" +
      (tr.length ? ". On " + tr.map(k => "line " + trackLetter(k)).join(" and ") : "");
    st += '<g class="st' + (c.tag ? " " + c.tag : "") + '" data-id="' + c.id + '" role="button" tabindex="0" aria-label="' + esc(lbl) + '" transform="translate(' + p.x + " " + p.y + ')">' +
      '<rect class="focus" x="' + (-w / 2 - 9) + '" y="' + (-H / 2 - 9) + '" width="' + (w + 18) + '" height="' + (H + 18) + '" rx="24"/>' +
      '<rect class="halo" x="' + (-w / 2 - 6) + '" y="' + (-H / 2 - 6) + '" width="' + (w + 12) + '" height="' + (H + 12) + '" rx="21"/>' +
      (ic ? '<rect class="ring2" x="' + (-w / 2 - 4) + '" y="' + (-H / 2 - 4) + '" width="' + (w + 8) + '" height="' + (H + 8) + '" rx="19"/>' : "") +
      '<rect class="pulse" x="' + (-w / 2) + '" y="' + (-H / 2) + '" width="' + w + '" height="' + H + '" rx="15"/>' +
      '<rect class="body" x="' + (-w / 2) + '" y="' + (-H / 2) + '" width="' + w + '" height="' + H + '" rx="15"/>' +
      '<text class="lbl" x="0" y="0" text-anchor="middle" dominant-baseline="central" style="font-size:' + p.fs.toFixed(1) + 'px">' + esc(c.n) + "</text>" +
      tr.map((k, i) => '<circle cx="' + (-w / 2 + 17 + i * 13) + '" cy="' + (H / 2) + '" r="4.8" fill="' + TRACK_UI[k].color + '" stroke="#0c0c0d" stroke-width="1.3"/>').join("") +
      (c.tag ? '<g transform="translate(' + cx + " " + (-H / 2 - 8) + ')"><rect class="chipbg" width="' + chipW + '" height="15" rx="3"/><text class="chiptx" x="' + (chipW / 2) + '" y="8" text-anchor="middle" dominant-baseline="central">' + c.tag + "</text></g>" : "") +
      "</g>";
  });
  svgEl.setAttribute("viewBox", "0 0 " + G.W + " " + G.HT);
  svgEl.innerHTML = '<g id="vp"><g id="gZones">' + z + '</g><g id="gRails">' + rails + '</g><g id="gLines"></g><g id="gHl"></g><g id="gSt">' + st +
    '</g><g id="gTok"><g id="token" visibility="hidden"><circle r="8"/></g><g id="badge" visibility="hidden"><rect rx="3" height="18"/><text x="8" y="9.5" dominant-baseline="central"></text></g></g><path id="measure" fill="none" visibility="hidden"/></g>';
  stationEls = {};
  $$(".st", svgEl).forEach(el => { stationEls[el.dataset.id] = el; });
  applyZoom();
  updateMapState();
  placeToken();
}

/* line segments, drawn in the three line colors; the active line sits on top at full strength */
function renderLines() {
  const g = $("#gLines"); if (!g) return;
  const act = S.track;
  let h = "";
  if (act) SEGS[act].forEach((sg, i) => {
    if (!sg || i >= S.step) return;
    const fresh = i === S.step - 1 ? " fresh" : "";
    h += '<path class="ln-case' + fresh + '" pathLength="1" d="' + sg.d + '" stroke-width="7"/>' +
         '<path class="ln-fill' + fresh + '" pathLength="1" d="' + sg.d + '" stroke="' + TRACK_UI[act].color + '" stroke-width="4.5"/>';
  });
  g.innerHTML = h;
}
function neighborSet(id) {
  const n = new Set([id]);
  EDGES.forEach(e => { if (e.a === id) n.add(e.b); if (e.b === id) n.add(e.a); });
  return n;
}
function updateMapState() {
  const T = S.track ? D.tracks[S.track] : null;
  const curId = T ? T.steps[S.step][0] : null;
  const userSel = S.sel && S.selBy === "user";
  const nb = userSel ? neighborSet(S.sel) : null;
  Object.keys(stationEls).forEach(id => {
    const el = stationEls[id], halo = $(".halo", el);
    el.classList.toggle("sel", id === S.sel);
    el.classList.toggle("cur", id === curId);
    el.classList.toggle("dim", !!nb && !nb.has(id));
    let off = false;
    if (T && !userSel && !T.steps.some(s => s[0] === id)) off = true;
    el.classList.toggle("off", off);
    if (T) {
      const idx = T.steps.findIndex(s => s[0] === id);
      halo.setAttribute("stroke", TRACK_UI[S.track].color);
      halo.setAttribute("opacity", idx < 0 ? 0 : idx <= S.step ? 1 : .35);
    } else halo.setAttribute("opacity", 0);
  });
  $$("#gRails .rail").forEach(r => {
    const [a, b] = r.dataset.e.split(">");
    r.classList.toggle("dim", !!S.sel && userSel && a !== S.sel && b !== S.sel);
  });
  let hl = "";
  if (userSel) EDGES.forEach(e => { if (e.a === S.sel || e.b === S.sel) hl += '<path class="hl' + (e.fb ? " fb" : "") + '" d="' + e.d + '"/>'; });
  $("#gHl").innerHTML = hl;
  renderLines();
}

/* zoom and pan: a single transform on #vp */
let easeT = 0;
function applyZoom(smooth) { // CSS transform so button zooms and Fit can glide; wheel and drag stay direct
  const vp = $("#vp"); if (!vp) return;
  vp.classList.toggle("ease", !!smooth && !reduced());
  clearTimeout(easeT); if (smooth) easeT = setTimeout(() => vp.classList.remove("ease"), 520);
  vp.style.transform = "translate(" + S.zoom.x.toFixed(1) + "px," + S.zoom.y.toFixed(1) + "px) scale(" + S.zoom.k.toFixed(4) + ")";
}
function svgScale() { // viewBox units -> CSS pixels with preserveAspectRatio meet
  const r = stage.getBoundingClientRect();
  return Math.min(r.width / G.W, r.height / G.HT) || 1;
}
function fitMap() {
  const r = stage.getBoundingClientRect();
  if (!r.width || !r.height) return;
  // the viewBox already fits with "meet", so fit means the identity transform
  const moved = S.zoom.k !== 1 || S.zoom.x || S.zoom.y;
  S.zoom.k = 1; S.zoom.x = 0; S.zoom.y = 0; S.zoom.user = false;
  applyZoom(moved);
}
function zoomAt(f, cx, cy, smooth) { // cx, cy in CSS px relative to stage
  const r = stage.getBoundingClientRect(), base = svgScale();
  const offX = (r.width - G.W * base) / 2, offY = (r.height - G.HT * base) / 2;
  const ux = (cx - offX) / base, uy = (cy - offY) / base; // viewBox units
  const k0 = S.zoom.k, k1 = clamp(k0 * f, .5, 3.5);
  S.zoom.x = ux - (ux - S.zoom.x) * (k1 / k0);
  S.zoom.y = uy - (uy - S.zoom.y) * (k1 / k0);
  S.zoom.k = k1; S.zoom.user = true;
  applyZoom(smooth);
}
function initMapInteraction() {
  $("#zIn").addEventListener("click", () => { const r = stage.getBoundingClientRect(); zoomAt(1.25, r.width / 2, r.height / 2, true); });
  $("#zOut").addEventListener("click", () => { const r = stage.getBoundingClientRect(); zoomAt(.8, r.width / 2, r.height / 2, true); });
  $("#zFit").addEventListener("click", fitMap);
  stage.addEventListener("wheel", e => {
    if (!(e.ctrlKey || e.metaKey)) return;
    e.preventDefault();
    const r = stage.getBoundingClientRect();
    zoomAt(Math.exp(-e.deltaY * .0025), e.clientX - r.left, e.clientY - r.top);
  }, { passive: false });
  let drag = null;
  stage.addEventListener("pointerdown", e => {
    if (e.button !== 0) return;
    drag = { x: e.clientX, y: e.clientY, ox: S.zoom.x, oy: S.zoom.y, moved: false };
  });
  window.addEventListener("pointermove", e => {
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < 4) return;
    if (!drag.moved) { drag.moved = true; stage.classList.add("drag"); }
    const base = svgScale();
    S.zoom.x = drag.ox + dx / base; S.zoom.y = drag.oy + dy / base; S.zoom.user = true;
    applyZoom();
  });
  window.addEventListener("pointerup", () => {
    if (!drag) return;
    const moved = drag.moved; drag = null; stage.classList.remove("drag");
    if (moved) stage.dataset.justDragged = "1", setTimeout(() => delete stage.dataset.justDragged, 60);
  });
  svgEl.addEventListener("click", e => {
    if (stage.dataset.justDragged) return;
    const st = e.target.closest(".st");
    if (st) selectComp(st.dataset.id, "user");
    else if (S.sel && S.selBy === "user") clearSel();
  });
  svgEl.addEventListener("keydown", e => {
    const st = e.target.closest && e.target.closest(".st");
    if (st && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); selectComp(st.dataset.id, "user"); }
  });
  if (window.ResizeObserver) new ResizeObserver(() => { if (S.view === "map" && !S.zoom.user) fitMap(); }).observe(stage);
}

/* ============================================================
   5  Walkthrough engine and token animation
   ============================================================ */
let stepTimer = 0, tokenRaf = 0;
const curStep = () => S.track ? D.tracks[S.track].steps[S.step] : null;

function startTrack(k, o) {
  o = o || {};
  S.track = k; S.step = 0; S.sel = null;
  if (S.view !== "map") go("map", { hash: false });
  goStep(0, { animate: false, force: true });
  setPlaying(o.play !== false);
}
function goStep(i, o) {
  o = o || {};
  if (!S.track) return;
  const T = D.tracks[S.track];
  i = clamp(i, 0, T.steps.length - 1);
  const prevId = T.steps[S.step][0], prev = S.step;
  S.step = i;
  const id = T.steps[i][0];
  if (S.sel !== id || o.force) { S.sel = id; S.selBy = "walk"; S.tab = "overview"; S.codeFile = null; }
  updateMapState(); renderPlayer(); renderInspector(); renderVmap();
  const path = Math.abs(i - prev) === 1 ? pathBetween(prevId, id) : null;
  moveToken(path, id, o.animate !== false && !reduced());
  if (S.playing) scheduleNext();
  scrollVmapTo(id);
}
function stepBy(d) {
  if (!S.track) { if (d > 0) startTrack(TRACKS[0], { play: false }); return; }
  goStep(S.step + d);
}
function scheduleNext() {
  clearTimeout(stepTimer);
  stepTimer = setTimeout(() => {
    const n = D.tracks[S.track].steps.length;
    if (S.step < n - 1) goStep(S.step + 1); else setPlaying(false);
  }, STEP_MS);
}
function setPlaying(on) {
  if (!S.track) return;
  S.playing = on;
  clearTimeout(stepTimer);
  if (on) {
    if (S.step >= D.tracks[S.track].steps.length - 1) { goStep(0, { animate: false, force: true }); }
    scheduleNext();
  }
  renderPlayer();
}
function pause() { if (S.playing) setPlaying(false); }
function togglePlay() { if (!S.track) startTrack(TRACKS[0]); else setPlaying(!S.playing); }

/* token: a dot that travels along the real edge path, with a mono badge showing what is passed along */
function badgeText() { const s = curStep(); return s ? s[3] : ""; }
function setBadge(x, y) {
  const b = $("#badge"); if (!b) return;
  const t = $("text", b), r = $("rect", b);
  t.textContent = badgeText();
  const w = Math.max(30, t.getComputedTextLength() + 16);
  r.setAttribute("width", w);
  b.setAttribute("transform", "translate(" + (x - w / 2) + " " + (y - 9) + ")");
  b.setAttribute("visibility", badgeText() ? "visible" : "hidden");
}
function dockPoint(id) { const p = POS[id]; return [p.x + p.w / 4 + 8, p.y + G.H / 2 + 8]; }
function placeToken() {
  const tk = $("#token"); if (!tk) return;
  const s = curStep();
  if (!s) { tk.setAttribute("visibility", "hidden"); $("#badge").setAttribute("visibility", "hidden"); return; }
  const id = s[0], pt = portIn(id), dp = dockPoint(id);
  tk.setAttribute("visibility", "visible");
  tk.setAttribute("transform", "translate(" + pt[0] + " " + pt[1] + ")");
  $("circle", tk).setAttribute("fill", TRACK_UI[S.track].color);
  setBadge(dp[0], dp[1]);
}
function moveToken(path, id, animate) {
  cancelAnimationFrame(tokenRaf);
  const tk = $("#token"); if (!tk) return;
  const s = curStep();
  if (!s) { placeToken(); return; }
  if (!path || !animate) { placeToken(); return; }
  const m = $("#measure"); m.setAttribute("d", roundedPath(path));
  const len = m.getTotalLength(), t0 = performance.now(), dur = clamp(len * 2.2, 700, 1500);
  $("circle", tk).setAttribute("fill", TRACK_UI[S.track].color);
  tk.setAttribute("visibility", "visible");
  const ease = t => t < .5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
  const frame = now => {
    const u = clamp((now - t0) / dur, 0, 1), p = m.getPointAtLength(len * ease(u));
    tk.setAttribute("transform", "translate(" + p.x + " " + p.y + ")");
    if (u < 1) { setBadge(p.x + 6, p.y - 22); tokenRaf = requestAnimationFrame(frame); }
    else placeToken();
  };
  tokenRaf = requestAnimationFrame(frame);
}

/* ============================================================
   6  Player, inspector, mobile line and sheet
   ============================================================ */
function renderPlayer() {
  const el = $("#player");
  const T = S.track ? D.tracks[S.track] : null, n = T ? T.steps.length : 0;
  const chips = TRACKS.map(k => '<button type="button" class="trk" data-track="' + k + '" aria-pressed="' + (S.track === k) + '" aria-label="Line ' + trackLetter(k) + ": " + esc(trackName(k)) + ", " + D.tracks[k].steps.length + ' steps"><span class="pip ' + TRACK_UI[k].cls + '">' + trackLetter(k) + '</span><span class="nm">' + esc(SHORT[k] || trackName(k)) + "</span></button>").join("");
  const playIcon = S.playing
    ? '<svg width="13" height="13" viewBox="0 0 13 13" aria-hidden="true"><rect x="2" y="1" width="3" height="11" fill="#0c0c0d"/><rect x="8" y="1" width="3" height="11" fill="#0c0c0d"/></svg><span class="t">Pause</span>'
    : '<svg width="13" height="13" viewBox="0 0 13 13" aria-hidden="true"><path d="M3 1.5v10l8-5z" fill="#0c0c0d"/></svg><span class="t">Play</span>';
  const ar = d => '<svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="' + (d < 0 ? "M9 2 4 7l5 5" : "M5 2l5 5-5 5") + '" fill="none" stroke="#0c0c0d" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  let h = '<div class="pl-top"><div class="tracks" role="group" aria-label="Walkthrough lines">' + chips + "</div>" +
    '<div class="ctl"><button type="button" data-act="prev" aria-label="Previous step"' + (T && S.step > 0 ? "" : " disabled") + ">" + ar(-1) + '</button><button type="button" class="play" data-act="toggle" aria-label="' + (S.playing ? "Pause" : "Play") + ' walkthrough">' + playIcon + '</button><button type="button" data-act="next" aria-label="Next step"' + (T && S.step < n - 1 || !T ? "" : " disabled") + ">" + ar(1) + "</button></div>" +
    '<div class="count" aria-label="' + (T ? "Step " + (S.step + 1) + " of " + n : "No line selected") + '">' + (T ? pad2(S.step + 1) + " <em>/ " + pad2(n) + "</em>" : "<em>00 / 00</em>") + "</div></div>";
  if (T) {
    h += '<div class="segs" role="group" aria-label="Steps">' + T.steps.map((s, i) => '<button type="button" class="seg' + (i < S.step ? " done" : "") + (i === S.step ? " cur" + (S.playing ? " play" : "") : "") + '" data-step="' + i + '" aria-label="Step ' + (i + 1) + ": " + esc(s[1]) + '"' + (i === S.step ? ' aria-current="step"' : "") + '><i class="fill"></i></button>').join("") + "</div>";
    const s = T.steps[S.step];
    h += '<div class="pl-body" aria-live="polite"><div class="pl-txt"><div class="pl-title">' + esc(s[1]) + '</div><div class="pl-text">' + A(s[2]) + '</div></div><div class="pl-tok"><span class="tokchip" title="What this step passes along">' + esc(s[3]) + "</span>" +
      '<button type="button" class="btn sm mob-only" data-comp="' + s[0] + '">Details ↗</button></div></div>';
  } else {
    h += '<div class="pl-body" aria-live="polite"><div class="pl-txt"><div class="pl-title">Ride a line through the system</div><div class="pl-empty">Pick a line. A token travels along the line and each stop shows what is passed along, and why.  Use ← → to step, Space to play or pause.</div></div></div>';
  }
  el.innerHTML = h;
  $$(".mob-only", el).forEach(b => { b.hidden = !isMobile(); });
  updatePlayerVar();
}
function updatePlayerVar() {
  const p = $("#player");
  if (isMobile() && S.view === "map") document.documentElement.style.setProperty("--pl-h", p.offsetHeight + "px");
}

/* ---- inspector ---- */
function inspectorTarget() { return isMobile() ? $("#sheetBody") : $("#inspector"); }
function renderInspector() {
  const el = inspectorTarget();
  if (isMobile() && !S.sheet) return;
  const keepScroll = el.dataset.cid === S.sel ? (isMobile() ? $("#sheet").scrollTop : el.scrollTop) : 0;
  el.innerHTML = S.sel && COMP[S.sel] ? inspectorHTML(S.sel) : introHTML();
  el.dataset.cid = S.sel || "";
  if (isMobile()) $("#sheet").scrollTop = keepScroll; else el.scrollTop = keepScroll;
}
function introHTML() {
  const ups = upstreamRepos().length;
  const newN = D.components.filter(c => c.tag === "new").length, upN = D.components.filter(c => c.tag === "upgraded").length;
  return '<div class="ip"><span class="micro">How to read this map</span><h2 class="disp">Follow one SOP from approval to answer</h2>' +
    '<ul class="howto"><li>Each station is a component. Select one to see what it is, how to use it and its code.</li>' +
    "<li>Connectors stay hidden until you ride a line. Each one draws in as the token passes.</li><li>Every source has its own line: A SOP files, B databases, D wiki pages, E code sets, F spreadsheets, G source code. Line H shows what a database change affects. Line C is the prompt-tuning feedback loop.</li><li>Turn on All connections to see every link at once, then select a station to isolate its own links.</li>" +
    "<li>The colored lines are guided rides. A token travels the line and shows what each step passes along.</li>" +
    "<li>A station with a double ring sits on more than one line. Colored dots under a station name its lines.</li>" +
    "<li>The top band builds the ontology (tiers 1 to 4). The bottom band checks, reviews, publishes and uses it (tiers 5 to 8).</li></ul>" +
    '<span class="micro">Ride a line</span><div class="playbtns" style="margin-top:8px">' +
    TRACKS.map(k => '<button type="button" class="playbtn" data-track="' + k + '">' + pip(k) + "<span><b>" + esc(trackName(k)) + "</b><small>Line " + trackLetter(k) + " · " + D.tracks[k].steps.length + ' steps</small></span><span class="go">Play ↗</span></button>').join("") + "</div>" +
    '<div class="stats"><div><b>' + D.components.length + "</b><span>components</span></div><div><b>" + ups + "</b><span>upstream projects</span></div><div><b>" + Object.keys(D.tracks).length + "</b><span>guided walkthroughs</span></div></div></div>";
}
function inspectorHTML(id) {
  const c = COMP[id], tier = TIER[c.t], T = S.track ? D.tracks[S.track] : null;
  const cs = curStep(), isStep = cs && cs[0] === id;
  let h = '<div class="ip"><div class="ip-meta"><span class="micro">Tier ' + c.t + " · " + esc(tier.n) + '</span><span class="catchip ' + c.cat + '">' + CAT_NAME[c.cat] + "</span>" + tagChip(c) + "</div>" +
    '<h2 class="disp">' + esc(c.n) + '</h2><div class="sub">' + esc(c.s) + "</div><p class=\"one\">" + A(c.one) + "</p>";
  if (isStep) {
    const ui = TRACK_UI[S.track];
    h += '<div class="stepcard" style="border-left-color:' + ui.color + '" aria-live="polite"><span class="micro">This step · Line ' + ui.letter + " · " + pad2(S.step + 1) + " / " + pad2(T.steps.length) + '</span><h3>' + esc(cs[1]) + "</h3><p>" + A(cs[2]) + "</p>" +
      (cs[5] ? codeBlock(cs[5], cs[4], { }) : "") + "</div>";
  }
  h += '<div class="seg-tabs" role="tablist" aria-label="Component sections">' + [["overview", "Overview"], ["how", "How to use"], ["code", "Code"]].map(t => '<button type="button" role="tab" data-tab="' + t[0] + '" aria-selected="' + (S.tab === t[0]) + '">' + t[1] + "</button>").join("") + "</div>";
  if (S.tab === "overview") h += overviewHTML(c);
  else if (S.tab === "how") h += '<ol class="steps">' + c.how.map(s => "<li><span>" + A(s) + "</span></li>").join("") + "</ol>";
  else h += codeTabHTML(c);
  return h + "</div>";
}
function overviewHTML(c) {
  const from = [], to = [];
  D.edges.forEach(e => { if (e[1] === c.id) from.push([e[0], e[2]]); if (e[0] === c.id) to.push([e[1], e[2]]); });
  const fbn = k => k === "fb" ? ' <span class="fbtag">feedback</span>' : "";
  let h = '<div class="sec"><span class="micro">Why it is here</span><p>' + A(c.why) + "</p></div>" +
    '<div class="sec"><span class="micro">What goes in and out</span><div class="inout"><div><small>In</small>' + A(c.i) + '</div><div class="ar" aria-hidden="true">→</div><div><small>Out</small>' + A(c.o) + "</div></div></div>" +
    '<div class="sec"><span class="micro">Receives from</span><div class="chips">' + (from.length ? from.map(f => compChip(f[0], fbn(f[1]))).join("") : '<span class="pdesc">Nothing: this is a starting point.</span>') + "</div></div>" +
    '<div class="sec"><span class="micro">Sends to</span><div class="chips">' + (to.length ? to.map(f => compChip(f[0], fbn(f[1]))).join("") : '<span class="pdesc">Nothing: this is an end point.</span>') + "</div></div>";
  if (c.opts) h += '<div class="sec"><span class="micro">Which product to use</span><ul class="opts">' + c.opts.map(o => "<li><b>" + esc(o[0]) + '</b><span class="res ' + ({ Recommended: "ok", Tested: "ok", Avoid: "no" }[o[2]] || "") + '">' + esc(o[2]) + "</span><small>" + A(o[1]) + "</small></li>").join("") + "</ul></div>";
  if (c.up) {
    const url = "https://github.com/" + c.up.repo, clone = "git clone " + url + ".git";
    h += '<div class="sec"><span class="micro">Upstream open-source project</span><div class="upcard"><div class="row"><b>' + esc(c.up.name) + '</b><span class="chip mono" style="min-height:22px">' + esc(c.up.lic) + "</span></div>" +
      '<a href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">github.com/' + esc(c.up.repo) + " ↗</a>" +
      '<div class="clone"><code>' + esc(clone) + "</code>" + copyBtn(clone) + "</div></div></div>";
  }
  const files = c.files;
  h += '<div class="sec"><span class="micro">Files in the project repo</span>' + (files.length ? '<div class="chips">' + files.map(fileChip).join("") + "</div>" : '<div class="empty">No file in this repo belongs to this component.</div>') + "</div>";
  const apps = [];
  TRACKS.forEach(k => D.tracks[k].steps.forEach((s, i) => { if (s[0] === c.id) apps.push([k, i, s[1]]); }));
  if (apps.length) h += '<div class="sec"><span class="micro">Appears in walkthroughs</span><div class="chips">' + apps.map(a => '<button type="button" class="chip" data-jump="' + a[0] + ":" + a[1] + '">' + pip(a[0]) + " Step " + (a[1] + 1) + ": " + esc(a[2]) + "</button>").join("") + "</div></div>";
  return h;
}
function codeTabHTML(c) {
  const fs = c.files.filter(f => FILES[f]);
  if (!fs.length) return '<div class="empty">This component has no code file in the project repo.' + (c.up ? " Use the upstream project above." : "") + "</div>";
  const cur = fs.includes(S.codeFile) ? S.codeFile : fs[0];
  const f = FILES[cur];
  return (fs.length > 1 ? '<div class="chips" style="margin-bottom:10px" role="group" aria-label="Files">' + fs.map(p => '<button type="button" class="chip mono" data-codefile="' + esc(p) + '" aria-pressed="' + (p === cur) + '"' + (p === cur ? ' style="background:#fff3c4"' : "") + ">" + esc(p) + "</button>").join("") + "</div>" : '<div class="micro" style="margin-bottom:8px">' + esc(cur) + "</div>") +
    codeBlock(f.code, f.lang, { lines: true, extra: '<button type="button" class="btn sm ghost" data-file="' + esc(cur) + '">Open in repo ↗</button>' });
}

/* ---- selection ---- */
function selectComp(id, by, o) {
  o = o || {};
  if (!COMP[id]) return;
  if (by === "user") pause();
  if (S.sel !== id) { S.tab = "overview"; S.codeFile = null; }
  S.sel = id; S.selBy = by;
  if (S.view !== "map") go("map", { hash: false });
  updateMapState();
  if (isMobile() && by === "user" && !o.noSheet) S.sheet = true, applySheet();
  renderInspector(); renderVmap();
  if (by === "user" && !o.noHash) setHash(id);
  if (!isMobile()) { const ins = $("#inspector"); ins.scrollTop = 0; }
}
function clearSel() {
  S.sel = null; S.selBy = null;
  updateMapState(); renderInspector(); renderVmap(); setHash("map");
}

/* ---- mobile transit line ---- */
function renderVmap() {
  const el = $("#vmap");
  if (!el) return;
  const cs = curStep();
  let h = '<div class="vm-intro"><span class="micro">System map</span><h2 class="disp">Follow one SOP from approval to answer</h2><p>Stations run top to bottom by tier. Tap a station for details. Colored dots show which of the three lines stop there. Pick a line below to ride it.</p></div>';
  D.tiers.forEach(t => {
    const comps = D.components.filter(c => c.t === t.k);
    h += '<section class="vm-tier ' + catOfTier(t.k) + '"><div class="vm-th"><span class="micro">Tier ' + t.k + '</span><h3 class="disp">' + esc(t.n) + '</h3><span class="s">' + esc(t.s) + '</span></div><ol class="vm-list">';
    comps.forEach(c => {
      const tr = tracksOf(c.id), isCur = cs && cs[0] === c.id;
      h += '<li><button type="button" class="vm-st' + (tr.length > 1 ? " ic" : "") + (isCur ? " cur" : "") + (S.sel === c.id ? " sel" : "") + '" data-comp="' + c.id + '" data-vm="' + c.id + '"><span class="vm-dot" style="' + (isCur ? "" : "") + '"></span><span class="vm-main"><b>' + esc(c.n) + "</b><small>" + esc(c.s) + '</small></span><span class="vm-meta">' + (isCur ? '<span class="vm-now">Now</span>' : "") + tagChip(c) + tr.map(pip).join("") + "</span></button></li>";
    });
    h += "</ol></section>";
  });
  el.innerHTML = h;
}
function scrollVmapTo(id) {
  if (!isMobile() || S.view !== "map") return;
  const b = $('[data-vm="' + id + '"]');
  if (b) b.scrollIntoView({ block: "center", behavior: reduced() ? "auto" : "smooth" });
}
function applySheet() {
  $("#sheet").classList.toggle("on", S.sheet);
  $("#sheetBd").hidden = !S.sheet;
  if (S.sheet) { renderInspector(); }
}
function closeSheet() { if (!S.sheet) return; S.sheet = false; applySheet(); }

/* ============================================================
   7  Views
   ============================================================ */
/* ---- upgrades ---- */
const UP_COMP = [[/GEPA/, "gepa"], [/OntoAligner/, "align"], [/OpenLineage/, "lineage"], [/Unity/, "unity"], [/MCP/, "agents"], [/docling/i, "docling"], [/cache/i, "cache"], [/CST/, "code-tree"], [/SQLGlot/, "code-lift"], [/SOP-to-code/, "gaps"], [/bucket/, "bucket"], [/Procedure codes/, "agents"], [/Approver/, "release"]];
function lvl(v) { return { High: 3, Medium: 2, Low: 1 }[v] || 0; }

/* ============================================================
   Cover page
   ============================================================ */
function heroArt() {
  return '<svg class="hx" viewBox="0 0 600 520" role="img" aria-label="One SOP sentence becomes graph facts and Turtle">' +
  '<defs><pattern id="hxDots" width="14" height="14" patternUnits="userSpaceOnUse"><circle cx="1" cy="1" r="1" fill="#d8d3c6"/></pattern></defs>' +
  '<rect x="0" y="0" width="600" height="520" fill="url(#hxDots)" opacity=".55"/>' +
  // document card
  '<g class="hx-doc"><rect x="22" y="40" width="292" height="372" rx="6" fill="#fffefb" stroke="#cbc5b8"/>' +
  '<rect x="22" y="40" width="292" height="40" rx="6" fill="#f2eee3"/><rect x="22" y="74" width="292" height="6" fill="#f2eee3"/>' +
  '<text x="40" y="65" class="hx-k">SOP-PA-003 · v3 · APPROVED</text>' +
  '<text x="40" y="112" class="hx-h">Outpatient MRI</text><text x="40" y="136" class="hx-h">prior authorization</text>' +
  '<text x="40" y="176" class="hx-t">1. Confirm member eligibility.</text>' +
  '<text x="40" y="204" class="hx-t">2. Request <tspan class="hx-m a" text-decoration="underline">prior auth</tspan> before the</text>' +
  '<text x="40" y="224" class="hx-t">   scan is scheduled.</text>' +
  '<text x="40" y="252" class="hx-t">3. With no auth on file, deny</text>' +
  '<text x="40" y="272" class="hx-t">   with <tspan class="hx-m b" text-decoration="underline">CARC 197</tspan>.</text>' +
  '<text x="40" y="300" class="hx-t">4. Route appeals to the</text>' +
  '<text x="40" y="320" class="hx-t">   <tspan class="hx-m c" text-decoration="underline">UM reviewer</tspan>.</text>' +
  '<rect x="40" y="350" width="200" height="6" rx="3" fill="#ece8de"/><rect x="40" y="366" width="160" height="6" rx="3" fill="#ece8de"/><rect x="40" y="382" width="220" height="6" rx="3" fill="#ece8de"/></g>' +
  // connectors
  '<g class="hx-con" fill="none" stroke-width="1.4">' +
  '<path class="k1" d="M314 199 C 360 199, 360 120, 404 120" stroke="#c99a00"/>' +
  '<path class="k2" d="M314 267 C 360 267, 360 236, 404 236" stroke="#1F4FB8"/>' +
  '<path class="k3" d="M314 315 C 360 315, 360 352, 404 352" stroke="#8A2F3B"/></g>' +
  // graph
  '<g class="hx-pt"><circle cx="314" cy="199" r="3.5" fill="#c99a00"/><circle cx="314" cy="267" r="3.5" fill="#1F4FB8"/><circle cx="314" cy="315" r="3.5" fill="#8A2F3B"/></g><g class="hx-g">' +
  '<line x1="500" y1="236" x2="480" y2="120" class="hx-e"/><line x1="500" y1="236" x2="480" y2="352" class="hx-e"/>' +
  '<g class="n n0"><circle cx="500" cy="236" r="7" fill="#111110"/><text x="514" y="232" class="hx-n">Step 3</text><text x="514" y="248" class="hx-c">sop:Step</text></g>' +
  '<g class="n n1"><rect x="404" y="104" width="150" height="32" rx="16" fill="#fff6d1" stroke="#c99a00"/><text x="479" y="125" text-anchor="middle" class="hx-n">Prior authorization</text></g>' +
  '<g class="n n2"><rect x="404" y="220" width="84" height="32" rx="16" fill="#e8eefb" stroke="#1F4FB8"/><text x="446" y="241" text-anchor="middle" class="hx-n">CARC 197</text></g>' +
  '<g class="n n3"><rect x="404" y="336" width="130" height="32" rx="16" fill="#f6e9eb" stroke="#8A2F3B"/><text x="469" y="357" text-anchor="middle" class="hx-n">UM reviewer</text></g>' +
  '</g>' +
  // turtle
  '<g class="hx-ttl"><rect x="336" y="404" width="242" height="96" rx="6" fill="#111110"/>' +
  '<text x="352" y="430" class="hx-code"><tspan fill="#f2b705">:step-3</tspan> a sop:Step ;</text>' +
  '<text x="352" y="452" class="hx-code">  sop:denialCode <tspan fill="#9cb7f0">carc:197</tspan> ;</text>' +
  '<text x="352" y="474" class="hx-code">  prov:wasDerivedFrom</text>' +
  '<text x="352" y="492" class="hx-code">    <tspan fill="#e3a2ab">:SOP-PA-003-v3</tspan> .</text></g>' +
  '</svg>';
}
function renderHome() {
  const root = $("#view-home");
  if (root.dataset.built) return;
  root.dataset.built = "1";
  const ups = upstreamRepos().length;
  const byTier = k => D.components.filter(c => c.t === k);
  const stages = D.tiers.map((t, i) =>
    '<li class="hs rv" style="--d:' + (i * 60) + 'ms"><h3>' + esc(t.n) + '</h3><p>' + esc(t.s) + '</p><div class="hs-c">' +
    byTier(t.k).map(c => '<button type="button" data-comp="' + c.id + '">' + esc(c.n) + "</button>").join("") + "</div></li>").join("");
  const rides = TRACKS.map(k => { const st = D.tracks[k].steps, u = TRACK_UI[k];
    return '<article class="hj rv" style="--lc:' + u.color + '"><div class="hj-top"><span class="pip ' + u.cls + '">' + u.letter + '</span><span class="micro">Line ' + u.letter + " · " + st.length + ' stops</span></div>' +
      '<h3>' + esc(trackName(k)) + '</h3><ol class="hj-path"><li>' + esc(st[0][1]) + '</li><li class="gap">' + (st.length - 2) + ' stops</li><li>' + esc(st[st.length - 1][1]) + '</li></ol>' +
      '<button type="button" class="hj-go" data-ride="' + k + '">Ride this line <span aria-hidden="true">→</span></button></article>'; }).join("");
  root.innerHTML =
  '<div class="home">' +
  '<header class="hh"><div class="hh-copy">' +
    '<h1 class="hh-t rv" style="--d:80ms">Approved procedures, turned into a <em>governed</em> ontology.</h1>' +
    '<p class="hh-d rv" style="--d:160ms">' + A("Every approved SOP, wiki page, database schema and code merge becomes reviewed, versioned Turtle. Every fact traces back to the sentence or line it came from, and nothing ships until a person approves it.") + '</p>' +
    '<div class="hh-cta rv" style="--d:240ms"><button type="button" class="cta" data-view="map">Explore the architecture <span aria-hidden="true">→</span></button>' +
    '<button type="button" class="cta ghost" data-ride="sop"><span class="pip la">A</span>Follow one SOP</button>' +
    '<a class="cta link" href="' + GITHUB + '" target="_blank" rel="noopener noreferrer">Source on GitHub ↗</a></div>' +
  '</div><figure class="hh-art rv" style="--d:120ms">' + heroArt() + '<figcaption>One sentence in, three linked facts out, each with provenance.</figcaption></figure></header>' +
  '<section class="hn"><div><b>' + D.components.length + '</b><span>components on the map</span></div><div><b>' + ups + '</b><span>open-source projects reused</span></div><div><b>' + D.formats.length + '</b><span>input formats read</span></div><div><b>1</b><span>output: reviewed Turtle</span></div></section>' +
  '<section class="hsec"><div class="hsec-h"><span class="micro">The pipeline</span><h2>Eight stages, from source to answer</h2><p>' + A("The top half builds the ontology. The bottom half checks it, puts it in front of reviewers, releases it, and serves it to agents, rules and people. Select any component to open it on the map.") + '</p></div>' +
  '<ol class="hstages">' + stages + '</ol></section>' +
  '<section class="hsec"><div class="hsec-h"><span class="micro">Policy and code</span><h2>Does the code do what the SOP says?</h2><p>' + A("Source code goes through the same pipeline as SOPs, as a syntax tree. That puts the rule and the program that runs it in one graph, so they can be compared.") + '</p></div>' +
  '<div class="hgap rv"><div class="tbl-wrap"><table class="t"><thead><tr><th>Approved SOP</th><th>Denial code</th><th>Code</th><th>Result</th></tr></thead><tbody>' +
  '<tr><td data-l="SOP">Obtain prior authorization before scheduling an outpatient MRI</td><td class="mono">197</td><td class="mono">requirePriorAuth<small>lines 9–21</small></td><td><span class="res ok">Implemented</span></td></tr>' +
  '<tr><td class="none">No SOP covers this</td><td class="mono">16</td><td class="mono">requireReferringProvider<small>lines 28–33</small></td><td><span class="res no">Code without policy</span></td></tr></tbody></table></div>' +
  '<div class="hgap-f"><p>Real output of <code>policy_code_gaps.rq</code> on the sample release.</p><div class="hh-cta"><button type="button" class="cta ghost" data-ride="code"><span class="pip lg">G</span>Follow a code merge</button><button type="button" class="cta link" data-scen="code">See the worked example</button><button type="button" class="cta link" data-tree-open>Explore the syntax tree</button></div></div></div></section>' +
  '<section class="hsec"><div class="hsec-h"><span class="micro">Guided rides</span><h2>A line for every source</h2><p>Each line is a narrated walkthrough. A token travels stop to stop and shows exactly what is passed along, with real inputs and code.</p></div>' +
  '<div class="hjs">' + rides + '</div><p class="hj-more">Want to see every link at once? <button type="button" class="hj-go" data-all-open>Open the full map <span aria-hidden="true">→</span></button></p></section>' +
  '<section class="hq"><blockquote class="rv">Schema first. Grounded in the source text. <em>Nothing ships without a human.</em></blockquote>' +
  '<div class="hp">' + [["Schema first", "LinkML defines the classes once; OWL and SHACL shapes are generated from it."], ["Grounded", "Every fact carries the characters or code lines it came from."], ["Gated", "SHACL and an eval gate block bad output before a reviewer sees it."], ["Versioned", "Each SOP version and code commit is its own named graph with PROV-O provenance."]]
      .map((x, i) => '<div class="rv" style="--d:' + (i * 70) + 'ms"><h3>' + esc(x[0]) + '</h3><p>' + A(x[1]) + '</p></div>').join("") + '</div></section>' +
  '<footer class="hf"><h2>See how it fits together.</h2><div class="hh-cta"><button type="button" class="cta" data-view="map">Open the map <span aria-hidden="true">→</span></button><button type="button" class="cta ghost" data-view="anatomy">Anatomy of a fact</button><button type="button" class="cta ghost" data-view="formats">Parsers by format</button><button type="button" class="cta ghost" data-files-open>Where files are stored</button></div></footer>' +
  '</div>';
  if ("IntersectionObserver" in window) {
    const io = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); } }), { root: root, threshold: .12 });
    $$(".rv", root).forEach(el => io.observe(el));
  } else $$(".rv", root).forEach(el => el.classList.add("in"));
}

function renderUpgrades() {
  const U = D.upgrades.slice().sort((a, b) => a.order - b.order);
  const areas = ["All"].concat(Array.from(new Set(U.map(u => u.area))));
  const so = S.upSort, rows = U.filter(u => S.upArea === "All" || u.area === S.upArea);
  if (so.dir) rows.sort((a, b) => so.dir * (lvl(a[so.col]) - lvl(b[so.col])) || a.order - b.order);     // ties keep the suggested order
  const sortTh = (c, t) => { const on = so.dir && so.col === c;
    return '<th aria-sort="' + (on ? (so.dir < 0 ? "descending" : "ascending") : "none") + '"><button type="button" class="srt" data-sort="' + c + '">' + t + '<span aria-hidden="true">' + (on ? (so.dir < 0 ? "↓" : "↑") : "↕") + "</span></button></th>"; };
  const sortSm = '<div class="srt-sm" role="group" aria-label="Sort">' + ["impact", "effort"].map(c => { const on = so.dir && so.col === c;
    return '<button type="button" class="conn" data-sort="' + c + '" aria-pressed="' + !!on + '">' + (c === "impact" ? "Impact " : "Effort ") + (on ? (so.dir < 0 ? "↓" : "↑") : "↕") + "</button>"; }).join("") + "</div>";
  const adopted = U.filter(u => u.status === "adopted").length, watch = U.length - adopted;
  const meter = v => '<span class="lv"><span class="meter" data-lv="' + lvl(v) + '" aria-hidden="true"><i></i><i></i><i></i></span>' + esc(v) + "</span>";
  $("#view-upgrades").innerHTML = '<div class="pg">' +
    '<div class="tile hero"><span class="micro">Architecture notes</span><h1 class="disp">' + esc(D.verdict.title) + '</h1><p class="lead">' + A(D.verdict.body) + "</p>" +
    '<div class="hero-stats"><div><b>' + adopted + "</b><span>in use</span></div><div><b>" + watch + "</b><span>on the watch list</span></div><div><b>" + (areas.length - 1) + "</b><span>areas</span></div></div></div>" +
    '<div class="tile"><div class="tilehead"><h2 class="disp">Design choices</h2><span class="sp"></span><div class="segctl" role="group" aria-label="Filter by area">' +
    areas.map(a => '<button type="button" data-area="' + esc(a) + '" aria-pressed="' + (S.upArea === a) + '">' + esc(a) + '<span class="n">' + (a === "All" ? U.length : U.filter(u => u.area === a).length) + "</span></button>").join("") + "</div></div>" + sortSm +
    '<div class="tbl-wrap"><table class="t cards"><thead><tr><th class="num">Order</th><th>Choice</th><th>Area</th><th>What it does</th>' + sortTh("impact", "Impact") + sortTh("effort", "Effort") + '<th>Status</th><th>Sources</th></tr></thead><tbody>' +
    rows.map(u => {
      const m = UP_COMP.find(x => x[0].test(u.n));
      return '<tr><td class="num" data-l="Order">' + pad2(u.order) + '</td><td class="nm" data-l="Choice">' + esc(u.n) + (m ? '<div style="margin-top:6px">' + compChip(m[1]) + "</div>" : "") + '</td><td data-l="Area">' + esc(u.area) + '</td><td data-l="What it does" style="min-width:260px">' + A(u.what) + '</td><td data-l="Impact">' + meter(u.impact) + '</td><td data-l="Effort">' + meter(u.effort) + '</td><td data-l="Status"><span class="' + (u.status === "adopted" ? "st-ad" : "st-wa") + '">' + (u.status === "adopted" ? "In use" : "Watching") + '</span></td><td data-l="Sources">' +
        (u.src.length ? '<div class="srcs">' + u.src.map(s => '<a href="' + esc(s[1]) + '" target="_blank" rel="noopener noreferrer">' + esc(s[0]) + "</a>").join("") + "</div>" : '<span class="pdesc">None listed</span>') + "</td></tr>";
    }).join("") + "</tbody></table></div></div>" + '<div class="tile" id="files">' + filesHTML() + "</div></div>";
}
const FM_KIND = { bucket: ["ok", "Shared bucket"], git: ["blue", "Git"], sec: ["no", "Secrets manager"], own: ["", "Its own system"], tmp: ["mid", "Throwaway"] };
/* servers in the middle, the one shared bucket below them */
function haHTML() {
  const srv = (n, last) => '<div class="ha-s"><b>' + n + "</b><span>" + (last ? "Add as many as you need" : "App, document workers, agents' tools") + "</span><small>Keeps nothing</small></div>";
  return '<div class="ha" role="img" aria-label="A load balancer sends work to two or more servers. All servers read and write one shared bucket. A copy of each release goes to Git."><div class="ha-t">n8n, claims agents and people</div><i>↓</i><div class="ha-t">Load balancer</div><i>↓</i>' +
    '<div class="ha-r">' + srv("Server A") + srv("Server B") + srv("Server C…", true) + '</div><i>↕</i><div class="ha-b"><b>One shared bucket</b><span>Amazon S3, or SeaweedFS in your own data center</span><span>Approved facts, drafts, decisions, saved answers</span></div><i>↓</i><div class="ha-t">Copy in a private Git repo</div></div>';
}
function filesHTML() {
  const X = D.filemap, cur = X.places.find(p => p.id === S.fm) || X.places[0], badge = k => '<span class="res ' + FM_KIND[k][0] + '">' + FM_KIND[k][1] + "</span>";
  const list = (t, f) => '<div class="fm-g"><h3>' + t + "</h3>" + X.places.filter(f).map(p => '<button type="button" data-fm="' + p.id + '" aria-pressed="' + (p === cur) + '"><span><b>' + esc(p.path) + "</b><small>" + esc(p.title) + "</small></span>" + badge(p.kind) + "</button>").join("") + "</div>";
  const row = (k, v) => v ? "<div><dt>" + k + "</dt><dd>" + v + "</dd></div>" : "";
  return '<div class="tilehead"><h2 class="disp">Where the files are stored</h2></div><div class="ha-w"><div><p class="lead">' + A(X.lead) + '</p><p class="ha-why">' + A(X.why) + "</p></div>" + haHTML() + "</div>" +
    '<h3 class="disp st-h">What is in each place</h3><div class="fm"><div class="fm-l">' + list("In the shared bucket", p => p.kind === "bucket") + list("Everywhere else", p => p.kind !== "bucket") + "</div>" +
    '<div class="fm-d" aria-live="polite"><div class="fm-t"><h3 class="disp">' + esc(cur.title) + "</h3>" + badge(cur.kind) + '</div><ul>' + cur.items.map(x => "<li><code>" + esc(x[0]) + "</code><span>" + esc(x[1]) + "</span></li>").join("") + "</ul><dl>" +
      row("Where", "<code>" + esc(cur.where) + "</code>") + row("Written by", esc(cur.by)) + row("Read by", esc(cur.used)) + row("If lost", esc(cur.lost)) + "</dl>" +
      (cur.file ? '<button type="button" class="btn" data-file="' + esc(cur.file) + '">Open ' + esc(cur.file) + " ↗</button>" : "") + "</div></div>" +
    '<h3 class="disp st-h">What happens when…</h3><div class="tbl-wrap"><table class="t cards"><tbody>' + X.whatif.map(w => '<tr><td class="nm" data-l="When">' + esc(w[0]) + '</td><td data-l="Then">' + A(w[1]) + "</td></tr>").join("") + "</tbody></table></div>" +
    '<h3 class="disp st-h">Follow one SOP through the files</h3><p class="lead tx-lead">' + A("SOP-PA-003 version 3, from approval to an agent's answer.") + '</p><div class="tbl-wrap"><table class="t cards"><thead><tr><th class="num">Step</th><th>What happens</th><th>File</th><th>Where</th></tr></thead><tbody>' +
    X.walk.map((r, i) => '<tr><td class="num" data-l="Step">' + (i + 1) + '</td><td class="nm" data-l="What happens">' + esc(r[0]) + '</td><td data-l="File">' + (r[3] ? '<button type="button" class="fm-f" data-fm="' + r[3] + '" data-jump-fm>' + esc(r[1]) + "</button>" : esc(r[1])) + '</td><td data-l="Where">' + esc(r[2]) + "</td></tr>").join("") + "</tbody></table></div>";
}

/* ---- formats ---- */
function renderFormats() {
  $("#view-formats").innerHTML = '<div class="pg"><div class="tile"><div class="tilehead"><h2 class="disp">Parsers by format</h2></div><p class="lead" style="font-size:15.5px;margin-bottom:18px">Every input format and the tool that reads it. Select a tool to find it on the map.</p>' +
    '<div class="tbl-wrap"><table class="t cards"><thead><tr><th>Type</th><th>Format</th><th>Tool</th><th>Alternative or fallback</th><th>Note</th></tr></thead><tbody>' +
    D.formats.map(f => '<tr><td data-l="Type"><span class="fmtbadge">' + esc(f[0]) + '</span></td><td class="nm" data-l="Format">' + esc(f[1]) + '</td><td data-l="Tool"><div class="tools">' + f[2].map(id => compChip(id)).join("") + '</div></td><td data-l="Alternative or fallback">' + (f[3] && f[3] !== "—" ? A(f[3]) : "—") + '</td><td data-l="Note">' + A(f[4]) + "</td></tr>").join("") +
    '</tbody></table></div></div><div class="tile" id="treeX"></div></div>';
  renderTreeX();
}

/* ---- syntax tree explorer: source, tree and facts of one real method, linked by position ---- */
function txNodes(n, depth, out, unit) {
  const inUnit = n.span[0] >= unit.span[0] && n.span[1] <= unit.span[1];
  if (inUnit) out.push({ n, depth });
  (n.children || []).forEach(c => txNodes(c, inUnit ? depth + 1 : 0, out, unit));
  return out;
}
const isToken = n => n.text !== undefined && n.text === n.type;          // punctuation and keywords
const isComment = n => /comment/.test(n.type);
function renderTreeX(jump) {
  const T = window.NGONT_TREE, el = $("#treeX");
  if (!T || !el) return;
  const u = T.units[S.tx.unit], ast = S.tx.mode === "ast";
  const all = txNodes(T.root, 0, [], u), kept = all.filter(x => !isToken(x.n) && !isComment(x.n)), list = ast ? kept : all;
  const facts = u.facts, sel = S.tx.sel ? S.tx.sel.split("-").map(Number) : null;
  const near = (a, b) => sel && a < sel[1] && b > sel[0];
  const keep = { t: ($(".tx-tree", el) || {}).scrollTop || 0, w: ($(".tx-tree", el) || {}).scrollLeft || 0 };
  // source, with line numbers and the selected range marked
  let pos = u.span[0]; const line0 = u.lines[0];
  const src = T.source.slice(u.span[0], u.span[1]).split("\n").map((l, i) => {
    const a = pos, b = pos + l.length; pos = b + 1;
    const s = sel ? clamp(sel[0], a, b) - a : 0, e = sel ? clamp(sel[1], a, b) - a : 0;
    return '<div class="tx-l"><i>' + (line0 + i) + "</i><span>" + (e > s ? esc(l.slice(0, s)) + "<mark>" + esc(l.slice(s, e)) + "</mark>" + esc(l.slice(e)) : esc(l) || " ") + "</span></div>";
  }).join("");
  const rows = list.map(x => { const n = x.n, k = n.span[0] + "-" + n.span[1], on = sel && n.span[0] >= sel[0] && n.span[1] <= sel[1];
    return '<button type="button" class="tx-n' + (on ? " on" : "") + (isToken(n) ? " tok" : "") + (isComment(n) ? " com" : "") + '" data-txs="' + k + '" style="--d:' + x.depth + '">' + (n.field ? "<em>" + esc(n.field) + ":</em> " : "") + "<b>" + esc(n.type) + "</b>" + (n.text !== undefined && !isToken(n) ? " <q>" + esc(n.text.length > 46 ? n.text.slice(0, 44) + "…" : n.text) + "</q>" : "") + "</button>"; }).join("");
  el.innerHTML = '<div class="tilehead"><h2 class="disp">From syntax tree to facts</h2><span class="sp"></span><div class="segctl" role="group" aria-label="Method">' +
      T.units.map((x, i) => '<button type="button" data-txu="' + i + '" aria-pressed="' + (i === S.tx.unit) + '">' + esc(x.name.split(".").pop()) + "</button>").join("") + "</div></div>" +
    '<p class="lead tx-lead">' + A("One real method from the sample repo. Select a fact or a tree node to see the same place in all three panels.") + "</p>" +
    '<div class="txx"><section><header><b>1. Source</b><span>' + esc(T.path) + "</span></header><div class=\"tx-src\" tabindex=\"0\" aria-label=\"Source code\">" + src + "</div></section>" +
    '<section><header><b>2. Tree</b><div class="tx-mode" role="group" aria-label="Tree detail"><button type="button" data-tx="all" aria-pressed="' + !ast + '">CST · ' + all.length + '</button><button type="button" data-tx="ast" aria-pressed="' + ast + '">AST view · ' + kept.length + "</button></div></header><div class=\"tx-tree\">" + rows + "</div></section>" +
    '<section><header><b>3. Facts</b><span>' + facts.length + ' kept</span></header><div class="tx-facts">' +
      facts.map(f => { const k = f.span[0] + "-" + f.span[1]; return '<button type="button" data-txs="' + k + '" aria-pressed="' + (S.tx.sel === k) + '"><small>' + esc(f.k) + "</small><span>" + esc(f.v) + "</span></button>"; }).join("") + "</div></section></div>" +
    '<p class="tx-note">' + (ast ? A("The AST view hides punctuation, keywords and comments. The logic stays, but any SOP named in a comment is lost. That is why the pipeline takes the CST.") : A("The CST keeps every token and comment, so a fact can cite its exact lines. Only the facts on the right enter the ontology.")) + "</p>";
  const tree = $(".tx-tree", el); tree.scrollTop = keep.t; tree.scrollLeft = keep.w;
  if (jump && sel) { const h = $(".tx-n.on", tree), m = $("mark", el);
    if (h) tree.scrollTop = h.offsetTop - tree.clientHeight / 3;
    if (m) { const sc = $(".tx-src", el); sc.scrollTop = m.offsetTop - sc.clientHeight / 3; }
    const b = $('[data-txs="' + S.tx.sel + '"]', el); if (b) b.focus({ preventScroll: true }); }
}

/* ---- anatomy: exploded view ---- */
let anTimer = 0;
let AN_PARTS = [];
const kvHTML = rows => '<dl class="kv">' + rows.map(r => "<dt>" + esc(r[0]) + "</dt><dd>" + A(r[1]) + "</dd>").join("") + "</dl>";
function sentenceHTML(s, marks) {
  const ms = marks.map(m => ({ t: m[0], c: m[1], at: s.indexOf(m[0]) })).filter(m => m.at >= 0).sort((x, y) => x.at - y.at);
  let pos = 0, h = "", list = "";
  ms.forEach((m, k) => {
    if (m.at < pos) return;
    const L = "abcdefgh"[k];
    h += A(s.slice(pos, m.at)) + '<span class="mk mk-' + esc(m.c) + '">' + esc(m.t) + "<sup>" + L + "</sup></span>";
    list += '<span><span class="mk mk-' + esc(m.c) + '" style="padding:0 6px"><sup style="margin:0">' + L + "</sup></span> " + esc(m.c) + " · chars " + m.at + "–" + (m.at + m.t.length) + "</span>";
    pos = m.at + m.t.length;
  });
  return '<p class="sent">' + h + A(s.slice(pos)) + '</p><div class="mklist">' + list + "</div>";
}
function tripleHTML(graph, triples) {
  const a = { graph, triples }, pillV = v => /^"/.test(v) || /^(true|false|\d+)$/.test(v) ? "lit" : "v";
  return '<div class="gbox"><span class="gtab">graph ' + esc(a.graph) + "</span>" +
    a.triples.map((t, i) => '<div class="trip" style="--i:' + i + '"><span class="pill s">' + esc(t[0]) + '</span><span class="sep" aria-hidden="true">→</span><span class="pill p">' + esc(t[1]) + '</span><span class="sep" aria-hidden="true">→</span><span class="pill ' + pillV(t[2]) + '">' + esc(t[2]) + "</span></div>").join("") + "</div>";
}
function answerHTML() {
  const a = D.anatomy, m = a.query.match(/SELECT\s+([\s\S]*?)\s+WHERE/i), vars = m ? m[1].split(/\s+/) : [];
  return '<div class="tbl-wrap"><table class="t"><thead><tr>' + (vars.length ? vars.map(v => "<th>" + esc(v) + "</th>").join("") : a.answer[0].map((_, i) => "<th>col " + (i + 1) + "</th>").join("")) + "</tr></thead><tbody>" +
    a.answer.map(r => "<tr>" + r.map((c, i) => '<td class="' + (i === 0 ? "mono" : "") + '" style="' + (i === 0 ? "font-size:12.5px;overflow-wrap:anywhere" : "") + '">' + esc(c) + "</td>").join("") + "</tr>").join("") + "</tbody></table></div>";
}
function pathHTML(b) {
  return '<div class="lk-path k-' + b[1] + '"><b>Looks in: ' + esc(b[2]) + "</b>" + b[3].map(x => "<span>" + esc(x) + "</span>").join('<i aria-hidden="true">›</i>') + "</div>";
}
/* where every answer comes from: one row per lookup, linked to its step */
function looksHTML(sc) {
  const m = sc.make.length;
  return '<section class="lk"><div class="lk-h"><h3 class="disp">Where each answer comes from</h3><p>' + A(sc.lead) + "</p></div><ol>" +
    sc.looks.map((r, i) => '<li class="k-' + r[1] + '"><div class="lk-q"><small>' + esc(r[5]) + "</small>" + esc(r[0]) + '</div><div class="lk-w"><b>' + esc(r[2]) + "</b><span>" + esc(r[3]) + "</span>" +
      (r[4] ? '<button type="button" data-file="' + esc(r[4]) + '">' + esc(r[4].split("/").slice(-2).join("/")) + " ↗</button>" : "") + '</div><div class="lk-a">' + esc(r[6]) + '</div><button type="button" class="lk-s" data-anstep="' + (m + r[7] + 1) + '">Step ' + (m + r[7] + 1) + "</button></li>").join("") + "</ol></section>";
}
function anBlock(b) {
  if (b[0] === "path") return pathHTML(b);
  if (b[0] === "kv") return kvHTML(b[1]);
  if (b[0] === "sent") return sentenceHTML(b[1], b[2]);
  if (b[0] === "code") return codeBlock(b[1], b[2], { label: b[3] });
  if (b[0] === "trip") return tripleHTML(b[1], b[2]);
  if (b[0] === "note") return '<p class="an-after">' + A(b[1]) + "</p>";
  const head = b[0] === "edi" ? ["EDI 837P segment", "What it says"] : b[1];
  const rows = b[0] === "edi" ? b[1].split("\n").map(l => { const k = l.indexOf("← "), seg = l.slice(0, k).trim(); return [seg || "REF*G1 … missing", l.slice(k + 2), !seg]; }) : b[2];
  return '<div class="tbl-wrap"><table class="t an-t"><thead><tr>' + head.map(h => "<th>" + esc(h) + "</th>").join("") + "</tr></thead><tbody>" +
    rows.map(r => "<tr" + (r[2] === true ? ' class="miss"' : "") + ">" + r.slice(0, head.length).map((c, i) => "<td" + (i === 0 ? ' class="mono"' : "") + ">" + (i === 0 ? esc(c) : A(c)) + "</td>").join("") + "</tr>").join("") + "</tbody></table></div>";
}
function renderAnatomy() {
  const SC = D.anatomy.scenarios, sc = SC[S.an.sc] || SC[0], st = S.an.stage, m = sc.make.length;
  AN_PARTS = sc.make.map(p => [p[0], p[1], 1, p[2]]).concat(sc.use.map(p => [p[0], p[1], 2, p[2]]));
  const n = AN_PARTS.length;
  const part = (p, i) => '<article class="part' + (i < st ? " on" : "") + (i === st - 1 ? " cur" : "") + '" data-part="' + i + '"><div class="callout" aria-hidden="true">' + (i + 1) + '</div><div class="pbox"><div class="phead"><h3 class="disp">' + esc(p[0]) + '</h3><span class="pdesc">' + esc(p[1]) + '</span></div><div class="pcont">' + p[3].map(anBlock).join("") + "</div></div></article>";
  const col = (k, t, sub, f, e) => '<section class="an-col"><div class="act"><span class="micro">' + k + "</span><h3>" + t + "</h3><p>" + sub + '</p></div><div class="fig"><div class="axis" aria-hidden="true"></div>' + AN_PARTS.slice(f, e).map((p, j) => part(p, f + j)).join("") + "</div></section>";
  const u = TRACK_UI[sc.line];
  $("#view-anatomy").innerHTML = '<div class="pg"><div class="tile"><div class="tilehead"><h2 class="disp">Anatomy of a fact</h2><span class="sp"></span>' +
    '<div class="an-ctl"><span class="count mono" aria-live="polite">' + pad2(st) + " <em>/ " + pad2(n) + '</em></span><button type="button" class="btn pri" data-an="play">' + (S.an.playing ? "Pause" : st >= n ? "Replay ↗" : "Play ↗") + '</button><button type="button" class="btn" data-an="step"' + (st >= n ? " disabled" : "") + '>Next step</button><button type="button" class="btn ghost" data-an="reset">Reset</button></div></div>' +
    '<div class="an-tabs" role="tablist" aria-label="Scenarios">' + SC.map((x, i) => { const t = TRACK_UI[x.line]; return '<button type="button" role="tab" data-ansc="' + i + '" aria-selected="' + (x === sc) + '"><span class="pip ' + t.cls + '">' + t.letter + '</span><span class="tx"><b>' + esc(x.name) + "</b><small>" + esc(x.who) + " · " + (x.make.length + x.use.length) + " steps</small></span></button>"; }).join("") + "</div>" +
    '<div class="an-goal"><span class="micro">The objective · line ' + u.letter + " · " + esc(trackName(sc.line)) + "</span><p>" + A(sc.goal) + "</p>" + (sc.status ? '<p class="an-status">' + A(sc.status) + "</p>" : "") + "</div>" + looksHTML(sc) +
    '<div class="an-cols">' + col("Part one · steps 1–" + m, "Make the fact", "Ingestion, linking, checks and release.", 0, m) +
      col("Part two · steps " + (m + 1) + "–" + n, "Use the fact", esc(sc.who) + " puts the fact to work, and cites it.", m, n) + "</div>" +
    '<div class="fig-cap"><span>Press Play to fill both columns in order, or pick another scenario above.</span></div></div></div>';
}
function anSet(stage, scroll) {
  S.an.stage = clamp(stage, 0, AN_PARTS.length);
  const root = $("#view-anatomy"), st = S.an.stage;
  $$(".part", root).forEach((el, i) => { el.classList.toggle("on", i < st); el.classList.toggle("cur", i === st - 1); });
  const cnt = $(".an-ctl .count", root); if (cnt) cnt.innerHTML = pad2(st) + " <em>/ " + pad2(AN_PARTS.length) + "</em>";
  const play = $('[data-an="play"]', root); if (play) play.textContent = S.an.playing ? "Pause" : st >= AN_PARTS.length ? "Replay ↗" : "Play ↗";
  const nx = $('[data-an="step"]', root); if (nx) nx.disabled = st >= AN_PARTS.length;
  if (scroll && st > 0) scrollToEl($('.part[data-part="' + (st - 1) + '"]', root));
}
function stopAnatomy() { S.an.playing = false; clearInterval(anTimer); }
function anPlay() {
  if (S.an.playing) { stopAnatomy(); anSet(S.an.stage); return; }
  if (S.an.stage >= AN_PARTS.length) anSet(0);
  S.an.playing = true;
  anSet(S.an.stage + 1, true);
  anTimer = setInterval(() => {
    if (S.an.stage >= AN_PARTS.length) { stopAnatomy(); anSet(S.an.stage); return; }
    anSet(S.an.stage + 1, true);
    if (S.an.stage >= AN_PARTS.length) { stopAnatomy(); anSet(S.an.stage); }
  }, 2600);
}

/* ---- repo ---- */
function buildTree() {
  const root = { dirs: {}, files: [] };
  Object.keys(FILES).forEach(p => {
    const parts = p.split("/"); let n = root;
    parts.slice(0, -1).forEach(d => { n = n.dirs[d] || (n.dirs[d] = { dirs: {}, files: [] }); });
    n.files.push(p);
  });
  return root;
}
function treeHTML(n, prefix) {
  let h = "<ul>";
  Object.keys(n.dirs).sort().forEach(d => {
    const path = prefix + d, open = !S.repoClosed.has(path);
    h += '<li class="' + (open ? "open" : "") + '"><button type="button" class="fold" data-fold="' + esc(path) + '" aria-expanded="' + open + '"><span class="car" aria-hidden="true">▶</span>' + esc(d) + "/</button>" + treeHTML(n.dirs[d], path + "/") + "</li>";
  });
  n.files.sort((a, b) => a.localeCompare(b)).forEach(p => {
    h += '<li><button type="button" data-file-open="' + esc(p) + '"' + (p === S.repoFile ? ' aria-current="true"' : "") + ">" + esc(p.split("/").pop()) + "</button></li>";
  });
  return h + "</ul>";
}
function renderRepo() {
  const f = FILES[S.repoFile], used = D.components.filter(c => c.files.includes(S.repoFile));
  const ups = upstreamRepos();
  $("#view-repo").innerHTML = '<div class="pg"><div class="tile"><div class="tilehead"><h2 class="disp">Project repo</h2><span class="sp"></span><a class="btn" href="' + GITHUB + '" target="_blank" rel="noopener noreferrer">github.com/chandan84/ng-ont ↗</a></div>' +
    '<p class="lead" style="font-size:15.5px">The files this design ships with. Pick a file to read it; chips show which components use it.</p></div>' +
    '<div class="repo-grid"><div class="tile tree" role="tree" aria-label="Project files"><span class="micro">' + Object.keys(FILES).length + " files</span>" + treeHTML(buildTree(), "") + "</div>" +
    '<div class="tile viewer">' + (f ? '<div class="vhead"><h2>' + esc(S.repoFile) + '</h2><a class="btn sm ghost" href="' + GITHUB + "/blob/main/" + esc(S.repoFile) + '" target="_blank" rel="noopener noreferrer">View on GitHub ↗</a></div>' +
      '<div class="usedby"><span class="micro">Used by</span>' + (used.length ? used.map(c => compChip(c.id)).join("") : '<span class="pdesc">Not tied to one component.</span>') + "</div>" + codeBlock(f.code, f.lang, { lines: true }) : '<div class="empty">No files embedded.</div>') + "</div></div>" +
    '<div class="tile"><div class="tilehead"><h2 class="disp">Upstream open-source repos</h2></div><div class="ups">' +
    ups.map(u => '<div class="up"><a href="https://github.com/' + esc(u.repo) + '" target="_blank" rel="noopener noreferrer">' + esc(u.repo) + "</a><small>" + esc(u.name) + " · " + esc(u.lic) + '</small><div class="chips">' + u.comps.map(id => compChip(id)).join("") + "</div></div>").join("") + "</div></div></div>";
}
function openFile(path) {
  if (!FILES[path]) return;
  S.repoFile = path;
  const parts = path.split("/"); let acc = "";
  parts.slice(0, -1).forEach(d => { acc += (acc ? "/" : "") + d; S.repoClosed.delete(acc); });
  go("repo");
}

/* ---- glossary ---- */
function glossEntries() {
  const e = [];
  Object.keys(AC).forEach(k => { if (AC[k][1]) e.push({ term: k, group: "Acronyms", exp: AC[k][0], def: AC[k][1], inn: AC[k][2], mono: true }); });
  e.sort((a, b) => a.term.localeCompare(b.term));
  D.glossary_extra.forEach(g => e.push({ term: g[0], group: g[1], def: g[2], inn: g[3] }));
  return e;
}
function renderGlossary() {
  const all = glossEntries(), q = S.glossQ.trim().toLowerCase();
  const groups = ["All"].concat(Array.from(new Set(all.map(x => x.group))));
  const list = all.filter(x => (S.glossGroup === "All" || x.group === S.glossGroup) && (!q || (x.term + " " + (x.exp || "") + " " + x.def + " " + (x.inn || "")).toLowerCase().includes(q)));
  const by = {}; list.forEach(x => (by[x.group] = by[x.group] || []).push(x));
  const root = $("#view-glossary");
  const hadFocus = document.activeElement && document.activeElement.id === "glQ";
  root.innerHTML = '<div class="pg"><div class="tile"><div class="tilehead"><h2 class="disp">Glossary</h2><span class="sp"></span><label class="field"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg><input id="glQ" type="search" placeholder="Search terms" value="' + esc(S.glossQ) + '" aria-label="Search glossary"></label></div>' +
    '<div class="segctl" role="group" aria-label="Filter by group" style="margin-bottom:20px">' + groups.map(g => '<button type="button" data-group="' + esc(g) + '" aria-pressed="' + (S.glossGroup === g) + '">' + esc(g) + "</button>").join("") + "</div>" +
    '<div class="gl-list">' + (list.length ? groups.filter(g => by[g]).map(g => '<section class="gl-grp"><h3 class="disp">' + esc(g) + '<span class="micro">' + by[g].length + '</span></h3><div class="gl-items">' + by[g].map(x =>
      '<article class="gl" data-term="' + esc(x.term) + '"><b class="' + (x.mono ? "" : "w") + '">' + esc(x.term) + "</b>" + (x.exp ? '<span class="x">' + esc(x.exp) + "</span>" : "") + "<p>" + A(x.def) + "</p>" + (x.inn ? '<div class="in"><span class="micro">In this design</span> ' + A(x.inn) + "</div>" : "") + "</article>").join("") + "</div></section>").join("") : '<div class="empty">No terms match.</div>') + "</div></div></div>";
  if (hadFocus) { const i = $("#glQ"); i.focus(); i.setSelectionRange(i.value.length, i.value.length); }
  if (S.glossFocus) {
    const el = $('.gl[data-term="' + CSS.escape(S.glossFocus) + '"]', root);
    S.glossFocus = null;
    if (el) { scrollToEl(el); el.classList.add("flash"); }
  }
}
function openGloss(term) { S.glossQ = ""; S.glossGroup = "All"; S.glossFocus = term; hidePop(); go("glossary"); }

/* ============================================================
   8  Command palette, events, export, init
   ============================================================ */
let palItems = [], palIdx = 0, palOpen = false, palReturn = null;
function palSource() {
  const items = [];
  TRACKS.forEach(k => items.push({ k: "Play", t: "Play: " + trackName(k), s: "Line " + trackLetter(k) + " · " + D.tracks[k].steps.length + " steps", run: () => startTrack(k) }));
  VIEWS.forEach(v => items.push({ k: "View", t: v[1], s: "#" + v[0], run: () => go(v[0]) }));
  D.components.forEach(c => items.push({ k: "Component", t: c.n, s: "Tier " + c.t + " · " + c.s, run: () => selectComp(c.id, "user") }));
  Object.keys(FILES).forEach(p => items.push({ k: "File", t: p, s: "Project repo", run: () => openFile(p) }));
  glossEntries().forEach(g => items.push({ k: "Term", t: g.term, s: g.exp || g.group, run: () => openGloss(g.term) }));
  return items;
}
let PAL_ALL = null;
function palRender() {
  const q = $("#palIn").value.trim().toLowerCase(), toks = q.split(/\s+/).filter(Boolean);
  PAL_ALL = PAL_ALL || palSource();
  let r = PAL_ALL.map(it => {
    const hay = (it.t + " " + it.s).toLowerCase();
    if (!toks.every(t => hay.includes(t))) return null;
    const tl = it.t.toLowerCase();
    return { it, sc: !q ? 0 : tl.startsWith(q) ? 0 : tl.includes(q) ? 1 : 2 };
  }).filter(Boolean);
  if (q) r.sort((a, b) => a.sc - b.sc);
  palItems = r.slice(0, q ? 40 : 60).map(x => x.it);
  palIdx = 0;
  $("#palList").innerHTML = palItems.length ? palItems.map((it, i) => '<li role="presentation"><button type="button" role="option" id="po' + i + '" data-pi="' + i + '" aria-selected="' + (i === 0) + '"><span class="pal-k">' + it.k + '</span><span class="pal-t">' + esc(it.t) + '</span><span class="pal-s">' + esc(it.s) + "</span></button></li>").join("") : '<li class="pal-empty">Nothing matches.</li>';
}
function palMove(d) {
  if (!palItems.length) return;
  palIdx = (palIdx + d + palItems.length) % palItems.length;
  $$("#palList [role=option]").forEach((b, i) => b.setAttribute("aria-selected", String(i === palIdx)));
  const b = $("#po" + palIdx); if (b) b.scrollIntoView({ block: "nearest" });
  $("#palIn").setAttribute("aria-activedescendant", "po" + palIdx);
}
function openPal() {
  if (palOpen) return;
  palOpen = true; palReturn = document.activeElement; hidePop();
  $("#pal").hidden = false; $("#palIn").value = ""; palRender(); $("#palIn").focus();
}
function closePal(restore) {
  if (!palOpen) return;
  palOpen = false; $("#pal").hidden = true;
  if (restore !== false && palReturn && palReturn.focus) try { palReturn.focus(); } catch (e) { /* element gone */ }
}
function palRun(i) {
  const it = palItems[i]; if (!it) return;
  closePal(false); it.run();
}

function initEvents() {
  document.addEventListener("click", e => {
    const t = e.target;
    const q = sel => t.closest && t.closest(sel);
    let b;
    if ((b = q(".ab"))) { e.preventDefault(); if (popFor === b && !pop.hidden) hidePop(); else showPop(b); return; }
    if ((b = q("[data-gl]"))) { openGloss(b.dataset.gl); return; }
    if (!q("#pop")) hidePop();
    if ((b = q("[data-copy]"))) { doCopy(b); return; }
    if ((b = q("[data-scen]"))) { S.an.sc = D.anatomy.scenarios.findIndex(x => x.id === b.dataset.scen); S.an.stage = 0; go("anatomy"); return; }
    if (q("[data-files-open]")) { go("upgrades"); requestAnimationFrame(() => scrollToEl($("#files"), "start")); return; }
    if (q("[data-tree-open]")) { go("formats"); requestAnimationFrame(() => scrollToEl($("#treeX"), "start")); return; }
    if (q("[data-all-open]")) { document.body.classList.add("allconn"); $("#allConn").setAttribute("aria-pressed", "true"); go("map"); return; }
    if ((b = q("[data-tx]"))) { S.tx.mode = b.dataset.tx; renderTreeX(); return; }
    if ((b = q("[data-txu]"))) { S.tx.unit = +b.dataset.txu; S.tx.sel = null; $("#treeX").innerHTML = ""; renderTreeX(); return; }
    if ((b = q("[data-txs]"))) { const v = b.dataset.txs; S.tx.sel = S.tx.sel === v ? null : v; renderTreeX(true); return; }
    if ((b = q("[data-ride]"))) { startTrack(b.dataset.ride); return; }
    if ((b = q("#allConn"))) { const on = !document.body.classList.contains("allconn"); document.body.classList.toggle("allconn", on); b.setAttribute("aria-pressed", String(on)); return; }
    if ((b = q("[data-view]"))) { go(b.dataset.view); return; }
    if ((b = q("[data-comp]"))) { selectComp(b.dataset.comp, "user"); return; }
    if ((b = q("[data-file]"))) { openFile(b.dataset.file); return; }
    if ((b = q("[data-file-open]"))) { S.repoFile = b.dataset.fileOpen; renderRepo(); return; }
    if ((b = q("[data-fold]"))) { const p = b.dataset.fold; S.repoClosed.has(p) ? S.repoClosed.delete(p) : S.repoClosed.add(p); renderRepo(); return; }
    if ((b = q("[data-track]"))) { startTrack(b.dataset.track); return; }
    if ((b = q("[data-jump]"))) { const [k, i] = b.dataset.jump.split(":"); if (S.track !== k) { S.track = k; S.step = 0; } pause(); goStep(+i, { force: true, animate: false }); return; }
    if ((b = q("[data-step]"))) { goStep(+b.dataset.step, { animate: true }); return; }
    if ((b = q("[data-act]"))) {
      const a = b.dataset.act;
      if (a === "prev") stepBy(-1); else if (a === "next") stepBy(1); else togglePlay();
      return;
    }
    if ((b = q("[data-tab]"))) { S.tab = b.dataset.tab; renderInspector(); return; }
    if ((b = q("[data-codefile]"))) { S.codeFile = b.dataset.codefile; renderInspector(); return; }
    if ((b = q("[data-fm]"))) {
      const jump = b.hasAttribute("data-jump-fm"); S.fm = b.dataset.fm; $("#files").innerHTML = filesHTML();
      if (jump || isMobile()) scrollToEl($(isMobile() ? ".fm-d" : ".fm"), "start");
      $('.fm-l [data-fm="' + S.fm + '"]').focus({ preventScroll: true }); return;
    }
    if ((b = q("[data-sort]"))) {                 // high to low, low to high, then back to the suggested order
      const c = b.dataset.sort, o = S.upSort, sel = b.closest("th") ? "th" : ".srt-sm";
      S.upSort = o.col !== c || !o.dir ? { col: c, dir: -1 } : o.dir < 0 ? { col: c, dir: 1 } : { col: "", dir: 0 };
      const st = $("#view-upgrades").scrollTop; renderUpgrades(); $("#view-upgrades").scrollTop = st;
      $("#view-upgrades " + sel + ' [data-sort="' + c + '"]').focus({ preventScroll: true }); return;
    }
    if ((b = q("[data-area]"))) { S.upArea = b.dataset.area; renderUpgrades(); return; }
    if ((b = q("[data-group]"))) { S.glossGroup = b.dataset.group; renderGlossary(); return; }
    if ((b = q("[data-ansc]"))) { stopAnatomy(); S.an.sc = +b.dataset.ansc; S.an.stage = 0; renderAnatomy(); return; }
    if ((b = q("[data-anstep]"))) { stopAnatomy(); anSet(+b.dataset.anstep, true); return; }
    if ((b = q("[data-an]"))) {
      const a = b.dataset.an;
      if (a === "play") anPlay(); else if (a === "step") { stopAnatomy(); anSet(S.an.stage + 1, true); } else { stopAnatomy(); anSet(0); }
      return;
    }
    if ((b = q("[data-pi]"))) { palRun(+b.dataset.pi); return; }
    if (q("#sheetClose") || q("#sheetBd")) { closeSheet(); return; }
    if (q("#pal") && !q(".pal-box")) { closePal(); return; }
    if (q("#palBtn")) { openPal(); return; }
  });
  // acronym hover on fine pointers
  document.addEventListener("mouseover", e => {
    if (!finePointer()) return;
    const b = e.target.closest && e.target.closest(".ab");
    if (b) { clearTimeout(popHide); clearTimeout(popTimer); popTimer = setTimeout(() => showPop(b), 120); }
    else if (e.target.closest && e.target.closest("#pop")) clearTimeout(popHide);
  });
  document.addEventListener("mouseout", e => {
    if (!finePointer()) return;
    const from = e.target.closest && e.target.closest(".ab, #pop");
    if (!from) return;
    clearTimeout(popTimer); clearTimeout(popHide);
    popHide = setTimeout(hidePop, 240);
  });
  document.addEventListener("focusin", e => { const b = e.target.closest && e.target.closest(".ab"); if (b && finePointer()) showPop(b); });
  document.addEventListener("input", e => {
    if (e.target.id === "glQ") { S.glossQ = e.target.value; renderGlossary(); }
    if (e.target.id === "palIn") palRender();
  });
  $("#palIn").addEventListener("keydown", e => {
    if (e.key === "ArrowDown") { e.preventDefault(); palMove(1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); palMove(-1); }
    else if (e.key === "Enter") { e.preventDefault(); palRun(palIdx); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closePal(); }
  });
  document.addEventListener("keydown", e => {
    const mod = e.metaKey || e.ctrlKey, t = e.target;
    if (mod && e.key.toLowerCase() === "k") { e.preventDefault(); palOpen ? closePal() : openPal(); return; }
    if (palOpen) return;
    const typing = t.matches && t.matches("input,textarea,select,[contenteditable=true]");
    if (e.key === "/" && !typing && !mod) { e.preventDefault(); openPal(); return; }
    if (e.key === "Escape") {
      if (!pop.hidden) { hidePop(); return; }
      if (S.sheet) { closeSheet(); return; }
      if (S.view === "map" && S.sel && S.selBy === "user") clearSel();
      return;
    }
    if (S.view !== "map" || typing || mod || e.altKey) return;
    if (e.key === "ArrowRight") { e.preventDefault(); stepBy(1); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); stepBy(-1); }
    else if (e.key === " " && !(t.closest && t.closest("button,a,[role=button],[role=tab],summary"))) { e.preventDefault(); togglePlay(); }
  });
  window.addEventListener("hashchange", fromHash);
  window.addEventListener("scroll", () => { if (!pop.hidden && !finePointer()) hidePop(); }, true);
  const onMQ = () => {
    renderPlayer(); renderInspector(); renderVmap(); closeSheet();
    if (!isMobile()) { $("#sheetBd").hidden = true; requestAnimationFrame(() => { if (!S.zoom.user) fitMap(); }); }
  };
  mobileMQ.addEventListener ? mobileMQ.addEventListener("change", onMQ) : mobileMQ.addListener(onMQ);
  if (window.ResizeObserver) new ResizeObserver(updatePlayerVar).observe($("#player"));
  // export hook for the host: one row per component
  addEventListener("claude:export", e => {
    try {
      const rows = D.components.map(c => ({
        tier: c.t + " · " + TIER[c.t].n, name: c.n, what_it_is: c.one, why: c.why, how: c.how.join(" "),
        upstream_repo: c.up ? "github.com/" + c.up.repo + " (" + c.up.lic + ")" : "", project_files: c.files.join(", ")
      }));
      e.detail.setRows("#mapTile", rows);
    } catch (err) { /* host did not supply setRows */ }
  });
}

/* ---- drag, or use arrow keys, to resize the details panel ---- */
function initSplitter() {
  const sp = $("#splitter"), root = document.documentElement, KEY = "ngont-panel";
  const limits = () => [300, Math.max(300, Math.min(900, window.innerWidth - 640))];
  const width = () => $("#inspector").getBoundingClientRect().width;
  const aria = w => { const l = limits(); sp.setAttribute("aria-valuemin", l[0]); sp.setAttribute("aria-valuemax", l[1]); sp.setAttribute("aria-valuenow", Math.round(w)); };
  const save = w => { try { w ? localStorage.setItem(KEY, Math.round(w)) : localStorage.removeItem(KEY); } catch (e) { /* storage blocked */ } };
  const set = w => { const l = limits(); w = clamp(w, l[0], l[1]); root.style.setProperty("--insp-w", w + "px"); aria(w); return w; };
  const reset = () => { root.style.removeProperty("--insp-w"); save(0); aria(width()); };
  let want = 0;
  try { want = +localStorage.getItem(KEY) || 0; } catch (e) { /* storage blocked */ }
  if (want) set(want);
  sp.addEventListener("pointerdown", e => {
    if (e.button) return;
    e.preventDefault(); sp.setPointerCapture(e.pointerId); sp.focus({ preventScroll: true });
    const x0 = e.clientX, w0 = width(); let moved = false;
    document.body.classList.add("splitting");
    const move = ev => { moved = true; want = set(w0 + x0 - ev.clientX); };
    const end = () => { document.body.classList.remove("splitting"); sp.removeEventListener("pointermove", move); if (moved) save(want); };
    sp.addEventListener("pointermove", move);
    sp.addEventListener("lostpointercapture", end, { once: true });
  });
  sp.addEventListener("dblclick", () => { want = 0; reset(); });
  sp.addEventListener("keydown", e => {
    const step = { ArrowLeft: 24, ArrowRight: -24 }[e.key], l = limits();
    if (!step && !["Home", "End", "Enter"].includes(e.key)) return;
    e.preventDefault(); e.stopPropagation();                       // the map also listens for arrow keys
    if (e.key === "Enter") { want = 0; reset(); return; }
    want = set(step ? width() + step : e.key === "Home" ? l[0] : l[1]); save(want);
  });
  window.addEventListener("resize", () => { if (want) set(want); });
}

function init() {
  $("#tabs").innerHTML = VIEWS.map(v => '<button type="button" role="tab" data-view="' + v[0] + '" aria-selected="false">' + v[1] + "</button>").join("");
  const mac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "");
  $("#palBtn kbd").textContent = mac ? "⌘K" : "Ctrl K";
  buildMap(); initMapInteraction(); initSplitter(); renderPlayer(); renderInspector(); renderVmap(); initEvents();
  fromHash();
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => { // re-measure station widths once webfonts are in
    buildMap(); fitIfNeeded();
  });
}
function fitIfNeeded() { if (!S.zoom.user && S.view === "map") fitMap(); }

if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
