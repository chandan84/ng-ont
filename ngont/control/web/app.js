// Control plane. Text always enters the page as text, never as HTML.
import { marble, paused } from "./marble.js";
const $ = (s) => document.querySelector(s), paper_ = marble();
export function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k in el && k !== "list" && typeof v !== "string") el[k] = v;
    else if (v != null && v !== false) el.setAttribute(k === "cls" ? "class" : k, v);
  }
  el.append(...kids.flat(9).filter((x) => x != null && x !== false).map((x) => (x instanceof Node ? x : String(x))));
  return el;
}
let me, conf, timer;
function toast(text, bad) {
  const t = $("#toast"); t.textContent = text; t.className = bad ? "bad" : ""; t.hidden = false;
  clearTimeout(timer); timer = setTimeout(() => (t.hidden = true), bad ? 9000 : 4000);
}
async function api(path, method = "GET", body) {
  const opt = { method, headers: { "x-ngont": "1" } };
  if (body instanceof FormData) opt.body = body;
  else if (body) { opt.body = JSON.stringify(body); opt.headers["content-type"] = "application/json"; }
  const r = await fetch("/api" + path, opt), data = await r.json().catch(() => ({}));
  if (r.ok) return data;
  if (r.status === 401 && me) { me = null; boot(); }
  const d = data.detail;
  throw new Error(Array.isArray(d) ? d.map((x) => `${x.loc.at(-1)}: ${x.msg}`).join("\n") : d || `The server answered ${r.status}.`);
}
const act = (fn) => async (e) => {
  e?.preventDefault?.(); const b = e?.submitter || e?.currentTarget; if (b) b.disabled = true;
  try { await fn(e); } catch (x) { toast(x.message, true); } finally { if (b) b.disabled = false; }
};
const can = (p) => me.can.includes(p);
const when = (s) => (s ? new Date(s).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "");
const label = (s) => String(s).replaceAll("_", " ");
const byline = (by) => { const m = /^(token|widget):\d+:(.+)$/.exec(by); return !m ? (by === "system" ? "the nightly run" : by) : m[1] === "token" ? `${m[2]} (a program)` : `${m[2]} (through the chat widget)`; };
const tag = (s) => h("span", { cls: "tag " + s }, label(s));
const head = (title, text, ...right) => h("div", { cls: "head" }, h("div", {}, h("h1", {}, title), text && h("p", {}, text)), h("div", { cls: "row" }, right));
const tile = (title, ...kids) => h("section", {}, title && h("h2", {}, title), kids);
const field = (name, text, props = {}, tagName = "input", ...kids) => h("label", {}, text, h(tagName, { name, ...props }, kids));
const pick = (name, text, options, value) => field(name, text, {}, "select", options.map((o) => h("option", { value: o[0] ?? o, selected: (o[0] ?? o) === value }, o[1] ?? label(o))));
const btn = (text, fn, cls = "") => h("button", { cls: "btn " + cls, type: "button", onclick: act(fn) }, text);
const values = (f) => Object.fromEntries(new FormData(f));
const table = (cols, rows, empty) => rows.length ? h("div", { cls: "scroll" }, h("table", {}, h("thead", {}, h("tr", {}, cols.map((c) => h("th", {}, c)))),
  h("tbody", {}, rows.map((r) => h("tr", {}, r.map((c) => h("td", {}, c))))))) : h("p", { cls: "muted" }, empty);
function dialog(title, form, save, text = "Save") {
  const d = h("dialog", { onclose: () => d.remove() }, h("form", { onsubmit: act(async (e) => { await save(values(e.target)); d.close(); }) }, h("h2", {}, title), form,
    h("div", { cls: "row" }, h("button", { cls: "btn" }, text), h("button", { cls: "btn ghost", type: "button", onclick: () => d.close() }, "Cancel"))));
  document.body.append(d); d.showModal();
}
const askReason = (title, save, text) => dialog(title, field("reason", "Reason (kept in the audit log)", { required: true, minlength: 3 }, "textarea"), (v) => save(v.reason), text);

const NAMES = { lob: "Line of business", max_days: "Limit", counted_from: "Counted from", effective_from: "Applies from", cites_code: "Denial code", codes: "Denial code", requires_auth: "Prior authorization", procedures: "Procedures", columns: "Database columns", uses_column: "Database columns", mentions: "Mentions", language: "Language", implements: "Carries out" };
const KINDS = { Step: "Policy step", FilingLimit: "Filing limit", Term: "Term", Role: "Role", CodeUnit: "Code", Link: "Link" };
const plain = (k, v) => { v = [v].flat().filter((x) => x !== "" && x != null).map(String); if (k === "requires_auth") return v[0] === "true" ? "Needed" : v[0] === "false" ? "Not needed" : ""; if (k === "max_days") return v[0] ? v[0] + " days" : ""; if (/codes?$/.test(k)) return v.map((x) => "CARC " + x).join(", ");
  if (k === "procedures") return v.map((x) => x.replace("/", " ").toUpperCase()).join(", "); if (k === "mentions") return v.map((x) => x.replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase()).join(", "); return v.map((x) => (/^[a-z_ ]+$/.test(x) ? x[0].toUpperCase() + label(x).slice(1) : x)).join(", "); };
