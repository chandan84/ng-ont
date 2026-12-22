"""The control plane's web server: pages, API, chat widget and job endpoints."""
import json
import logging
import os
import re
import secrets
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Literal as OneOf

import jwt
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ngont import claude, release
from ngont.control import auth, chat, rules, sources
from ngont.control import governance as gov
from ngont.control.auth import Who, need
from ngont.control.db import (TENANT, ApiToken, Audit, Change, Connector, Job, Message, Review, Ticket, Usage, User, WidgetSite, now, session)
from ngont.graph import RDF_TYPE
from ngont.config import settings
from ngont.store import Conflict, shared

log = logging.getLogger("ngont")
WEB = Path(__file__).parent / "web"
claude.hooks.update(before=gov.check_budget, after=gov.record_usage)


@asynccontextmanager
async def start(_app):
    auth.seed_admins()
    yield


app = FastAPI(title="ng-ont control plane", version="3.0.0", lifespan=start, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=WEB), name="static")
GOOGLE = "https://accounts.google.com/gsi/"


@app.exception_handler(gov.Refused)
async def refused(_r, e: gov.Refused):
    return JSONResponse({"detail": str(e)}, e.status)


@app.exception_handler(claude.NoAnswer)
async def no_answer(_r, e):
    log.warning("no answer: %s", e)
    return JSONResponse({"detail": "Claude could not give a complete answer. Try again, or ask in another way."}, 502)


@app.exception_handler(Conflict)
async def conflict(_r, _e):
    return JSONResponse({"detail": "Someone else saved at the same moment. Try again."}, 503)


@app.middleware("http")
async def headers(request: Request, call_next):
    r = await call_next(request)
    frame = getattr(request.state, "frame", "'none'")
    r.headers["Content-Security-Policy"] = (
        f"default-src 'self'; script-src 'self' {GOOGLE}client; style-src 'self' 'unsafe-inline' {GOOGLE}style; frame-src 'self' {GOOGLE}; "
        f"connect-src 'self' {GOOGLE}; img-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors {frame}")
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    r.headers["Cross-Origin-Opener-Policy"] = "same-origin-allow-popups"      # Google sign-in opens a popup
    if auth.in_cloud():
        r.headers["Strict-Transport-Security"] = "max-age=31536000"
    if request.url.path.startswith("/api/"):
        r.headers["Cache-Control"] = "no-store"
    return r


# ---- pages ---------------------------------------------------------------------------------------------
page = lambda name: lambda: FileResponse(WEB / name)
app.get("/", include_in_schema=False)(page("index.html"))
app.get("/demo", include_in_schema=False)(page("demo.html"))
app.get("/widget.js", include_in_schema=False)(page("widget.js"))


@app.get("/widget")
def widget_frame(request: Request, site: int = 0):
    """Only the sites an admin listed may show this page in a frame."""
    origins = ["'self'"]
    if site:
        with session() as s:
            w = s.get(WidgetSite, site)
        if not w or w.tenant != TENANT or not w.active:
            raise HTTPException(404)
        origins = w.origins
    request.state.frame = " ".join(origins)
    return HTMLResponse((WEB / "widget.html").read_text().replace("__ORIGINS__", "" if not site else " ".join(origins)))


@app.get("/health")
def health():
    """The database and the release store must both answer."""
    with session() as s:
        s.execute(select(1))
    return {"ok": True, "release": release.current_id()}


# ---- sign in -------------------------------------------------------------------------------------------
class Login(BaseModel):
    credential: str = ""
    email: str = ""


dev_login = lambda: os.environ.get("NGONT_DEV_LOGIN") == "1" and not auth.in_cloud()


@app.get("/api/config")
def config():
    return {"google_client_id": os.environ.get("GOOGLE_CLIENT_ID", ""), "dev_login": dev_login(),
            "n8n_url": os.environ.get("N8N_URL", ""), "fuseki_url": os.environ.get("FUSEKI_UI_URL", "")}


