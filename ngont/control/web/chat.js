// Runs inside the widget frame. The host page only passes a sign-in token; it cannot read the chat.
const log = document.querySelector("#log"), form = document.querySelector("#ask"), q = document.querySelector("#q");
const origins = document.body.dataset.origins.split(" ").filter(Boolean), site = +(new URLSearchParams(location.search).get("site") || 0);
let token, conversation, waiting;
const el = (tag, cls, ...kids) => { const e = document.createElement(tag); if (cls) e.className = cls; e.append(...kids.filter((k) => k != null)); return e; };
async function call(path, body, retry = true) {
  if (!token) await signIn();
  const r = await fetch("/api" + path, { method: "POST", headers: { "content-type": "application/json", authorization: "Bearer " + token }, body: JSON.stringify(body) }), data = await r.json().catch(() => ({}));
  if (r.status === 401 && retry) { token = null; return call(path, body, false); }
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "That did not work. Try again.");
  return data;
}
async function signIn() {
  if (!site) {
    const r = await fetch("/api/widget/demo", { method: "POST", headers: { "x-ngont": "1" } }); if (!r.ok) throw new Error("Sign in to the control plane first, then reload this page.");
    token = (await r.json()).token; return;
  }
  const signed = await new Promise((ok, no) => { waiting = ok; for (const o of origins) parent.postMessage({ type: "ngont:need-token" }, o); setTimeout(() => no(new Error("The website did not sign you in. Reload the page.")), 8000); });
  const r = await fetch("/api/widget/session", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ site, token: signed }) });
  if (!r.ok) throw new Error("The website's sign-in was not accepted."); token = (await r.json()).token;
}
addEventListener("message", (e) => { if (e.source === parent && origins.includes(e.origin) && e.data?.type === "ngont:token" && typeof e.data.token === "string") waiting?.(e.data.token); });
const words = { text: "New wording", requires_auth: "Prior authorization needed", cites_code: "Denial codes", max_days: "Days", effective_from: "Applies from" };
function answer(r) {
  const box = el("div", "bot", el("p", r.status === "blocked" ? "bad" : "", r.answer));
  for (const c of r.citations) {
    const d = el("details", "", el("summary", "", `${c.doc} version ${c.version}`), el("p", "", c.text), el("p", "muted", `Approved by ${c.approved_by || "unknown"}${c.approved_at ? ", " + new Date(c.approved_at).toLocaleDateString() : ""}`));
    d.open = c === r.citations[0];
    if (c.status !== "current") d.append(el("p", "bad", "This is an older version. It applies to earlier dates of service."));
    box.append(d);
  }
  for (const a of r.actions) {
    const b = el("button", "btn small", "Send for review"), card = el("div", "card", el("b", "", "Your correction"), el("p", "muted", a.current), ...Object.entries(a.edits).map(([k, v]) => el("p", "", `${words[k] || k}: `, el("mark", "", v === true ? "yes" : v === false ? "no" : [v].flat().join(", ")))), el("p", "muted", a.reason), b);
    b.onclick = async () => { b.disabled = true; try { const x = await call("/amend", { fact: a.fact, reason: a.reason, ...a.edits }); b.replaceWith(el("p", "", `Sent as change ${x.change}. Approvers decide. The live rule has not changed.`)); } catch (e) { b.disabled = false; card.append(el("p", "bad", e.message)); } };
    box.append(card);
  }
  if (r.id) {
    const f = el("button", "quiet", "Report a problem");
    f.onclick = () => {
      const t = el("textarea"), s = el("button", "btn ghost small", "Send report"), c = el("div", "card", t, s); t.setAttribute("aria-label", "What is wrong?"); t.placeholder = "What is wrong?"; f.replaceWith(c); t.focus();
      s.onclick = async () => { s.disabled = true; try { const x = await call("/chat/flag", { message: r.id, conversation: r.conversation, comment: t.value }); c.replaceWith(el("p", "muted", `Thank you. This is ticket ${x.ticket}.`)); } catch (e) { s.disabled = false; c.append(el("p", "bad", e.message)); } };
    };
    box.append(f);
  }
  return box;
}
const put = (e) => { log.append(e); const asked = [...log.querySelectorAll(".me")].at(-1); if (asked) log.scrollTo({ top: asked.offsetTop - log.offsetTop - 14 }); };   // the answer starts in view, not its end
form.onsubmit = async (e) => {
  e.preventDefault(); const text = q.value.trim(), b = form.querySelector("button"); if (!text || b.disabled) return;
  starters?.remove(); put(el("div", "me", text)); q.value = ""; b.disabled = true; const wait = el("p", "muted", "Checking approved rules…"); put(wait);
  try { const r = await call("/chat", { question: text, conversation }); conversation = r.conversation; put(answer(r)); } catch (x) { put(el("p", "bad", x.message)); } finally { wait.remove(); b.disabled = false; q.focus(); }
};
q.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); } };
put(el("p", "", "What do you need to know? Every answer shows the approved rule behind it."));
const starters = el("div", "starters", ...["Does CPT 72148 need prior authorization?", "What is the filing limit for commercial claims?", "When do we deny with CARC 197?"].map((x) => { const b = el("button", "", x); b.type = "button"; b.onclick = () => { q.value = x; form.requestSubmit(); }; return b; }));
log.append(starters);