const place = (src) => { const m = /^(\S+) v(\S+) §(.*?) chars [\d-]+$/.exec(src); return m ? `${m[1]} version ${m[2]}, ${m[3]}` : src; };
const details = (f, was = {}) => { const rows = [...new Set([...Object.keys(f), ...Object.keys(was)])].map((k) => [k, plain(k, f[k]), k in was ? plain(k, was[k]) || "not stated" : null]).filter(([, v, w]) => v || w);
  return rows.length ? h("dl", { cls: "fields" }, rows.map(([k, v, w]) => [h("dt", {}, NAMES[k] || label(k)), h("dd", {}, w != null ? [h("del", {}, w), " ", h("mark", {}, v || "not stated")] : v)])) : null; };
const signed = (by, at) => by ? `Approved by ${by}${at ? ", " + new Date(at).toLocaleDateString([], { dateStyle: "medium" }) : ""}` : "";
// The source beside the rule: the reviewer compares two texts, so they sit next to each other.
const paper = (f) => { const m = /^(\S+) v(\S+)/.exec(f.source); return h("div", { cls: "paper" }, h("header", {}, m ? `${m[1]} version ${m[2]}` : "Source", h("span", {}, f.evidence.heading)), h("p", { tabIndex: 0 }, f.evidence.before, h("mark", {}, f.evidence.quote), f.evidence.after)); };
const cards = (rows) => h("ul", { cls: "queue" }, rows.map((c) => h("li", {}, h("a", { href: "#reviews/" + c.id }, h("div", {}, h("b", {}, c.title), h("span", {}, c.risk === "high" ? "Can alter how claims are decided" : "Does not alter how claims are decided")), h("span", { cls: "by" }, `${byline(c.created_by)}, ${when(c.at)}`), h("span", { cls: "go" }, c.waits_for_you ? "Review" : "Open")))));
const changes = (rows, empty) => table(["Change", "Risk", "Status", "By", "Created"], rows.map((c) => [h("a", { href: "#reviews/" + c.id }, c.title), tag(c.risk), tag(c.status), byline(c.created_by), when(c.at)]), empty);