@app.post("/api/login")
def login(body: Login, response: Response):
    email = body.email.lower() if dev_login() and body.email else auth.google_email(body.credential)
    user = auth.user_of(email)
    with session() as s:
        gov.audit(s, email, "login" if user else "login.refused")
    if not user:
        raise HTTPException(403, f"{email} has no access yet. Ask an admin to add it.")
    response.set_cookie(auth.COOKIE, auth.make_session(email), max_age=auth.HOURS * 3600, httponly=True, secure=auth.in_cloud(), samesite="lax")
    return {"email": email, "role": user.role}


@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie(auth.COOKIE)
    return {"ok": True}


@app.get("/api/me")
def me(w: Who = Depends(auth.who)):
    with session() as s:
        waiting = len(waiting_for(s, w))
    return {"email": w.email, "role": w.role, "can": sorted(w.can), "approval_mode": gov.get_settings()["approval_mode"], "waiting": waiting}


# ---- overview ------------------------------------------------------------------------------------------
@app.get("/api/overview")
def overview(w: Who = Depends(need("read"))):
    v = rules.view()
    kinds: dict[str, int] = {}
    for f in v["live"].values():
        kinds[f["type"]] = kinds.get(f["type"], 0) + 1
    with session() as s:
        n = lambda model, *where: s.scalar(select(func.count(model.id)).where(model.tenant == TENANT, *where))
        reviewed = s.scalars(select(Change).where(Change.tenant == TENANT, Change.kind == "document", Change.status.in_(("published", "rejected")))).all()
        quality: dict[str, list[int]] = {}
        for c in reviewed:
            total = len({q.subject for q in gov.quads_of(c.draft)[0]})
            row = quality.setdefault(c.payload.get("prompt", "?"), [0, 0])
            row[0] += total - len(c.rejected) if c.status == "published" else 0
            row[1] += total
        return {"release": v["release"], "facts": kinds, "documents": sum(h["status"] == "current" for h in v["history"]),
                "waiting": n(Change, Change.status == "in_review"), "waiting_high": n(Change, Change.status == "in_review", Change.risk == "high"),
                "failed_changes": n(Change, Change.status.in_(("failed", "publishing"))), "tickets": n(Ticket, Ticket.status == "open"),
                "jobs_failed": n(Job, Job.status == "failed"), "jobs_running": n(Job, Job.status.in_(("queued", "running"))),
                "spent": round(gov.spent_this_month(), 2), "budget": gov.get_settings()["monthly_budget_usd"],
                "chat": dict(s.execute(select(Message.status, func.count(Message.id)).where(Message.tenant == TENANT).group_by(Message.status)).all()),
                "quality": [{"prompt": k, "accepted": a, "total": t} for k, (a, t) in quality.items()]}


# ---- changes -------------------------------------------------------------------------------------------
def brief(c: Change) -> dict:
    return {k: getattr(c, k) for k in ("id", "kind", "doc_id", "version", "title", "reason", "status", "risk", "created_by", "release", "error")} | {
        "at": gov.stamp(c.at), "closed_at": gov.stamp(c.closed_at)}


def waiting_for(s, w: Who) -> set[int]:
    """Open changes that this person may decide and has not approved in their present form."""
    if "approve" not in w.can:
        return set()
    single = gov.get_settings()["approval_mode"] == "single"
    open_ = [c for c in s.scalars(select(Change).where(Change.tenant == TENANT, Change.status == "in_review")) if single or w.email not in gov.authors(c)]
    done = {(r.change_id, r.content_sha) for r in s.scalars(select(Review).where(Review.reviewer == w.email, Review.verdict == "approve", Review.change_id.in_([c.id for c in open_])))}
    return {c.id for c in open_ if (c.id, gov.content_sha(c)) not in done}


