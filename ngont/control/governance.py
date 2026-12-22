"""The one way a rule goes live: a stored draft, a named approver, a release, an audit record.

risk high = the change can alter a claim decision (authorization, denial code, filing limit, procedure code).
mode standard: high needs two approvers, low needs one, and nobody approves their own change.
               A change from the widget, an API token or a wiki page always needs two, because its author is not proven here.
mode single:   one approver, who may be the author. Every such approval is marked for good.
"""
import csv
import hashlib
import io
import json
import logging
import os
import re
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta

from pyoxigraph import Literal, NamedNode, Quad, RdfFormat, parse, serialize
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import OperationalError

from ngont import code_links, graph, relink, release, validate
from ngont.align import COLUMNS, SSSOM_HEADER, rows_of, to_tsv
from ngont.config import settings
from ngont.control import privacy
from ngont.control.db import TENANT, ApiToken, Audit, Change, Review, Setting, Usage, engine, lock, now, session
from ngont.graph import NGONT, RDF_TYPE, graph_iri, sop
from ngont.store import Conflict, mapping, shared

log = logging.getLogger("ngont")
DEFAULTS = {"approval_mode": os.environ.get("NGONT_APPROVAL_MODE", "standard"), "chat_enabled": True, "ingest_enabled": True,
            "monthly_budget_usd": 50, "chat_per_minute": 10, "chat_retention_days": 90}
DECIDES = {sop(x).value for x in ("requires_auth", "cites_code", "max_days", "counted_from", "effective_from", "lob", "applies_to")}
SERVICE_COLUMNS = ["step_id", "code_system", "code", "reviewer_label"]
FILES = {                                                   # file -> columns, key columns, header
    "claims.sssom.tsv": (COLUMNS, ("subject_id", "object_id"), SSSOM_HEADER),
    "code_links.sssom.tsv": (code_links.COLUMNS, ("subject_id", "object_id"), "# Approved links: this code implements this SOP step.\n"),
    "service_codes.tsv": (SERVICE_COLUMNS, ("step_id", "code_system", "code"), "# Reviewed: which procedure codes each SOP step covers.\n"),
}


class Refused(Exception):
    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


class NoRules(Refused):
    pass


def no_patient_data(*texts: str) -> None:
    """Every text a person types passes here before it is stored. The audit log cannot be cleaned later."""
    found = {x for t in texts for x in privacy.scan(t) + privacy.scan(t.replace("_", " "))}
    if found:
        raise Refused(f"This seems to hold patient details ({', '.join(sorted(found))}). Remove them first. Nothing was saved.", 422)