const pages = {
  async overview() {
    const [o, queue] = await Promise.all([api("/overview"), api("/changes?status=in_review")]), mine = queue.filter((c) => c.waits_for_you), bad = [];
    const answered = o.chat.answered || 0, asked = answered + (o.chat.no_rule || 0);
    if (o.failed_changes) bad.push(h("a", { cls: "alert", href: "#reviews" }, h("b", {}, o.failed_changes === 1 ? "An approved change did not go live." : `${o.failed_changes} approved changes did not go live.`), " Open it and try again."));
    if (o.jobs_failed) bad.push(h("a", { cls: "alert", href: "#sources" }, h("b", {}, o.jobs_failed === 1 ? "A source could not be read." : `${o.jobs_failed} sources could not be read.`), " See why."));
    const line = (name, v, to) => h("div", {}, h("dt", {}, h("a", { href: "#" + to }, name)), h("dd", {}, v));
    const count = (n) => `${n} ${n === 1 ? "change needs" : "changes need"} `;
    const title = mine.length ? [count(mine.length), h("mark", {}, "your decision")] : queue.length ? "Nothing needs you right now" : o.release ? "All approved rules are live" : "Start with one policy document";
    const text = mine.length ? "" : queue.length ? `${queue.length} ${queue.length === 1 ? "change is" : "changes are"} waiting for someone else.` : o.release ? "Nothing is waiting for review." : "Claude reads it and lists the rules it found. You check them against the source, and nothing goes live until you approve.";
    return [head(title, text, !o.release && !queue.length && can("submit") ? h("a", { cls: "btn", href: "#sources" }, "Add a document") : null),
      h("div", { cls: "stack" }, bad.length ? h("div", { cls: "alerts" }, bad) : null, queue.length ? cards(mine.length ? mine : queue) : null,
        tile("In force now", h("dl", { cls: "now" }, line("Policy steps", o.facts.Step || 0, "rules"), line("Filing limits", o.facts.FilingLimit || 0, "rules"), line("Documents and code", o.documents, "documents"),
          line("Open tickets", o.tickets, "tickets"), line("Claude spend this month", `$${o.spent} of $${o.budget}`, "governance"), line("Chat answers with a source", asked ? `${answered} of ${asked}` : "none yet", "chat"))),
        o.quality.length ? tile("What reviewers kept", h("p", { cls: "muted" }, "Rules that reviewers accepted, out of all that Claude read. Rules it missed are not counted here."),
          table(["Prompt version", "Kept", "Read"], o.quality.map((q) => [q.prompt, `${q.accepted} (${q.total ? Math.round(100 * q.accepted / q.total) : 0}%)`, q.total]), "")) : null)];
  },
  async reviews() {
    const rows = await api("/changes"), open = rows.filter((c) => c.status === "in_review"), mine = open.filter((c) => c.waits_for_you), others = open.filter((c) => !c.waits_for_you), done = rows.filter((c) => c.status !== "in_review");
    return [head("Reviews", "Nothing goes live until it is approved here."), h("div", { cls: "stack" },
      tile("Waiting for you", mine.length ? cards(mine) : h("p", { cls: "muted" }, "Nothing needs your decision.")), others.length ? tile("Waiting for someone else", cards(others)) : null, done.length ? tile("Decided", changes(done, "")) : null)];
  },
  async change(id) {
    const c = await api("/changes/" + id), open = c.status === "in_review", out = new Map(Object.entries(c.rejected)), edit = open && can("approve");
    const items = c.kind === "links" ? c.payload.rows.map((r, i) => ({ iri: String(i), type: "Link", text: Object.values(c.payload.file === "service_codes.tsv" ? { a: `${r.code_system.toUpperCase()} ${r.code}`, b: "covers", c: r.step_id } : { a: r.subject_id, b: r.predicate_id, c: r.object_id }).join(" "),
      source: [r.confidence && `confidence ${r.confidence}`, r.comment].filter(Boolean).join(", "), fields: {}, known: false })) : c.facts;
    const isNew = (f) => c.kind === "links" || !f.known || Object.keys(f.was || {}).length, fresh = items.filter(isNew), same = items.filter((f) => !isNew(f));
    const some = (n, one, many) => n ? `${n} ${n === 1 ? one : many}` : null, news = items.filter((f) => !f.known).length, gone = c.removed_rules.length;
    const effect = c.kind === "links" ? `${items.length} ${items.length === 1 ? "link" : "links"} to check.` : [some(news, "rule is new", "rules are new"), some(fresh.length - news, "rule changes", "rules change"), some(gone, "live rule disappears", "live rules disappear"), some(same.length, "stays the same", "stay the same")].filter(Boolean).join(", ") + ".";
    const save = btn("Save selection", async () => { await api(`/changes/${id}/selection`, "POST", { rejected: Object.fromEntries(out) }); toast("Selection saved. Review it once more, then approve."); show(); });
    save.hidden = true;
    const comment = h("input", { name: "comment", "aria-label": "Comment", placeholder: "Comment, needed to reject" });
    const decide = (verdict) => async () => {
      if (!save.hidden) throw new Error("Save your selection first.");
      const r = await api(`/changes/${id}/decide`, "POST", { verdict, content_sha: c.content_sha, comment: comment.value });
      toast(r.status === "published" ? "Live now." : r.status === "rejected" ? "Rejected." : `Approved. It needs ${r.needed - r.approvals} more.`); show();
    };
    const fact = (f) => {
      const box = h("div", { cls: "fact" + (out.has(f.iri) ? " out" : "") + (f.evidence ? "" : " solo") }, h("div", {}, h("div", { cls: "row" }, h("span", { cls: "tag" }, KINDS[f.type] || f.type), c.kind === "links" ? null : !f.known ? h("span", { cls: "tag in_review" }, "New") : Object.keys(f.was || {}).length ? h("span", { cls: "tag high" }, "Changed") : null,
        edit && items.length > 1 ? h("label", { cls: "check" }, h("input", { type: "checkbox", checked: !out.has(f.iri), onchange: (e) => { e.target.checked ? out.delete(f.iri) : out.set(f.iri, "left out by reviewer"); box.classList.toggle("out", !e.target.checked); save.hidden = false; } }), "Include") : null),
        h("p", { cls: "txt" }, f.text), details(f.fields, f.was), f.evidence ? null : h("p", { cls: "muted" }, f.source)), f.evidence ? paper(f) : null);
      return box;
    };
    const lines = [...c.diff.removed.map((x) => h("div", { cls: "r" }, "− " + x)), ...c.diff.added.map((x) => h("div", { cls: "a" }, "+ " + x))];
    return [head(c.title, [h("b", {}, effect[0].toUpperCase() + effect.slice(1)), c.reason ? ` Reason: ${c.reason}` : "", h("br"), `Submitted by ${byline(c.created_by)}, ${when(c.at)}`], open ? null : tag(c.status)),
      h("div", { cls: "stack" }, c.error ? tile("It did not go live", h("p", { cls: "err" }, c.error)) : null,
        c.payload.unread?.length ? tile("Not read, so check it yourself", h("ul", {}, c.payload.unread.map((x) => h("li", {}, x)))) : null,
        c.removed_rules.length ? tile(gone === 1 ? "This live rule would disappear" : `These ${gone} live rules would disappear`, h("ul", {}, c.removed_rules.map((f) => h("li", { cls: "fact solo gone" }, h("div", {}, h("p", { cls: "txt" }, f.text || f.id), h("p", { cls: "muted" }, f.source)))))) : null,
        items.length ? h("section", {}, h("div", {}, fresh.map(fact)), same.length ? h("details", { open: !fresh.length }, h("summary", {}, `${same.length} ${same.length === 1 ? "rule stays" : "rules stay"} the same`), same.map(fact)) : null, save) : null,
        (c.payload.skipped_sql?.length || c.payload.too_big?.length || c.payload.parse_errors) ? tile("Code that could not be read", h("p", {}, [...c.payload.skipped_sql, ...c.payload.too_big].join(", ") || `${c.payload.parse_errors} parse errors`)) : null,
        lines.length ? tile(null, h("details", {}, h("summary", {}, `Technical difference, ${lines.length} lines`), h("div", { cls: "diff" }, lines))) : null,
        c.reviews.length ? tile("Decisions so far", table(["Who", "Decision", "When", "Comment"], c.reviews.map((r) => [r.reviewer, r.verdict === "approve" ? "Approved" + (r.mode === "single" ? ", single-person mode" : "") + (r.counts ? "" : ", but the content changed since") : "Rejected", when(r.at), r.comment]), "")) : null,
        ["failed", "publishing"].includes(c.status) && can("approve") ? [btn("Try to publish again", async () => { await api(`/changes/${id}/publish`, "POST"); toast("Live now."); show(); }), c.status === "failed" ? btn("Close without publishing", async () => { const why = prompt("Why is it closed?"); if (!why) return; await api(`/changes/${id}/decide`, "POST", { verdict: "reject", content_sha: c.content_sha, comment: why }); toast("Closed."); show(); }, "ghost") : null] : null),
      open ? h("section", { cls: "decide", "aria-label": "Decision" }, h("div", {}, h("b", {}, `${c.approvals} of ${c.needed} ${c.needed === 1 ? "approval" : "approvals"}`), h("span", {}, !c.may_approve && can("approve") ? "You made this change, so someone else must approve it." : c.mode === "single" ? "Single-person mode: your approval is enough and stays marked." : c.risk === "high" ? "It can alter how claims are decided, so two people must approve." : c.needed === 2 ? "Its author is not proven here, so two people must approve." : "One approval is enough.")),
        c.may_approve ? [comment, h("div", { cls: "row" }, btn("Reject", decide("reject"), "bad"), btn("Approve", decide("approve")))] : null) : null];
  },
  async rules() {
    const list = h("div", { "aria-live": "polite" }), q = h("input", { name: "q", type: "search", "aria-label": "Search the rules", placeholder: "Try MRI, CARC 197 or 72148", autocomplete: "off" }), kind = h("select", { name: "type", "aria-label": "Kind of rule" }, [["", "Every kind"], ["Step", "Policy steps"], ["FilingLimit", "Filing limits"], ["Term", "Terms"], ["Role", "Roles"], ["CodeUnit", "Code"]].map((o) => h("option", { value: o[0] }, o[1])));
    let wait; q.oninput = () => { clearTimeout(wait); wait = setTimeout(() => load().catch((e) => toast(e.message, true)), 220); }; kind.onchange = () => q.oninput();
    const form = h("form", { cls: "search", onsubmit: act(load) }, q, kind);
    const amend = (f) => dialog("Suggest a change", [h("p", { cls: "muted" }, f.source), field("text", "Text", {}, "textarea", f.text),
      f.type === "Step" ? [pick("requires_auth", "Needs prior authorization", [["", "not stated"], ["true", "yes"], ["false", "no"]], f.requires_auth == null ? "" : String(f.requires_auth)), field("cites_code", "Denial codes, separated by commas", { value: f.codes.join(", ") })]
        : [field("max_days", "Days", { type: "number", min: 1, value: f.max_days }), field("effective_from", "First date of service", { type: "date", value: f.effective_from })],
      field("reason", "Why", { required: true, minlength: 3 }, "textarea")], async (v) => {
      const b = { fact: f.id, reason: v.reason }; if (v.text !== f.text) b.text = v.text;
      if (v.requires_auth && v.requires_auth !== String(f.requires_auth)) b.requires_auth = v.requires_auth === "true";
      if (v.cites_code !== undefined && v.cites_code !== f.codes.join(", ")) b.cites_code = v.cites_code.split(",").map((x) => x.trim()).filter(Boolean);
      if (v.max_days && v.max_days !== f.max_days) b.max_days = +v.max_days; if (v.effective_from && v.effective_from !== f.effective_from) b.effective_from = v.effective_from;
      location.hash = "reviews/" + (await api("/amend", "POST", b)).change; }, "Send for review");
    const codes = (f) => dialog("Link procedure codes", [h("p", {}, f.text), pick("system", "Code system", ["cpt", "hcpcs"]), field("codes", "Codes, separated by commas", { required: true })],
      async (v) => { location.hash = "reviews/" + (await api("/procedures", "POST", { fact: f.id, system: v.system, codes: v.codes.split(",").map((x) => x.trim()).filter(Boolean) })).change; }, "Send for review");
    async function load() {
      const r = await api("/rules?" + new URLSearchParams(values(form)));
      list.replaceChildren(...(r.rules.length ? r.rules.map((f) => h("article", { cls: "fact rule" }, h("div", {}, h("p", { cls: "txt" }, f.text || f.id), h("p", { cls: "muted" }, `${KINDS[f.type]} from ${place(f.source)}`), h("p", { cls: "muted" }, signed(f.approved_by, f.approved_at)),
        h("div", { cls: "row" }, ["Step", "FilingLimit"].includes(f.type) ? btn("Suggest a change", () => amend(f), "ghost small") : null, f.type === "Step" && can("submit") ? btn("Link procedure codes", () => codes(f), "ghost small") : null)),
        details({ requires_auth: f.requires_auth, max_days: f.max_days, lob: f.lob, counted_from: f.counted_from, effective_from: f.effective_from, codes: f.codes, procedures: f.procedures, columns: f.columns }))) : [h("p", { cls: "empty" }, q.value ? `No live rule matches “${q.value}”.` : "No rule is live yet.")]));
    }
    await load();
    return [head("What is the rule?", "Only approved rules that are in force now."), h("section", {}, form, list, h("p", { cls: "muted" }, "Download the ", h("a", { href: "/api/release/ontology.ttl" }, "live rules"), " or the ", h("a", { href: "/api/release/ontology.trig" }, "full history"), " as RDF files."))];
  },
  async documents() {
    const rows = await api("/documents"), docs = Map.groupBy ? Map.groupBy(rows, (d) => d.doc) : rows.reduce((m, d) => m.set(d.doc, [...(m.get(d.doc) || []), d]), new Map());
    const send = (path, title, body) => askReason(title, async (reason) => { location.hash = "reviews/" + (await api(path, "POST", { ...body, reason })).change; }, "Send for review");
    const old = (d) => [d.version, tag(d.status), d.approved_by, when(d.approved_at), /^\d+(\.\d+)*$/.test(d.version) && can("submit") ? btn("Bring back", () => send("/restore", `Bring back ${d.doc} version ${d.version}?`, { doc_id: d.doc, version: d.version }), "ghost small") : null];
    return [head("Documents", "Which version of each document is in force. If a version turns out wrong, bring an earlier one back."), docs.size ? h("div", {}, [...docs].map(([doc, all]) => { const now = all.find((d) => d.status === "current"), rest = all.filter((d) => d !== now);
      return h("article", { cls: "doc" }, h("div", { cls: "row spread" }, h("div", {}, h("h2", {}, doc), now ? h("p", {}, h("b", {}, h("mark", {}, `Version ${now.version.slice(0, 12)}`), " is in force"), h("br"), h("span", { cls: "muted" }, signed(now.approved_by, now.approved_at))) : h("p", { cls: "muted" }, "Retired. None of its rules are in force.")),
        now && can("submit") ? btn("Retire", () => send("/retire", `Retire ${doc}?`, { doc_id: doc }), "ghost small") : null),
        rest.length ? h("details", { open: !now }, h("summary", {}, `${rest.length} earlier ${rest.length === 1 ? "version" : "versions"}`), table(["Version", "Status", "Approved by", "When", ""], rest.map(old), "")) : null); })) : h("p", { cls: "empty" }, "Nothing is published yet.")];
  },
  async gaps() {
    const rows = await api("/gaps"), part = (f) => f ? [h("div", {}, f.text), h("div", { cls: "muted" }, place(f.source))] : h("span", { cls: "err" }, "Missing");
    const open = rows.filter((g) => g.status !== "linked"), linked = rows.filter((g) => g.status === "linked"), t = (list) => table(["Denial code", "Policy", "Code", "Status"], list.map((g) => ["CARC " + g.code, part(g.policy), part(g.unit), tag(g.status)]), "");
    return [head(open.length ? [`${open.length} ${open.length === 1 ? "place" : "places"} where `, h("mark", {}, "policy and code differ")] : rows.length ? "Every denial code has policy and code" : "Policy and code", rows.length ? "A linked pair means a person approved the link. It does not prove that the code is correct." : "Compare what the policy says with what the code does. Read a code repository under Sources to begin."),
      h("div", { cls: "stack" }, open.length ? tile(null, t(open)) : null, linked.length ? tile("Linked", t(linked)) : null)];
  },
  async sources() {
    const [cons, jobs] = await Promise.all([api("/connectors"), api("/jobs")]);
    const file = h("input", { type: "file", name: "file", required: true, accept: ".pdf,.docx,.pptx,.xlsx,.csv,.md,.txt,.html" }), name = h("b", {}, "Drop a policy document here, or choose a file"), rest = h("div", { cls: "stack", hidden: true });
    file.onchange = () => { const f = file.files[0]; if (!f) return; name.textContent = f.name; rest.hidden = false; const stem = f.name.replace(/\.[^.]+$/, ""), m = /^(.*?)[ _-]*v(?:ersion)?[ _-]?(\d+(?:\.\d+)*)$/i.exec(stem), set = (k, v) => { const e = up.elements[k]; e.value ||= v; };
      set("doc_id", (m ? m[1] : stem).trim().replace(/[^\w.-]+/g, "-")); if (m) set("version", m[2]); (m ? up.querySelector("button") : up.elements.version).focus(); };
    const drop = h("label", { cls: "drop" }, file, name, h("span", {}, "PDF, Word, PowerPoint, Excel, Markdown, text or HTML. No patient data.")); for (const [e, on] of [["dragover", true], ["dragleave", false], ["drop", false]]) drop.addEventListener(e, () => drop.classList.toggle("over", on));
    rest.append(h("div", { cls: "two" }, field("doc_id", "Document ID", { required: true, placeholder: "SOP-PA-003" }), field("version", "Version", { required: true, placeholder: "3" })), h("button", { cls: "btn" }, "Read this document"));
    const up = h("form", { cls: "narrow", onsubmit: act(async (e) => { await api("/upload", "POST", new FormData(e.target)); toast("Claude is reading it. The result appears below."); show(); }) }, drop, rest);
    const add = (kind) => dialog("Add " + label(kind), [field("name", "Name", { required: true }),
      kind === "confluence" ? [field("url", "Site address", { required: true, placeholder: "https://company.atlassian.net" }), field("user", "Login email", { required: true }), field("pages", "Page IDs, separated by commas", { required: true })]
        : kind === "git" ? [field("url", "Repository address", { required: true, placeholder: "https://github.com/company/um-edits" }), field("branch", "Branch", { value: "main" }), field("dialect", "SQL dialect", { value: "oracle" }), field("database", "Database name in rules", { value: "oracle" })]
          : [pick("engine", "Engine", [["pg", "Postgres"], ["oracle", "Oracle"], ["mysql", "MySQL"], ["mssql", "SQL Server"]]), field("schema", "Schema (optional)")],
      field("secret", "Name of the secret that holds the login", { placeholder: "ngont-src-…", required: kind === "database" }), h("label", { cls: "check" }, h("input", { type: "checkbox", name: "nightly" }), "Read every night")],
      async (v) => { const { name, secret, nightly, ...config } = v; if (config.pages) config.pages = config.pages.split(",").map((x) => x.trim()); await api("/connectors", "POST", { kind, name, secret, nightly: !!nightly, config }); toast("Added."); show(); }, "Add");
    const res = (j) => j.error ? h("span", { cls: "err" }, j.error) : j.result.change ? h("a", { href: "#reviews/" + j.result.change }, "Review what it found") : j.status === "done" ? Object.entries(j.result).filter(([, v]) => typeof v !== "object").map(([k, v]) => `${label(k)}: ${v}`).join(", ") || h("a", { href: "#reviews" }, "See reviews") : "";
    if (jobs.some((j) => ["queued", "running"].includes(j.status) && !j.stuck)) setTimeout(() => location.hash.slice(1) === "sources" && !$("dialog") && !$("input[type=file]")?.value && show(), 4000);
    return [head("Add a source", "Claude reads it and lists the rules it finds. They wait for review before they go live."), h("div", { cls: "stack" }, can("submit") ? up : null,
      tile("Connected systems", table(["Name", "Kind", "Nightly", ""], cons.map((c) => [c.name, label(c.kind), c.nightly ? "yes" : "no", h("div", { cls: "row" }, can("submit") ? btn("Read now", async () => { await api(`/connectors/${c.id}/run`, "POST"); toast("Reading started."); show(); }, "small") : null,
        c.kind === "database" && can("submit") ? btn("Match terms to columns", async () => { await api("/columns/" + c.config.engine, "POST"); toast("Matching started."); show(); }, "ghost small") : null,
        can("manage") ? btn("Remove", async () => { if (confirm(`Remove ${c.name}?`)) { await api("/connectors/" + c.id, "DELETE"); show(); } }, "ghost small") : null)]), "No wiki, repository or database is connected."),
        can("manage") ? h("div", { cls: "row" }, btn("Add wiki", () => add("confluence"), "ghost"), btn("Add code", () => add("git"), "ghost"), btn("Add database", () => add("database"), "ghost")) : null),
      jobs.length ? tile("Recent reading", table(["Source", "Status", "Result", "Started", ""], jobs.map((j) => [j.title, tag(j.stuck ? "stopped" : j.status), res(j), when(j.at), (j.status === "failed" || j.stuck) && can("submit") ? btn("Run again", async () => { await api(`/jobs/${j.id}/retry`, "POST"); show(); }, "ghost small") : null]), "")) : null)];
  },
  async chat() { return [head("Ask about a rule", "The same chat your staff see. It answers from live rules only."), h("iframe", { cls: "chat", src: "/widget", title: "Rules chat" })]; },
  async tickets() {
    const rows = await api("/tickets");
    return [head(rows.some((t) => t.status === "open") ? [`${rows.filter((t) => t.status === "open").length} open `, h("mark", {}, "to look at")] : "No open tickets", "Chat answers that staff flagged, and database changes that touch live rules."), h("div", { cls: "stack" }, rows.length ? rows.map((t) => tile(null, h("div", { cls: "row" }, tag(t.status), h("h2", {}, t.title)), h("p", { cls: "muted" }, `${byline(t.created_by)}, ${when(t.at)}`),
      t.kind === "chat" ? [h("p", {}, h("b", {}, "Question: "), t.detail.question), h("p", {}, h("b", {}, "Answer: "), t.detail.answer), h("p", {}, h("b", {}, "Comment: "), t.detail.comment)]
        : table(["Column", "Change", "Rules", "Code"], t.detail.changes.map((c) => [c.column, c.change, c.steps.join("; "), c.code.join("; ")]), ""),
      t.status === "open" && (can("submit") || can("approve")) ? btn("Close", () => dialog("Close ticket", field("resolution", "What was done", { required: true, minlength: 3 }, "textarea"), async (v) => { await api(`/tickets/${t.id}/resolve`, "POST", v); show(); }, "Close ticket"), "ghost small") : t.resolution ? h("p", {}, `${t.resolved_by}: ${t.resolution}`) : null)) : null)];
  },
  async governance() {
    const [s, usage] = await Promise.all([api("/settings"), api("/usage")]), boss = can("manage");
    const [users, tokens, sites] = boss ? await Promise.all([api("/users"), api("/tokens"), api("/sites")]) : [[], [], []];
    const set = (k, v, title) => askReason(title, async (reason) => { await api("/settings/" + k, "PUT", { value: v, reason }); me = await api("/me"); toast("Saved."); show(); });
    const flip = (k, text) => h("div", { cls: "set" }, text, tag(s[k] ? "on" : "off"), boss ? btn(s[k] ? "Switch off" : "Switch on", () => set(k, !s[k], `${text}: switch ${s[k] ? "off" : "on"}`), "ghost small") : null);
    const num = (k, text) => h("div", { cls: "set" }, text, h("b", {}, s[k]), boss ? btn("Change", () => dialog(text, [field("value", text, { type: "number", min: 0, value: s[k], required: true }), field("reason", "Reason", { required: true, minlength: 3 })], async (v) => { await api("/settings/" + k, "PUT", { value: +v.value, reason: v.reason }); show(); }), "ghost small") : null);
    const secret = (title, value) => dialog(title, [h("p", {}, "Copy it now. It is not shown again."), h("code", {}, value)], async () => {}, "Done");
    const single = s.approval_mode === "single";
    return [head(single ? [h("mark", {}, "One person"), " can approve a change"] : "Two people approve what matters", single ? "Single-person mode is on, also for your own changes. Each such approval is marked for good." : "Changes that can alter claim decisions need two approvals, the rest need one. Nobody approves their own change.", boss ? btn(single ? "Go back to two people" : "Use single-person mode", () => set("approval_mode", single ? "standard" : "single", single ? "Go back to two people" : "Use single-person mode"), single ? "" : "ghost") : null), h("div", { cls: "stack" },
      h("div", { cls: "two" }, tile("Spend this month", (() => { const spent = usage.reduce((n, u) => n + u.cost, 0), cap = s.monthly_budget_usd; return [h("p", { cls: "big" }, `$${spent.toFixed(2)}`, h("span", {}, ` of $${cap}`)), h("progress", { max: cap || 1, value: Math.min(spent, cap || 1), "aria-label": "Share of the monthly budget" }), h("p", { cls: "muted" }, "Claude stops answering and reading at the limit."), usage.length ? h("details", {}, h("summary", {}, "By use"), table(["For", "Calls", "Cost"], usage.map((u) => [[label(u.purpose), h("br"), h("span", { cls: "muted" }, u.model)], u.calls, "$" + u.cost.toFixed(3)]), "")) : null]; })()),
        tile("Switches and limits", flip("chat_enabled", "Chat"), flip("ingest_enabled", "Reading documents with Claude"), num("monthly_budget_usd", "Monthly limit for Claude, in dollars"), num("chat_per_minute", "Questions per person per minute"), num("chat_retention_days", "Days that chat text is kept"))),
      boss ? tile("People", table(["Person", "Role", "Access", ""], users.map((u) => [u.email, label(u.role), u.active ? "Yes" : tag("removed"), btn("Edit", () => person(u), "ghost small")]), ""), h("div", { cls: "row" }, btn("Add person", () => person({ email: "", role: "viewer", active: true }), "ghost"))) : null,
      boss ? h("div", { cls: "two" }, tile("API tokens", h("p", { cls: "muted" }, "For programs and n8n. A token can read or submit. It can never approve."), table(["Name", "Role", "Ends", ""], tokens.map((t) => [t.name, t.role, t.revoked ? "revoked" : when(t.expires_at), t.revoked ? null : btn("Revoke", async () => { await api("/tokens/" + t.id, "DELETE"); show(); }, "ghost small")]), "No tokens."),
        h("div", {}, btn("New token", () => dialog("New API token", [field("name", "Name", { required: true }), pick("role", "Role", ["viewer", "editor"]), field("days", "Days until it ends", { type: "number", min: 1, max: 365, value: 90 })], async (v) => { const r = await api("/tokens", "POST", { ...v, days: +v.days }); await show(); secret("New token", r.token); }, "Create"), "ghost"))),
        tile("Chat widget sites", h("p", { cls: "muted" }, "Websites that may show the chat. See the playbook for the embed code."), table(["ID", "Name", "Addresses", ""], sites.map((x) => [x.id, x.name, x.origins.join(", "), h("div", { cls: "row" }, btn("New key", async () => { const r = await api(`/sites/${x.id}/new-key`, "POST"); secret("New site key. The old one stopped working.", r.key); }, "ghost small"), btn(x.active ? "Switch off" : "Switch on", async () => { await api(`/sites/${x.id}/${x.active ? "off" : "on"}`, "POST"); show(); }, "ghost small"))]), "Only the demo page."),
          h("div", {}, btn("Add site", () => dialog("Add site", [field("name", "Name", { required: true }), field("origins", "Addresses, separated by commas", { required: true, placeholder: "https://claims.example.com" })], async (v) => { const r = await api("/sites", "POST", { name: v.name, origins: v.origins.split(",").map((x) => x.trim()) }); await show(); secret(`Key for site ${r.id}`, r.key); }, "Add"), "ghost")))) : null)];
  },
  async audit() {
    const did = { login: "signed in", "login.refused": "was refused", "change.submitted": "submitted", "change.approved": "approved", "change.rejected": "rejected", "change.published": "put live", "change.failed": "could not put live", "change.unfinished": "could not finish", "change.replaced": "replaced", "change.selection": "changed the selection of", "setting.changed": "changed the setting", "job.started": "started reading", "job.done": "finished reading", "job.failed": "could not read", "job.retried": "read again", "user.saved": "changed the access of", "source.added": "connected", "source.removed": "disconnected", "ticket.opened": "opened ticket", "ticket.closed": "closed ticket", "token.created": "created the token", "token.revoked": "revoked the token", "site.added": "added the site", "chat.blocked": "typed patient data, which was blocked and not kept", "chat.purged": "deleted old chat text" };
    const box = h("div", {}), q = h("input", { name: "q", type: "search", "aria-label": "Search the log", placeholder: "Person, action or change number" }), form = h("form", { cls: "narrow", onsubmit: act(load) }, q);
    let wait; q.oninput = () => { clearTimeout(wait); wait = setTimeout(load, 250); };
    const target = (a) => a.target.startsWith("change:") ? h("a", { href: "#reviews/" + a.target.slice(7) }, "change " + a.target.slice(7)) : a.target;
    async function load() { const rows = await api("/audit?" + new URLSearchParams(values(form))); box.replaceChildren(rows.length ? h("ol", { cls: "log" }, rows.map((a) => h("li", {}, h("time", {}, when(a.stamp)), h("div", {}, h("b", {}, a.actor), ` ${did[a.action] || label(a.action.replace(".", " "))} `, target(a), a.detail.own_change ? h("span", { cls: "tag high" }, "own change") : null, a.detail.comment || a.detail.reason ? h("p", { cls: "muted" }, a.detail.comment || a.detail.reason) : null,
      Object.keys(a.detail).length ? h("details", {}, h("summary", {}, `Record ${a.seq}`), h("code", {}, JSON.stringify(a.detail))) : null)))) : h("p", { cls: "empty" }, "Nothing found.")); }
    const [r] = await Promise.all([api("/audit/verify"), load()]);
    return [head(r.ok ? ["The log is ", h("mark", {}, "intact")] : `The log was altered at record ${r.broken_at}`, r.ok ? `All ${r.records} records were checked just now, also against ${r.anchors} copies outside the database.` : "Stop approving changes and follow the incident steps in the playbook.", h("a", { cls: "btn ghost", href: "/api/audit.csv" }, "Download CSV")), h("section", {}, form, box)];
  },
};
const person = (u) => dialog(u.email || "Add person", [field("email", "Google account email", { type: "email", value: u.email, required: true, readOnly: Boolean(u.email) }), pick("role", "Role", [["viewer", "Viewer: read, chat, suggest"], ["editor", "Editor: also add sources"], ["approver", "Approver: also approve"], ["auditor", "Auditor: read and audit log"], ["admin", "Admin: everything"]], u.role), h("label", { cls: "check" }, h("input", { type: "checkbox", name: "active", checked: u.active }), "Has access")],
  async (v) => { await api("/users", "PUT", { email: v.email, role: v.role, active: !!v.active }); show(); });