@app.get("/api/changes")
def changes(status: str = "", w: Who = Depends(need("read"))):
    with session() as s:
        q = select(Change).where(Change.tenant == TENANT).order_by(Change.id.desc()).limit(200)
        rows, mine = list(s.scalars(q.where(Change.status == status) if status else q)), waiting_for(s, w)
        return [brief(c) | {"waits_for_you": c.id in mine} for c in rows]


@app.get("/api/changes/{cid}")
def change(cid: int, w: Who = Depends(need("read"))):
    mode = gov.get_settings()["approval_mode"]
    with session() as s:
        c = s.scalar(select(Change).where(Change.tenant == TENANT, Change.id == cid))
        if not c:
            raise HTTPException(404, "This change does not exist.")
        names, needed = gov.standing(s, c, mode)
        reviews = [{"reviewer": r.reviewer, "verdict": r.verdict, "mode": r.mode, "comment": r.comment, "at": gov.stamp(r.at),
                    "counts": r.content_sha == gov.content_sha(c)} for r in s.scalars(select(Review).where(Review.change_id == cid).order_by(Review.id))]
    view = rules.view()
    facts, live = [], {f["id"]: f for f in view["all"] if f["doc"] == c.doc_id and f["status"] == "current"}
    text = (c.doc_id, c.version, c.payload["text_sha"]) if c.payload.get("text_sha") else None
    if c.draft:
        per: dict[str, dict] = {}
        for q in gov.quads_of(c.draft)[0]:
            per.setdefault(q.subject.value, {}).setdefault("type" if q.predicate == RDF_TYPE else q.predicate.value.removeprefix(settings.sop), []).append(
                q.object.value.removeprefix(settings.sop))
        for iri, p in per.items():
            fid = iri.removeprefix(settings.sop)
            old = live.get(fid)
            mine = bool(old)
            now_ = {k: sorted(p.get(k, [])) for k in ("requires_auth", "cites_code", "max_days", "effective_from", "counted_from", "lob")}
            had = {"requires_auth": [str(old["requires_auth"]).lower()] if old["requires_auth"] is not None else [], "cites_code": old["codes"],
                   **{k: [old[k]] if old.get(k) else [] for k in ("max_days", "effective_from", "counted_from", "lob")}} if mine else now_
            facts.append({"iri": iri, "id": fid, "was": {k: v for k, v in had.items() if v != now_[k]}, "type": p["type"][0], "text": (p.get("text") or p.get("label") or [""])[0],
                          "source": (p.get("source_span") or [""])[0], "known": mine,
                          "fields": {k: v for k, v in p.items() if k not in ("type", "text", "label", "source_span")},
                          "evidence": rules.evidence((p.get("source_span") or [""])[0], text)})
    diff = gov.difference(c) if c.status in ("in_review", "failed", "publishing") else {"added": [], "removed": []}
    gone = [f for f in live.values() if f["id"] not in {x["id"] for x in facts if x["iri"] not in c.rejected}] if c.kind != "links" and c.status == "in_review" else []
    return brief(c) | {"facts": facts, "rejected": c.rejected, "payload": c.payload, "content_sha": gov.content_sha(c), "diff": diff, "removed_rules": gone,
                       "reviews": reviews, "approvals": len(names), "needed": needed, "mode": mode,
                       "may_approve": "approve" in w.can and not (mode == "standard" and w.email in gov.authors(c))}


class Selection(BaseModel):
    rejected: dict[str, str]


class Verdict(BaseModel):
    verdict: OneOf["approve", "reject"]
    content_sha: str
    comment: str = Field("", max_length=4000)


@app.post("/api/changes/{cid}/selection")
def selection(cid: int, b: Selection, w: Who = Depends(need("approve"))):
    gov.select_facts(cid, w.email, b.rejected)
    return {"ok": True}


@app.post("/api/changes/{cid}/decide")
def decide(cid: int, b: Verdict, w: Who = Depends(need("approve"))):
    return gov.decide(cid, w.email, b.verdict, b.content_sha, b.comment)