# ---- audit ---------------------------------------------------------------------------------------------
def _hash(prev: str, a: Audit) -> str:
    body = json.dumps([prev, a.tenant, a.seq, a.stamp, a.actor, a.action, a.target, a.detail], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(body.encode()).hexdigest()


def audit(s, actor: str, action: str, target: str = "", **detail) -> None:
    lock(s, 2)
    last = s.scalar(select(Audit).where(Audit.tenant == TENANT).order_by(Audit.seq.desc()).limit(1))
    a = Audit(tenant=TENANT, seq=last.seq + 1 if last else 1, stamp=now().isoformat(), actor=actor, action=action, target=target,
              detail=json.loads(json.dumps(detail, default=str)), prev=last.hash if last else "")
    a.hash = _hash(a.prev, a)
    s.add(a)
    s.flush()


def verify_audit() -> dict:
    """Recompute the chain and compare it with the heads copied to the bucket."""
    heads = {}
    for k in shared().keys("audit/heads/"):
        h = json.loads(shared().get(k)[0])
        heads[h["seq"]] = h["hash"]
    with session() as s:
        prev, n = "", 0
        for a in s.scalars(select(Audit).where(Audit.tenant == TENANT).order_by(Audit.seq)):
            n += 1
            if a.seq != n or a.prev != prev or a.hash != _hash(prev, a) or heads.get(n, a.hash) != a.hash:
                return {"ok": False, "broken_at": n, "records": n, "anchors": len(heads)}
            prev = a.hash
    return {"ok": not heads or max(heads) <= n, "records": n, "anchors": len(heads), "broken_at": None if not heads or max(heads) <= n else n + 1}


def anchor_audit() -> dict | None:
    """Copy the newest hash out of the database, where a database admin cannot rewrite it."""
    with session() as s:
        a = s.scalar(select(Audit).where(Audit.tenant == TENANT).order_by(Audit.seq.desc()).limit(1))
    if not a:
        return None
    head = {"seq": a.seq, "hash": a.hash, "at": now().isoformat()}
    try:
        shared().put(f"audit/heads/{a.seq:010d}.json", json.dumps(head).encode(), None)
    except Conflict:
        pass                                                # this head is saved already
    return head


# ---- settings and spend --------------------------------------------------------------------------------
def get_settings() -> dict:
    with session() as s:
        return DEFAULTS | {x.key: x.value["v"] for x in s.scalars(select(Setting).where(Setting.tenant == TENANT))}


def put_setting(who: str, k: str, v, reason: str) -> None:
    if k not in DEFAULTS:
        raise Refused("unknown setting", 422)
    ok = (v in ("standard", "single") if k == "approval_mode" else isinstance(v, bool) if isinstance(DEFAULTS[k], bool)
          else type(v) in (int, float) and 0 <= v <= 1_000_000)
    if not ok:
        raise Refused(f"that value does not fit {k}", 422)
    no_patient_data(reason)
    with session() as s:
        row = s.scalar(select(Setting).where(Setting.tenant == TENANT, Setting.key == k))
        old = row.value["v"] if row else DEFAULTS[k]
        if row:
            row.value = {"v": v}
        else:
            s.add(Setting(key=k, value={"v": v}))
        audit(s, who, "setting.changed", k, old=old, new=v, reason=reason)


def spent_this_month() -> float:
    start = now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    with session() as s:
        return s.scalar(select(func.coalesce(func.sum(Usage.cost), 0.0)).where(Usage.tenant == TENANT, Usage.at >= start))


def check_budget(_purpose: str) -> None:
    cap = get_settings()["monthly_budget_usd"]
    if spent_this_month() >= cap:
        raise Refused(f"The monthly Claude budget (${cap:g}) is used up. An admin can raise it under Governance.", 429)


def record_usage(purpose: str, model: str, usage, cost: float) -> None:
    n = lambda k: getattr(usage, k, 0) or 0
    with session() as s:
        s.add(Usage(purpose=purpose, model=model, cost=cost, tokens_out=n("output_tokens"),
                    tokens_in=n("input_tokens") + n("cache_creation_input_tokens") + n("cache_read_input_tokens")))


# ---- events for n8n ------------------------------------------------------------------------------------
def emit(event: str, **data) -> None:
    """Tell n8n. Core work never depends on it, so a failure is logged and ignored."""
    url = os.environ.get("N8N_WEBHOOK_URL")
    if not url:
        return
    import requests

    try:
        requests.post(url, json={"event": event, "at": now().isoformat(), **data}, timeout=4,
                      headers={"X-Ngont-Secret": os.environ.get("N8N_WEBHOOK_SECRET", "")}).raise_for_status()
    except requests.RequestException as e:
        log.warning("n8n did not take %s: %s", event, type(e).__name__)


# ---- changes -------------------------------------------------------------------------------------------
def quads_of(trig: str) -> tuple[list[Quad], list[Quad]]:
    quads = list(parse(trig.encode(), format=RdfFormat.TRIG))
    reg = lambda q: q.graph_name.value == settings.registry
    return [q for q in quads if not reg(q)], [q for q in quads if reg(q)]


def live_graph(store, doc_id: str) -> NamedNode | None:
    return next((g for g in release.current_graphs(store) if g.value.startswith(f"{settings.graph_base}{doc_id}/")), None)


def kept(c: Change) -> list[Quad]:
    data, _ = quads_of(c.draft)
    gone = set(c.rejected)
    return [q for q in data if q.subject.value not in gone and getattr(q.object, "value", None) not in gone]


def content_sha(c: Change) -> str:
    """What an approval covers: the draft, the facts left out, and the payload."""
    return hashlib.sha256(json.dumps([c.kind, c.doc_id, c.version, c.draft, c.base, c.rejected, c.payload], sort_keys=True).encode()).hexdigest()


def difference(c: Change, store=None) -> dict:
    """The live version against what would really ship, so a fact left out counts as a removal."""
    if c.kind == "links":
        return {"added": [], "removed": []}
    store = store or release.load()[0]
    return release.diff(store, live_graph(store, c.doc_id), [] if c.kind == "retire" else kept(c))


def risk_of(c: Change, diff: dict) -> str:
    if c.kind == "retire" or (c.kind == "links" and c.payload["file"] == "service_codes.tsv"):
        return "high"
    if c.kind in ("links", "code"):
        return "low"
    if any(sop("text").value in line for line in diff["removed"]):
        return "high"                                       # a live step or limit disappears or is reworded, and its procedure codes go with it
    return "high" if any(p in line for line in diff["added"] + diff["removed"] for p in DECIDES) else "low"


def origin(by: str) -> tuple[str, str]:
    """(how it came in, the person behind it). See Who.actor for the names."""
    if m := re.match(r"token:(\d+):", by):
        with session() as s:
            t = s.get(ApiToken, int(m[1]))
        return "token", t.created_by if t else ""
    if m := re.match(r"widget:\d+:(.+)", by):
        return "widget", m[1]
    return "", by


def authors(c: Change) -> set[str]:
    return {c.created_by, c.payload.get("owner") or c.created_by}


def needed_for(c: Change, mode: str) -> int:
    return 1 if mode == "single" else 2 if c.risk == "high" or c.payload.get("via") else 1


def submit(*, kind: str, doc_id: str, title: str, by: str, version: str = "", quads=None, prov=None, reason: str = "",
           payload: dict | None = None, via: str = "") -> int:
    no_patient_data(title, reason)
    how, owner = origin(by)
    payload = {**(payload or {}), **({"via": how or via, "owner": owner} if how or via else {})}
    store, _ = release.load()
    live = live_graph(store, doc_id)
    if quads is not None:
        if not quads:
            raise NoRules("No rules were found in this source.", 422)
        ok, report = validate.check_quads(quads)
        if not ok:
            raise Refused("The draft does not fit the schema:\n" + report, 422)
    if kind != "links":
        payload = {**payload, "base_sha": _sha_of(store, live)}
    c = Change(kind=kind, doc_id=doc_id, version=version, title=title, reason=reason, payload=payload, rejected={}, created_by=by,
               base=live.value if live else "", draft=serialize([*quads, *(prov or [])], format=RdfFormat.TRIG).decode() if quads else "")
    if kind == "retire" and not live:
        raise Refused(f"{doc_id} is not live", 404)
    c.risk = risk_of(c, difference(c, store))
    with session() as s:
        for old in s.scalars(select(Change).where(Change.tenant == TENANT, Change.doc_id == doc_id, Change.kind == kind, Change.status.in_(("in_review", "failed"))).with_for_update()):
            if not (kind in ("document", "code") or (old.status == "failed" and kind != "links" and old.payload.get("fact") == c.payload.get("fact"))):
                continue                                    # a small suggestion never pushes out a pending document, or a different suggestion
            old.status, old.closed_at = "replaced", now()
            audit(s, by, "change.replaced", f"change:{old.id}")
        s.add(c)
        s.flush()
        audit(s, by, "change.submitted", f"change:{c.id}", kind=kind, doc=doc_id, version=version, risk=c.risk, content=content_sha(c),
              **{k: c.payload[k] for k in ("via", "owner") if c.payload.get(k)})
    emit("change.submitted", change=c.id, title=title, risk=c.risk, by=by)
    return c.id


def _open(s, change_id: int, *states: str) -> Change:
    c = s.scalar(select(Change).where(Change.tenant == TENANT, Change.id == change_id).with_for_update())
    if not c:
        raise Refused("This change does not exist.", 404)
    if c.status not in (states or ("in_review",)):
        raise Refused(f"This change is already {c.status.replace('_', ' ')}.")
    return c


def select_facts(change_id: int, who: str, rejected: dict[str, str]) -> None:
    """Choose which facts to leave out. Earlier approvals no longer count, because the content changed."""
    no_patient_data(*rejected.values())
    with session() as s:
        c = _open(s, change_id)
        subjects = {q.subject.value for q in quads_of(c.draft)[0]} if c.draft else {str(i) for i in range(len(c.payload.get("rows", [])))}
        if set(rejected) - subjects:
            raise Refused("A selected fact is not part of this change.", 422)
        if subjects and not subjects - set(rejected):
            raise Refused("This would leave nothing. Reject the change, or retire the document.", 422)
        c.rejected = {k: v or "left out by reviewer" for k, v in rejected.items()}
        c.risk = risk_of(c, difference(c))
        audit(s, who, "change.selection", f"change:{c.id}", rejected=c.rejected, risk=c.risk, content=content_sha(c))


def standing(s, c: Change, mode: str) -> tuple[list[str], int]:
    """(approvers whose approval counts now, how many are needed)."""
    sha = content_sha(c)
    names = {r.reviewer for r in s.scalars(select(Review).where(Review.change_id == c.id, Review.verdict == "approve", Review.content_sha == sha))}
    return sorted(names if mode == "single" else names - authors(c)), needed_for(c, mode)


def decide(change_id: int, who: str, verdict: str, seen_sha: str, comment: str = "") -> dict:
    no_patient_data(comment)
    mode = get_settings()["approval_mode"]
    with session() as s:
        c = _open(s, change_id, "in_review", *(["failed"] if verdict == "reject" else []))      # a change that cannot go live can be closed
        if seen_sha != content_sha(c):
            raise Refused("This change was edited after you opened it. Reload and review it again.")
        if verdict == "approve" and mode == "standard" and who in authors(c):
            raise Refused("You made this change, so someone else must approve it.", 403)
        if verdict == "reject" and not comment.strip():
            raise Refused("Say why you reject this change.", 422)
        c.risk = risk_of(c, difference(c))
        s.add(Review(change_id=c.id, reviewer=who, verdict=verdict, content_sha=seen_sha, mode=mode, comment=comment))
        s.flush()
        own = who in authors(c)
        audit(s, who, f"change.{'approved' if verdict == 'approve' else 'rejected'}", f"change:{c.id}", mode=mode, own_change=own,
              risk=c.risk, content=seen_sha, comment=comment)
        if verdict == "reject":
            c.status, c.closed_at = "rejected", now()
            return {"status": c.status}
        names, needed = standing(s, c, mode)
        if len(names) < needed:
            return {"status": c.status, "approvals": len(names), "needed": needed}
        s.flush()
        won = s.execute(update(Change).where(Change.id == c.id, Change.status == "in_review").values(status="publishing"))
        if won.rowcount != 1:                               # another approver finished this at the same moment
            return {"status": "publishing"}
    return publish(change_id)


_one = threading.Lock()


@contextmanager
def _one_at_a_time():
    """Only one publish runs at any time, on any server. The database frees the lock when a server dies."""
    busy = "Another change is going live right now. Try again in a minute."
    if not _one.acquire(timeout=50):                        # first within this server, so that waiting calls do not use up its connections
        raise Refused(busy)
    try:
        with engine().connect() as c:
            try:
                if c.dialect.name == "postgresql":
                    c.execute(text("SET LOCAL lock_timeout = '50s'"))
                    lock(c, 77)
            except OperationalError as e:
                raise Refused(busy) from e
            yield
    finally:
        _one.release()


def publish(change_id: int) -> dict:
    """Safe to repeat: a change that went live before is only marked as published."""
    with _one_at_a_time():
        result, c, by = _publish(change_id)
    if c is None:
        return result
    try:                                                    # the release is live now; these extras must not undo that
        anchor_audit()
        if c.kind != "links":
            propose_code_links()
    except Exception:
        log.exception("after publish")
    emit("change.published", change=change_id, title=c.title, release=result["release"], approved_by=by)
    return result


def _publish(change_id: int) -> tuple[dict, Change | None, str]:
    with session() as s:
        c = _open(s, change_id, "publishing", "failed", "published")
        if c.status == "published":                         # someone else finished it while this call waited
            return {"status": "published", "release": c.release}, None, ""
        sha = content_sha(c)
        reviews = [r for r in s.scalars(select(Review).where(Review.change_id == c.id, Review.verdict == "approve")) if r.content_sha == sha]
        if not reviews:
            raise Refused("Nobody approved this content.", 403)
        c.status = "publishing"                             # from here on nobody can close or replace it
    names = sorted({r.reviewer for r in reviews})
    alone = any(r.mode == "single" for r in reviews)
    by, when = ", ".join(names) + (" (single-person mode)" if alone else ""), now()

    def change(store):
        live = live_graph(store, c.doc_id)
        if c.kind == "links":                               # the shared file changes only after this worked, so a failed change leaves nothing behind
            store.add(Quad(LINKS, NamedNode(NGONT + "contentSha"), Literal(f"{c.id}:{sha}"), NamedNode(settings.registry)))
            return {"links_to_review": relink.apply(store, {c.payload["file"]: _with_new_rows(c, by)})}
        if _went_live(store, c, sha):
            pass                                            # keep the first approval date, because filing limits end on it
        elif (live.value if live else "") != c.base or c.payload.get("base_sha", now_live := _sha_of(store, live)) != now_live:
            raise Refused("Another version went live after this change was made. Submit it again.")
        elif c.kind == "retire":
            release.retire(store, c.doc_id, by, when)
        else:
            data, prov = quads_of(c.draft)
            prov = [*prov, Quad(graph_iri(c.doc_id, c.version), NamedNode(NGONT + "contentSha"), Literal(sha), NamedNode(settings.registry))]
            release.publish(store, c.doc_id, c.version, data, prov, approved={q.subject.value for q in kept(c)}, approved_by=by, when=when)
            if c.kind == "restore":
                release.withdraw(store, c.doc_id, c.payload["restores"], c.version)
        return {"links_to_review": relink.apply(store)}

    try:
        _finish_links(change_id)
        result = release.update(change)
        if c.kind == "links":
            _merge_links(c, by)
    except Exception as e:
        known = isinstance(e, (Refused, release.OutOfDate, ValueError, Conflict))
        if not known:
            log.exception("publish change %s", change_id)
        try:
            live = _went_live(release.load()[0], c, sha)
        except Exception:
            live = None                                     # the store does not answer, so nobody knows
        if live is not False:                               # it stays "publishing", and "Try to publish again" finishes it or marks it failed
            why = "The change is live, but it could not be recorded. Try to publish it again." if live else "The store does not answer. Try to publish it again later."
            with session() as s:
                s.get(Change, change_id).error = why
                audit(s, "system", "change.unfinished", f"change:{change_id}", error=why)
            raise Refused(why, 503) from e
        why = str(e) if known else f"{type(e).__name__}. The server log has the details."
        with session() as s:
            row = s.get(Change, change_id)
            row.status, row.error = "failed", why
            audit(s, "system", "change.failed", f"change:{change_id}", error=why[:500])
        raise Refused(why, getattr(e, "status", 409 if known else 503)) from e
    with session() as s:
        row = s.get(Change, change_id)
        row.status, row.release, row.error, row.closed_at = "published", result["release"], "", when
        audit(s, "system", "change.published", f"change:{change_id}", release=result["release"], approved_by=by, content=content_sha(c))
    return {"status": "published", **result}, c, by


def _finish_links(but: int) -> None:
    """Links that are live but not yet in the shared file would vanish with the next release, so save those first."""
    with session() as s:
        open_ = [c for c in s.scalars(select(Change).where(Change.tenant == TENANT, Change.kind == "links", Change.status == "publishing", Change.id != but))]
    if open_:
        store, _ = release.load()
        for c in open_:
            if _went_live(store, c, content_sha(c)):
                _publish(c.id)


LINKS = NamedNode(settings.graph_base + "mappings")


def _status(store, g: str) -> str:
    return next((q.object.value for q in store.quads_for_pattern(NamedNode(g), release.STATUS, None, NamedNode(settings.registry))), "") if g else ""


def _sha_of(store, g: NamedNode | None) -> str:
    """Which change made this version. The version number proves nothing: two corrections can carry the same one."""
    return next((q.object.value for q in store.quads_for_pattern(g, NamedNode(NGONT + "contentSha"), None, NamedNode(settings.registry))), "") if g else ""


def _went_live(store, c: Change, sha: str) -> bool:
    if c.kind == "links":
        return any(store.quads_for_pattern(LINKS, NamedNode(NGONT + "contentSha"), Literal(f"{c.id}:{sha}"), NamedNode(settings.registry)))
    live = live_graph(store, c.doc_id)
    return _sha_of(store, live) == sha or (c.kind == "retire" and not live and _status(store, c.base) == "retired")


# ---- links ---------------------------------------------------------------------------------------------
def _with_new_rows(c: Change, by: str) -> list[dict]:
    file = c.payload["file"]
    cols, keys, _ = FILES[file]
    of = lambda r: tuple(str(r[k]) for k in keys)
    rows = {of(r): r for r in rows_of(mapping(file))}
    rows.update({of(r): {**r, "reviewer_label": by} for i, r in enumerate(c.payload["rows"]) if str(i) not in c.rejected})
    return [{k: str(r.get(k, "")) for k in cols} for r in rows.values()]


def _merge_links(c: Change, by: str) -> None:
    file = c.payload["file"]
    cols, _, header = FILES[file]
    for _ in range(8):
        hit = shared().get(f"mappings/{file}")
        try:
            shared().put(f"mappings/{file}", to_tsv(_with_new_rows(c, by), cols, header).encode(), hit[1] if hit else None)
            return
        except Conflict:
            continue
    raise Conflict(file)


def submit_links(file: str, rows: list[dict], by: str, title: str) -> int | None:
    """Only rows that are not approved, waiting, or already turned down."""
    keys = (*FILES[file][1], *(("logic_hash",) if file == "code_links.sssom.tsv" else ()))
    of = lambda r: tuple(str(r.get(k, "")) for k in keys)
    seen = {of(r) for r in rows_of(mapping(file)) if r["reviewer_label"].strip()}
    with session() as s:
        for c in s.scalars(select(Change).where(Change.tenant == TENANT, Change.kind == "links", Change.doc_id == file)):
            for i, r in enumerate(c.payload["rows"]):
                if c.status == "in_review" or (by == "system" and (c.status == "rejected" or str(i) in c.rejected)):
                    seen.add(of(r))
    rows = [r for r in rows if of(r) not in seen and _usable(r)]
    return submit(kind="links", doc_id=file, title=title, by=by, payload={"file": file, "rows": rows}) if rows else None


def _usable(r: dict) -> bool:
    try:
        return all(release.expand(r[k]) for k in ("subject_id", "predicate_id", "object_id") if k in r)
    except ValueError:
        log.warning("left out a link with a malformed name")
        return False


def propose_code_links() -> int | None:
    rows = code_links.propose(release.load()[0])
    return submit_links("code_links.sssom.tsv", rows, "system", f"{len(rows)} possible links between code and policy")


# ---- amendments ----------------------------------------------------------------------------------------
FIELD_WORDS = {"text": "wording", "requires_auth": "prior authorization", "cites_code": "denial codes", "max_days": "filing limit", "effective_from": "start date"}
EDITABLE = {"Step": {"text", "requires_auth", "cites_code"}, "FilingLimit": {"text", "max_days", "effective_from"}}


def _next_version(store, doc_id: str) -> str | None:
    """N.1 after the highest version ever published. None when versions have no order, as with code."""
    known = [release._order(q.object.value) for d in store.quads_for_pattern(None, NamedNode(NGONT + "docId"), Literal(doc_id), None)
             for q in store.quads_for_pattern(d.subject, NamedNode(NGONT + "version"), None, None)]
    if not known or not all(known):
        return None
    top = max(known)
    return f"{top[0]}.{(top[1] if len(top) > 1 else 0) + 1}"


def amend(fact: str, edits: dict, by: str, reason: str) -> int:
    """Change one live rule without a new source document. It becomes version N.1 and goes through review."""
    store, _ = release.load()
    node = NamedNode(settings.sop + fact)
    g = next((g for g in release.current_graphs(store) if any(store.quads_for_pattern(node, RDF_TYPE, None, g))), None)
    if not g:
        raise Refused("This rule is not live.", 404)
    doc, _, ver = g.value.removeprefix(settings.graph_base).rpartition("/v")
    quads = [Quad(q.subject, q.predicate, q.object, g) for q in store.quads_for_pattern(None, None, None, g)]
    cls = next(q.object.value for q in quads if q.subject == node and q.predicate == RDF_TYPE).removeprefix(settings.sop)
    edits = {k: v for k, v in edits.items() if v is not None}
    if not edits or set(edits) - EDITABLE.get(cls, set()):
        raise Refused(f"These fields cannot be changed on a {cls}.", 422)
    no_patient_data(*(str(x) for v in edits.values() for x in (v if isinstance(v, list) else [v])))
    new = _next_version(store, doc)
    if not new:
        raise Refused("Only documents with numbered versions can be amended.", 422)
    to = graph_iri(doc, new)
    subject = graph.fact_iri(doc, "step", edits["text"]) if cls == "Step" and "text" in edits else node
    xsd = lambda v, t: Literal(v, datatype=NamedNode(graph.XSD + t))
    made = {"text": lambda v: [Literal(v)], "requires_auth": lambda v: [xsd("true" if v else "false", "boolean")],
            "cites_code": lambda v: [Literal(x) for x in v], "max_days": lambda v: [xsd(str(v), "integer")],
            "effective_from": lambda v: [xsd(str(v), "date")]}
    old_span = next(q.object.value for q in quads if q.subject == node and q.predicate == sop("source_span"))
    changed = {sop(k) for k in edits} | {sop("source_span")}
    out = [Quad(subject if q.subject == node else q.subject, q.predicate, subject if q.object == node else q.object, to)
           for q in quads if not (q.subject == node and q.predicate in changed)]
    out += [Quad(subject, sop(k), o, to) for k, v in edits.items() for o in made[k](v)]
    out.append(Quad(subject, sop("source_span"), Literal(f"{doc} v{new} amendment, was: {old_span}"), to))
    prov = graph.provenance_quads(doc, new, source=f"amendment of {doc} v{ver}", model="none (person)", prompt="none",
                                  sha256=hashlib.sha256(json.dumps([fact, edits], sort_keys=True, default=str).encode()).hexdigest())
    return submit(kind="amendment", doc_id=doc, version=new, title=f"Change to {doc}: {', '.join(FIELD_WORDS[k] for k in sorted(edits))}", by=by, reason=reason,
                  quads=out, prov=prov, payload={"fact": fact, "edits": json.loads(json.dumps(edits, default=str))})


def restore(doc_id: str, version: str, by: str, reason: str) -> int:
    """Undo: propose the exact content of an earlier version as the next version. It goes through review like any change."""
    store, _ = release.load()
    old, live = graph_iri(doc_id, version), live_graph(store, doc_id)
    quads = list(store.quads_for_pattern(None, None, None, old))
    if not quads or old == live:
        raise Refused("Only an earlier published version can be brought back.", 404)
    new = _next_version(store, doc_id)
    if not new:
        raise Refused("Only documents with numbered versions can be brought back. For code, sync the repository again.", 422)
    prov = graph.provenance_quads(doc_id, new, source=f"{doc_id} v{version}, brought back", model="none (person)", prompt="none",
                                  sha256=hashlib.sha256("\n".join(sorted(map(str, quads))).encode()).hexdigest())
    return submit(kind="restore", doc_id=doc_id, version=new, title=f"Bring back {doc_id} version {version}", by=by, reason=reason,
                  quads=[Quad(q.subject, q.predicate, q.object, graph_iri(doc_id, new)) for q in quads], prov=prov, payload={"restores": version})


def audit_csv(rows) -> str:
    f = io.StringIO()
    w = csv.writer(f)
    w.writerow(["seq", "at", "actor", "action", "target", "detail", "prev", "hash"])
    safe = lambda x: "'" + x if x.startswith(("=", "+", "-", "@")) else x                    # a spreadsheet must not run a cell as a formula
    for a in rows:
        w.writerow([a.seq, a.stamp, safe(a.actor), a.action, safe(a.target), json.dumps(a.detail), a.prev, a.hash])
    return f.getvalue()


def purge_chats(days: float) -> int:
    from sqlalchemy import delete

    from ngont.control.db import Message

    with session() as s:
        n = s.execute(delete(Message).where(Message.tenant == TENANT, Message.at < now() - timedelta(days=days))).rowcount
        if n:
            audit(s, "system", "chat.purged", "", count=n, older_than_days=days)
    return n


def stamp(d: datetime | None) -> str | None:
    from ngont.control.db import aware

    return aware(d).isoformat() if d else None