const menu = [[["overview", "Overview"], ["reviews", "Reviews"], ["tickets", "Tickets"]], [["rules", "Rules"], ["documents", "Documents"], ["gaps", "Policy and code"], ["chat", "Chat", "chat"]], [["sources", "Sources"], ["governance", "Governance"], ["audit", "Audit", "audit"]]];
let turn = 0;
async function show() {
  const mine = ++turn, [name, id] = (location.hash.slice(1) || "overview").split("/"), page = name === "reviews" && id ? () => pages.change(id) : pages[name] || pages.overview;
  let body; try { [body, me] = await Promise.all([page(), api("/me")]); } catch (e) { body = [head("This page did not load", e.message)]; }
  if (mine !== turn || !me) return;
  const moved = show.at !== location.hash; show.at = location.hash;
  $("#root").replaceChildren(me.approval_mode === "single" ? h("div", { cls: "banner" }, "Single-person mode is on. One person can approve their own changes.") : "", h("div", { cls: "shell" }, h("nav", { "aria-label": "Main" }, h("div", { cls: "brand" }, h("img", { src: "/static/logo.svg", width: "26", alt: "" }), "NG-ONT"),
    h("div", { cls: "links" }, menu.map((g) => h("ul", {}, g.filter((m) => !m[2] || can(m[2])).map(([k, t]) => h("li", {}, h("a", { href: "#" + k, "aria-current": k === name ? "page" : null }, h("span", {}, t), k === "reviews" && me.waiting ? h("span", { cls: "n", title: "waiting for you" }, me.waiting) : null))))),
      conf.n8n_url || conf.fuseki_url ? h("ul", {}, [["n8n", conf.n8n_url], ["Fuseki", conf.fuseki_url]].filter((x) => x[1]).map(([t, u]) => h("li", {}, h("a", { href: u, target: "_blank", rel: "noopener" }, h("span", {}, t), "↗")))) : null),
    h("div", { cls: "who" }, h("p", {}, me.email), h("p", {}, me.role), matchMedia("(prefers-reduced-motion: reduce)").matches ? null : h("button", { cls: "motion", onclick: (e) => { paper_.pause(!paused()); e.target.textContent = paused() ? "Move the ink" : "Hold the ink still"; } }, paused() ? "Move the ink" : "Hold the ink still"), h("button", { onclick: act(async () => { await api("/logout", "POST"); me = null; boot(); }) }, "Sign out"))), h("main", {}, body)));
  const narrow = innerWidth <= 860; paper_.set(me.waiting, narrow ? innerWidth : $("nav").getBoundingClientRect().right);
  const h1 = $("main h1"); document.title = `${h1.textContent} · NG-ONT`;
  if (moved) { scrollTo(0, 0); $("main").classList.add("enter"); h1.tabIndex = -1; h1.focus({ preventScroll: true }); if (name === "rules") $("main [type=search]")?.focus(); }
}
async function boot() {
  conf ||= await api("/config");
  try { me = await api("/me"); return show(); } catch { me = null; }
  const enter = async (b) => { await api("/login", "POST", b); me = await api("/me"); show(); }, google = h("div", {});
  $("#root").replaceChildren(h("main", { cls: "login" }, h("div", {}, h("div", { cls: "brand" }, h("img", { src: "/static/logo.svg", width: "32", alt: "" }), "NG-ONT"), h("h1", {}, "Claim rules that people ", h("mark", {}, "approved"), "."), h("p", { cls: "lead" }, "Every rule shows the sentence it came from and who let it go live.")), h("div", {}, h("h2", {}, "Sign in"), google,
    conf.dev_login ? h("form", { onsubmit: act((e) => enter(values(e.target))) }, field("email", "Email (development only)", { type: "email", required: true }), h("button", { cls: "btn" }, "Sign in")) : null)));
  paper_.set(0, innerWidth <= 860 ? innerWidth : $(".login h1").getBoundingClientRect().right + 20);
  if (conf.google_client_id) {
    const s = h("script", { src: "https://accounts.google.com/gsi/client" });
    s.onload = () => { google.replaceChildren(); window.google.accounts.id.initialize({ client_id: conf.google_client_id, callback: (r) => enter({ credential: r.credential }).catch((e) => toast(e.message, true)) }); window.google.accounts.id.renderButton(google, { theme: "outline", size: "large", width: 300 }); };
    document.head.append(s);
  }
}
addEventListener("hashchange", () => me && show()); boot().catch((e) => toast(e.message, true));