@app.post("/api/changes/{cid}/publish")
def publish_again(cid: int, w: Who = Depends(need("approve"))):
    return gov.publish(cid)


class Amend(BaseModel):
    fact: str = Field(max_length=300)
    reason: str = Field(min_length=3, max_length=4000)
    text: str | None = Field(None, min_length=3, max_length=4000)
    requires_auth: bool | None = None
    cites_code: list[str] | None = Field(None, max_length=20)
    max_days: int | None = Field(None, ge=1, le=3650)
    effective_from: date | None = None


@app.post("/api/amend")
def amend(b: Amend, w: Who = Depends(need("propose"))):
    return {"change": gov.amend(b.fact, b.model_dump(exclude={"fact", "reason"}), w.actor, b.reason)}


class Retire(BaseModel):
    doc_id: str
    reason: str = Field(min_length=3, max_length=4000)


@app.post("/api/retire")
def retire(b: Retire, w: Who = Depends(need("submit"))):
    return {"change": gov.submit(kind="retire", doc_id=b.doc_id, title=f"Retire {b.doc_id}", by=w.email, reason=b.reason)}


class Restore(Retire):
    version: str


@app.post("/api/restore")
def restore(b: Restore, w: Who = Depends(need("submit"))):
    return {"change": gov.restore(b.doc_id, b.version, w.email, b.reason)}


class Procedures(BaseModel):
    fact: str
    system: OneOf["cpt", "hcpcs"] = "cpt"
    codes: list[str] = Field(min_length=1, max_length=200)


@app.post("/api/procedures")
def procedures(b: Procedures, w: Who = Depends(need("submit"))):
    f = rules.view()["live"].get(b.fact)
    if not f or f["type"] != "Step":
        raise HTTPException(404, "This rule is not live.")
    codes = sorted({c.strip().upper() for c in b.codes})
    if not all(re.fullmatch(r"[A-Z0-9]{5}", c) for c in codes):
        raise HTTPException(422, "Procedure codes have five letters or digits.")
    cid = gov.submit_links("service_codes.tsv", [{"step_id": f"sop:{b.fact}", "code_system": b.system, "code": c} for c in codes], w.email,
                           f"{len(codes)} procedure codes for: {f['text'][:80]}")
    if not cid:
        raise HTTPException(409, "These codes are linked or waiting already.")
    return {"change": cid}


# ---- rules ---------------------------------------------------------------------------------------------
@app.get("/api/rules")
def rule_list(q: str = "", type: str = "", w: Who = Depends(need("read"))):
    types = (type,) if type else ("Step", "FilingLimit", "Term", "Role", "CodeUnit")
    return {"release": rules.view()["release"], "rules": rules.search(q[:300], types, 100)}


@app.get("/api/rules/code/{code}")
def rule_for_code(code: str, system: str = "cpt", w: Who = Depends(need("read"))):
    hits = rules.for_code(code, system)
    return {"found": bool(hits), "rules": hits, "release": rules.view()["release"], **({} if hits else {"next": chat.NO_RULE})}


@app.get("/api/filing")
def filing(lob: str, service: date, received: date, w: Who = Depends(need("read"))):
    return rules.filing(lob, service, received)


@app.get("/api/evidence")
def evidence(source: str, w: Who = Depends(need("read"))):
    return rules.evidence(source) or {}


@app.get("/api/documents")
def documents(w: Who = Depends(need("read"))):
    return rules.view()["history"]


@app.get("/api/gaps")
def gap_list(w: Who = Depends(need("read"))):
    return rules.gaps()


@app.get("/api/release/{name}")
def download(name: OneOf["ontology.ttl", "ontology.trig"], w: Who = Depends(need("read"))):
    data = release.current_file(name)
    if data is None:
        raise HTTPException(404, "Nothing is published yet.")
    return Response(data, media_type="text/turtle", headers={"Content-Disposition": f"attachment; filename={name}"})


# ---- sources -------------------------------------------------------------------------------------------
@app.post("/api/upload")
def upload(file: UploadFile = File(), doc_id: str = Form(), version: str = Form(), w: Who = Depends(need("submit"))):
    name = Path(file.filename or "").name
    gov.no_patient_data(name, doc_id, version)
    if not name.lower().endswith(sources.TYPES):
        raise HTTPException(422, "Use " + ", ".join(sources.TYPES))
    if not (sources.NAME.match(doc_id) and sources.NAME.match(version)):
        raise HTTPException(422, "Use letters, digits, dots and dashes for the document ID and version.")
    data = file.file.read(sources.MAX_UPLOAD + 1)
    if len(data) > sources.MAX_UPLOAD:
        raise HTTPException(413, "The file is larger than 25 MB.")
    key = f"inbox/{secrets.token_hex(8)}"
    shared().put(key, data)
    return {"job": sources.enqueue("file", f"Read {name}", {"key": key, "name": name, "doc_id": doc_id, "version": version}, w.email)}


class NewConnector(BaseModel):
    kind: OneOf["confluence", "git", "database"]
    name: str = Field(min_length=1, max_length=120)
    config: dict
    secret: str = ""
    nightly: bool = False


@app.get("/api/connectors")
def connectors(w: Who = Depends(need("read"))):
    with session() as s:
        return [{k: getattr(c, k) for k in ("id", "kind", "name", "config", "secret", "nightly")}
                for c in s.scalars(select(Connector).where(Connector.tenant == TENANT).order_by(Connector.id))]


@app.post("/api/connectors")
def add_connector(b: NewConnector, w: Who = Depends(need("manage"))):
    gov.no_patient_data(b.name, *(str(x) for v in b.config.values() for x in (v if isinstance(v, list) else [v])))
    c = Connector(kind=b.kind, name=b.name, config=sources.check_connector(b.kind, b.config, b.secret), secret=b.secret, nightly=b.nightly)
    with session() as s:
        s.add(c)
        s.flush()
        gov.audit(s, w.email, "source.added", f"source:{c.id}", kind=c.kind, name=c.name, config=c.config, secret=c.secret)
    return {"id": c.id}


@app.delete("/api/connectors/{cid}")
def drop_connector(cid: int, w: Who = Depends(need("manage"))):
    with session() as s:
        c = _mine(s, Connector, cid)
        gov.audit(s, w.email, "source.removed", f"source:{cid}", name=c.name)
        s.delete(c)
    for k in shared().keys(f"sources/{cid}/"):              # its column lists, so that nothing is compared with them later
        shared().delete(k)
    return {"ok": True}


@app.post("/api/connectors/{cid}/run")
def run_connector(cid: int, w: Who = Depends(need("submit"))):
    with session() as s:
        c = _mine(s, Connector, cid)
    return {"job": sources.enqueue("connector", f"Read {c.name}", {"connector": cid}, w.email)}


@app.post("/api/columns/{engine}")
def columns(engine: OneOf["pg", "oracle", "mysql", "mssql"], w: Who = Depends(need("submit"))):
    return {"job": sources.enqueue("columns", f"Match terms to {engine} columns", {"engine": engine}, w.email)}


def _mine(s, model, row_id: int):
    row = s.get(model, row_id)
    if not row or row.tenant != TENANT:
        raise HTTPException(404, "Not found.")
    return row


@app.get("/api/jobs")
def jobs(w: Who = Depends(need("read"))):
    with session() as s:
        return [{k: getattr(j, k) for k in ("id", "kind", "title", "status", "result", "error", "created_by")} | {"at": gov.stamp(j.at), "finished_at": gov.stamp(j.finished_at), "stuck": sources.stuck(j)}
                for j in s.scalars(select(Job).where(Job.tenant == TENANT).order_by(Job.id.desc()).limit(50))]


@app.post("/api/jobs/{jid}/retry")
def retry(jid: int, w: Who = Depends(need("submit"))):
    with session() as s:
        j = _mine(s, Job, jid)
        if j.status != "failed" and not sources.stuck(j):
            raise HTTPException(409, "Only a failed job can be run again.")
        j.status, j.at, j.error = "queued", now(), ""
        gov.audit(s, w.email, "job.retried", f"job:{jid}")
    sources.dispatch(jid)
    return {"ok": True}


# ---- chat and tickets ----------------------------------------------------------------------------------
class Ask(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    conversation: str | None = Field(None, pattern=r"^[0-9a-f]{32}$")


@app.post("/api/chat")
def ask(b: Ask, w: Who = Depends(need("chat"))):
    return chat.ask(b.question, b.conversation, w.email, w.channel)


class Flag(BaseModel):
    message: int
    conversation: str = Field(max_length=40)                 # message numbers can be guessed, this cannot
    comment: str = Field(min_length=3, max_length=2000)


@app.post("/api/chat/flag")
def flag(b: Flag, w: Who = Depends(need("chat"))):
    gov.no_patient_data(b.comment)
    with session() as s:
        m = _mine(s, Message, b.message)
        if m.user != w.email or m.conversation != b.conversation:
            raise HTTPException(404, "Not found.")
        t = Ticket(kind="chat", title=b.comment[:120], created_by=w.actor,
                   detail={"comment": b.comment, "question": m.question, "answer": m.answer, "citations": m.citations, "release": m.release})
        s.add(t)
        s.flush()
        gov.audit(s, w.actor, "ticket.opened", f"ticket:{t.id}", message=m.id)
    gov.emit("ticket.opened", ticket=t.id, title=t.title)
    return {"ticket": t.id}


@app.get("/api/tickets")
def tickets(w: Who = Depends(need("read"))):
    with session() as s:
        return [{k: getattr(t, k) for k in ("id", "kind", "title", "detail", "status", "created_by", "resolution", "resolved_by")} | {"at": gov.stamp(t.at)}
                for t in s.scalars(select(Ticket).where(Ticket.tenant == TENANT).order_by(Ticket.status, Ticket.id.desc()).limit(200))]


class Resolve(BaseModel):
    resolution: str = Field(min_length=3, max_length=4000)


@app.post("/api/tickets/{tid}/resolve")
def resolve(tid: int, b: Resolve, w: Who = Depends(need("read"))):
    if not w.can & {"submit", "approve"}:
        raise HTTPException(403, f"Your role ({w.role}) cannot do this.")
    gov.no_patient_data(b.resolution)
    with session() as s:
        t = _mine(s, Ticket, tid)
        t.status, t.resolution, t.resolved_by = "closed", b.resolution, w.email
        gov.audit(s, w.email, "ticket.closed", f"ticket:{tid}", resolution=b.resolution)
    return {"ok": True}


# ---- governance ----------------------------------------------------------------------------------------
class SettingIn(BaseModel):
    value: bool | int | float | str
    reason: str = Field(min_length=3, max_length=1000)


@app.get("/api/settings")
def read_settings(w: Who = Depends(need("read"))):
    return gov.get_settings()


@app.put("/api/settings/{key}")
def write_setting(key: str, b: SettingIn, w: Who = Depends(need("manage"))):
    gov.put_setting(w.email, key, b.value, b.reason)
    return gov.get_settings()


class UserIn(BaseModel):
    email: str = Field(max_length=200)
    role: OneOf["viewer", "editor", "approver", "auditor", "admin"]
    active: bool = True


@app.get("/api/users")
def users(w: Who = Depends(need("manage"))):
    with session() as s:
        return [{"email": u.email, "role": u.role, "active": u.active, "at": gov.stamp(u.at)}
                for u in s.scalars(select(User).where(User.tenant == TENANT).order_by(User.email))]


@app.put("/api/users")
def save_user(b: UserIn, w: Who = Depends(need("manage"))):
    email = b.email.strip().lower()
    if not auth.EMAIL.match(email):
        raise HTTPException(422, "That is not an email address.")
    with session() as s:
        gov.lock(s, 3)
        u = s.scalar(select(User).where(User.tenant == TENANT, User.email == email))
        old = {"role": u.role, "active": u.active} if u else None
        if not u:
            u = User(email=email)
            s.add(u)
        u.role, u.active = b.role, b.active
        s.flush()
        if not s.scalar(select(func.count(User.id)).where(User.tenant == TENANT, User.role == "admin", User.active)):
            raise HTTPException(409, "At least one admin must stay.")
        gov.audit(s, w.email, "user.saved", email, old=old, role=b.role, active=b.active)
    return {"ok": True}


class TokenIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    role: OneOf["viewer", "editor"] = "viewer"
    days: int = Field(90, ge=1, le=365)


@app.get("/api/tokens")
def tokens(w: Who = Depends(need("manage"))):
    with session() as s:
        return [{"id": t.id, "name": t.name, "role": t.role, "revoked": t.revoked, "expires_at": gov.stamp(t.expires_at), "created_by": t.created_by}
                for t in s.scalars(select(ApiToken).where(ApiToken.tenant == TENANT).order_by(ApiToken.id.desc()))]


@app.post("/api/tokens")
def add_token(b: TokenIn, w: Who = Depends(need("manage"))):
    gov.no_patient_data(b.name)
    t, raw = auth.new_token(b.name, b.role, b.days, w.email)
    with session() as s:
        s.add(t)
        s.flush()
        gov.audit(s, w.email, "token.created", f"token:{t.id}", name=b.name, role=b.role, days=b.days)
    return {"token": raw}


@app.delete("/api/tokens/{tid}")
def revoke(tid: int, w: Who = Depends(need("manage"))):
    with session() as s:
        _mine(s, ApiToken, tid).revoked = True
        gov.audit(s, w.email, "token.revoked", f"token:{tid}")
    return {"ok": True}


class SiteIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    origins: list[str] = Field(min_length=1, max_length=10)


@app.get("/api/sites")
def sites(w: Who = Depends(need("manage"))):
    with session() as s:
        return [{"id": x.id, "name": x.name, "origins": x.origins, "active": x.active}
                for x in s.scalars(select(WidgetSite).where(WidgetSite.tenant == TENANT).order_by(WidgetSite.id))]


@app.post("/api/sites")
def add_site(b: SiteIn, w: Who = Depends(need("manage"))):
    ok = r"https://[a-z0-9.-]+(:\d+)?" if auth.in_cloud() else r"https?://[a-z0-9.-]+(:\d+)?"
    if not all(re.fullmatch(ok, o) for o in b.origins):
        raise HTTPException(422, "Write each origin like https://claims.example.com, without a path.")
    gov.no_patient_data(b.name)
    x = WidgetSite(name=b.name, origins=b.origins)
    with session() as s:
        s.add(x)
        s.flush()
        gov.audit(s, w.email, "site.added", f"site:{x.id}", name=x.name, origins=x.origins)
    return {"id": x.id, "key": auth.site_key(x)}


@app.post("/api/sites/{sid}/{action}")
def site_action(sid: int, action: OneOf["new-key", "on", "off"], w: Who = Depends(need("manage"))):
    with session() as s:
        x = _mine(s, WidgetSite, sid)
        if action == "new-key":
            x.key_version += 1
        else:
            x.active = action == "on"
        gov.audit(s, w.email, f"site.{action}", f"site:{sid}")
    return {"key": auth.site_key(x)} if action == "new-key" else {"ok": True}


@app.get("/api/usage")
def usage(w: Who = Depends(need("read"))):
    with session() as s:
        rows = s.execute(select(Usage.purpose, Usage.model, func.count(Usage.id), func.sum(Usage.tokens_in), func.sum(Usage.tokens_out), func.sum(Usage.cost))
                         .where(Usage.tenant == TENANT, Usage.at >= now().replace(day=1, hour=0, minute=0, second=0)).group_by(Usage.purpose, Usage.model)).all()
    return [{"purpose": p, "model": m, "calls": n, "tokens_in": i, "tokens_out": o, "cost": c} for p, m, n, i, o, c in rows]


@app.get("/api/audit")
def audit(before: int = 0, q: str = "", w: Who = Depends(need("audit"))):
    with session() as s:
        sel = select(Audit).where(Audit.tenant == TENANT).order_by(Audit.seq.desc()).limit(100)
        if before:
            sel = sel.where(Audit.seq < before)
        if q:
            sel = sel.where(Audit.actor.contains(q, autoescape=True) | Audit.action.contains(q, autoescape=True) | Audit.target.contains(q, autoescape=True))
        return [{k: getattr(a, k) for k in ("seq", "stamp", "actor", "action", "target", "detail", "hash")} for a in s.scalars(sel)]


@app.get("/api/audit/verify")
def audit_check(w: Who = Depends(need("audit"))):
    return gov.verify_audit()


@app.get("/api/audit.csv")
def audit_file(w: Who = Depends(need("audit"))):
    with session() as s:
        text = gov.audit_csv(s.scalars(select(Audit).where(Audit.tenant == TENANT).order_by(Audit.seq)))
    return PlainTextResponse(text, media_type="text/csv", headers={"Content-Disposition": "attachment; filename=audit.csv"})


# ---- widget sign-in ------------------------------------------------------------------------------------
class WidgetLogin(BaseModel):
    site: int
    token: str


@app.post("/api/widget/session")
def widget_session(b: WidgetLogin):
    """The host site's server signs {sub: email, aud: site id, exp} with its key. That proves who the user is."""
    with session() as s:
        x = s.get(WidgetSite, b.site)
    if not x or x.tenant != TENANT or not x.active:
        raise HTTPException(401, "This site may not use the chat.")
    try:
        c = jwt.decode(b.token, auth.site_key(x), ["HS256"], audience=str(b.site), options={"require": ["exp", "iat", "sub", "aud"]})
    except jwt.PyJWTError:
        raise HTTPException(401, "The site's sign-in for this user is not valid.")
    if not auth.EMAIL.match(c["sub"]) or c["exp"] - c["iat"] > 600:
        raise HTTPException(401, "The token needs an email in sub and may last 10 minutes at most.")
    if not auth.user_of(c["sub"].lower()):
        raise HTTPException(403, "This person is not on the ng-ont user list. Ask an admin to add them.")
    return {"token": auth.make_widget_token(c["sub"].lower(), x.id)}


@app.post("/api/widget/demo")
def widget_demo(w: Who = Depends(need("chat"))):
    if w.via != "session":
        raise HTTPException(403, "Sign in to the control plane first.")
    return {"token": auth.make_widget_token(w.email, 0)}


# ---- called by Google Cloud only -----------------------------------------------------------------------
@app.post("/internal/jobs/{jid}")
def internal_job(jid: int, request: Request):
    auth.verify_google_caller(request)
    if not sources.run_job(jid):
        raise HTTPException(503, "Still running. Ask again later.")       # Cloud Tasks then delivers it again
    return {"ok": True}


@app.post("/internal/nightly")
def nightly(request: Request):
    auth.verify_google_caller(request)
    started = []
    with session() as s:
        due = s.scalars(select(Connector).where(Connector.tenant == TENANT, Connector.nightly)).all()
    for c in due:
        started.append(sources.enqueue("connector", f"Nightly: {c.name}", {"connector": c.id}, "system"))
    return {"jobs": started, "purged": gov.purge_chats(gov.get_settings()["chat_retention_days"]), "anchor": gov.anchor_audit()}


@app.get("/favicon.ico", include_in_schema=False)
def icon():
    return RedirectResponse("/static/logo.svg")
