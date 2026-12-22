"""Control plane: sign-in, approval rules, tamper checks, chat grounding, sources. Claude is replaced by a script here."""
import hashlib
import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS

import jwt
import pytest

pytest.importorskip("sqlalchemy")
pytest.importorskip("anthropic")
from fastapi.testclient import TestClient  # noqa: E402

from ngont import claude, extract, graph, release  # noqa: E402
from ngont.control import auth, chat, db, privacy, rules, sources  # noqa: E402
from ngont.control import governance as gov  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PEOPLE = {"ann@x.co": "editor", "bob@x.co": "approver", "cat@x.co": "approver", "eve@x.co": "admin", "vic@x.co": "viewer", "aud@x.co": "auditor"}
STEP = "SOP-PA-003-6ea2bec359"


@pytest.fixture(autouse=True)
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("NGONT_DEV_LOGIN", "1")
    monkeypatch.setenv("NGONT_SESSION_KEY", "test-key")
    monkeypatch.delenv("K_SERVICE", raising=False)
    db.engine.cache_clear()
    if not os.environ.get("PG_TEST_URL"):
        monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'c.db'}")
    else:
        monkeypatch.setenv("DATABASE_URL", os.environ["PG_TEST_URL"])
        db.Base.metadata.drop_all(db.engine())
        db.Base.metadata.create_all(db.engine())
    from ngont.control.app import app as a

    with db.session() as s:
        for e, r in PEOPLE.items():
            s.add(db.User(email=e, role=r))
    rules._view.cache_clear()
    yield a
    db.engine().dispose()
    db.engine.cache_clear()


@pytest.fixture
def as_(app):
    def make(email=None):
        c = TestClient(app, headers={"x-ngont": "1"})
        if email:
            assert c.post("/api/login", json={"email": email}).status_code == 200
        return c
    return make


def draft(facts, version="3", doc="SOP-PA-003", by="ann@x.co", parts=None):
    prov = graph.provenance_quads(doc, version, source="x", sha256="a", model="m", prompt="p")
    if parts:
        from ngont.store import shared

        data = json.dumps(parts).encode()
        sha = hashlib.sha256(data).hexdigest()
        shared().put(rules.text_key(doc, version, sha), data)
        prov.append(graph.Quad(graph.graph_iri(doc, version), graph.ng("textSha"), graph.Literal(sha), graph.NamedNode(release.settings.registry)))
    return gov.submit(kind="document", doc_id=doc, version=version, title=doc, by=by, quads=graph.facts_to_quads(facts, doc, version),
                      prov=prov)


def vote(c, cid, verdict="approve", **kw):
    sha = kw.pop("sha", None) or c.get(f"/api/changes/{cid}").json()["content_sha"]
    return c.post(f"/api/changes/{cid}/decide", json={"verdict": verdict, "content_sha": sha, "comment": "looked at it", **kw})


@pytest.fixture
def live(as_, facts_v3):
    cid = draft(facts_v3)
    vote(as_("bob@x.co"), cid)
    assert vote(as_("cat@x.co"), cid).json()["status"] == "published"
    return cid


# ---- access
def test_nothing_works_without_sign_in(as_, app):
    open_paths = {"/", "/demo", "/widget", "/widget.js", "/health", "/favicon.ico", "/api/config", "/api/login", "/api/logout", "/api/widget/session"}
    c = as_()
    from fastapi.routing import APIRoute

    checked = 0
    for r in app.routes:
        if isinstance(r, APIRoute) and r.path not in open_paths:
            path = r.path.replace("{action}", "on").replace("{name}", "ontology.ttl").replace("{engine}", "pg").replace("{key}", "x").replace("{code}", "1")
            path = path.replace("{cid}", "1").replace("{jid}", "1").replace("{tid}", "1").replace("{sid}", "1")
            for m in r.methods:
                assert c.request(m, path).status_code in (401, 422), (m, r.path)
                checked += 1
    assert checked > 35


@pytest.mark.parametrize("who,method,path,body", [
    ("vic@x.co", "POST", "/api/retire", {"doc_id": "D", "reason": "xxx"}), ("ann@x.co", "PUT", "/api/users", {"email": "z@x.co", "role": "admin"}),
    ("bob@x.co", "PUT", "/api/settings/approval_mode", {"value": "single", "reason": "xxx"}), ("vic@x.co", "GET", "/api/audit", None),
    ("aud@x.co", "POST", "/api/chat", {"question": "hi"}), ("ann@x.co", "POST", "/api/tokens", {"name": "t"})])
def test_roles(as_, who, method, path, body):
    assert as_(who).request(method, path, json=body).status_code == 403


def test_cross_site_forms_removed_people_and_strangers(as_, app):
    eve = as_("eve@x.co")
    del eve.headers["x-ngont"]
    assert eve.put("/api/users", json={"email": "z@x.co", "role": "admin"}).status_code == 403
    vic, eve = as_("vic@x.co"), as_("eve@x.co")
    assert eve.put("/api/users", json={"email": "vic@x.co", "role": "viewer", "active": False}).status_code == 200
    assert vic.get("/api/me").status_code == 401                        # at once, not when the session ends
    assert as_().post("/api/login", json={"email": "who@x.co"}).status_code == 403
    assert eve.put("/api/users", json={"email": "eve@x.co", "role": "viewer"}).status_code == 409


def test_dev_login_is_off_in_the_cloud(as_, monkeypatch):
    monkeypatch.setenv("K_SERVICE", "app")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "x")
    assert as_().post("/api/login", json={"email": "eve@x.co"}).status_code == 401


def test_a_program_can_submit_but_never_approve(as_, facts_v3):
    raw = as_("eve@x.co").post("/api/tokens", json={"name": "n8n", "role": "editor"}).json()["token"]
    c = as_()
    c.headers["authorization"] = f"Bearer {raw}"
    assert c.get("/api/changes").status_code == 200
    assert vote(c, draft(facts_v3)).status_code == 403
    as_("eve@x.co").delete("/api/tokens/1")
    assert c.get("/api/changes").status_code == 401


# ---- approval
def test_high_risk_needs_two_other_people(as_, facts_v3):
    cid = draft(facts_v3, by="bob@x.co")
    bob, cat, eve = as_("bob@x.co"), as_("cat@x.co"), as_("eve@x.co")
    assert vote(bob, cid).status_code == 403
    assert vote(cat, cid).json() == {"status": "in_review", "approvals": 1, "needed": 2}
    assert vote(cat, cid).json()["approvals"] == 1                      # the same person twice is one approval
    assert release.current_id() is None
    assert vote(eve, cid).json()["status"] == "published"
    h = as_("vic@x.co").get("/api/documents").json()[0]
    assert h["approved_by"] == "cat@x.co, eve@x.co"
    assert vote(eve, cid).status_code == 409


def test_single_person_mode_is_a_marked_toggle(as_, facts_v3):
    eve, cid = as_("eve@x.co"), draft(facts_v3, by="eve@x.co")
    assert vote(eve, cid).status_code == 403
    assert eve.put("/api/settings/approval_mode", json={"value": "single", "reason": "pilot"}).status_code == 200
    assert vote(eve, cid).json()["status"] == "published"
    assert "single-person mode" in eve.get("/api/documents").json()[0]["approved_by"]
    eve.put("/api/settings/approval_mode", json={"value": "standard", "reason": "team grew"})
    assert vote(eve, draft(facts_v3, "4", by="eve@x.co")).status_code == 403
    log = eve.get("/api/audit").json()
    assert sum(a["action"] == "setting.changed" for a in log) == 2
    assert next(a for a in log if a["action"] == "change.approved")["detail"]["own_change"] is True


def test_an_own_approval_from_single_mode_does_not_count_later(as_, facts_v3):
    eve = as_("eve@x.co")
    cid = draft(facts_v3, by="eve@x.co")
    with db.session() as s:
        c = s.get(db.Change, cid)
        s.add(db.Review(change_id=cid, reviewer="eve@x.co", verdict="approve", content_sha=gov.content_sha(c), mode="single"))
    assert eve.get(f"/api/changes/{cid}").json()["approvals"] == 0


def test_approval_is_bound_to_what_was_seen(as_, facts_v3):
    cid = draft(facts_v3)
    bob, cat = as_("bob@x.co"), as_("cat@x.co")
    d = bob.get(f"/api/changes/{cid}").json()
    assert vote(bob, cid).json()["approvals"] == 1
    role = next(f["iri"] for f in d["facts"] if f["type"] == "Role")
    assert cat.post(f"/api/changes/{cid}/selection", json={"rejected": {role: "not needed"}}).status_code == 200
    assert vote(cat, cid, sha=d["content_sha"]).status_code == 409      # an old page cannot approve new content
    assert vote(cat, cid).json()["approvals"] == 1                      # bob's approval was for the old content
    assert vote(bob, cid).json()["status"] == "published"
    assert not [f for f in rules.view()["live"].values() if f["type"] == "Role"]
    every = {f["iri"]: "" for f in d["facts"]}
    assert bob.post(f"/api/changes/{draft(facts_v3, '4')}/selection", json={"rejected": every}).status_code == 422


def test_leaving_out_a_live_rule_is_high_risk_and_shown(as_, live, facts_v3):
    cid = draft([{**f, "version": "4"} for f in facts_v3], "4")
    bob = as_("bob@x.co")
    d = bob.get(f"/api/changes/{cid}").json()
    assert d["risk"] == "low" and not d["removed_rules"]
    step = next(f["iri"] for f in d["facts"] if f["type"] == "Step")
    bob.post(f"/api/changes/{cid}/selection", json={"rejected": {step: ""}})
    d = bob.get(f"/api/changes/{cid}").json()
    assert d["risk"] == "high" and d["needed"] == 2 and d["removed_rules"][0]["id"] == STEP


def test_a_change_made_before_another_went_live_is_refused(as_, live, facts_v3):
    late = draft(facts_v3, "5")
    with db.session() as s:
        s.get(db.Change, late).status = "parked"
    first = draft(facts_v3, "4")
    vote(as_("bob@x.co"), first)
    vote(as_("cat@x.co"), first)
    with db.session() as s:
        s.get(db.Change, late).status = "in_review"
    vote(as_("bob@x.co"), late)
    r = vote(as_("cat@x.co"), late)
    if r.status_code == 200:
        assert r.json()["status"] != "published"
        r = vote(as_("eve@x.co"), late)
    assert r.status_code == 409 and rules.view()["live"][STEP]["version"] == "4"


def test_retire_and_amend(as_, live):
    vic, bob, cat = as_("vic@x.co"), as_("bob@x.co"), as_("cat@x.co")
    cid = vic.post("/api/amend", json={"fact": STEP, "reason": "policy memo", "requires_auth": False}).json()["change"]
    d = bob.get(f"/api/changes/{cid}").json()
    assert d["version"] == "3.1" and d["risk"] == "high"
    vote(bob, cid)
    assert vote(cat, cid).json()["status"] == "published"
    f = rules.view()["live"][STEP]
    assert f["requires_auth"] is False and "was: SOP-PA-003 v3" in f["source"] and f["procedures"]
    cid = as_("ann@x.co").post("/api/retire", json={"doc_id": "SOP-PA-003", "reason": "old"}).json()["change"]
    vote(bob, cid)
    assert vote(cat, cid).json()["status"] == "published"
    assert STEP not in rules.view()["live"] and rules.view()["history"][0]["status"] == "retired"
    assert vic.post("/api/amend", json={"fact": STEP, "reason": "xxx", "max_days": 5}).status_code == 404


def test_an_old_version_cannot_follow_an_amendment(tmp_path, facts_v3):
    s = release.open_store(tmp_path)
    for v in ("3", "3.1"):
        release.publish(s, "D", v, graph.facts_to_quads(facts_v3, "D", v), graph.provenance_quads("D", v, source="x", sha256="x", model="m", prompt="p"))
    with pytest.raises(release.OutOfDate):
        release.publish(s, "D", "2", graph.facts_to_quads(facts_v3, "D", "2"), [])


def test_procedure_codes_go_through_review(as_, live):
    ann, bob, cat = as_("ann@x.co"), as_("bob@x.co"), as_("cat@x.co")
    assert ann.get("/api/rules/code/70553").json()["found"] is False
    cid = ann.post("/api/procedures", json={"fact": STEP, "codes": ["70553"]}).json()["change"]
    assert ann.post("/api/procedures", json={"fact": STEP, "codes": ["70553"]}).status_code == 409
    vote(bob, cid)
    assert ann.get("/api/rules/code/70553").json()["found"] is False
    vote(cat, cid)
    assert ann.get("/api/rules/code/70553").json()["found"] is True and ann.get("/api/rules/code/72148").json()["found"] is True


def test_two_last_approvals_at_once_publish_once(as_, facts_v3):
    cid = draft(facts_v3)
    clients = [as_(e) for e in ("bob@x.co", "cat@x.co", "eve@x.co")]
    sha = clients[0].get(f"/api/changes/{cid}").json()["content_sha"]
    got = []
    ts = [threading.Thread(target=lambda c=c: got.append(vote(c, cid, sha=sha))) for c in clients]
    [t.start() for t in ts]
    [t.join() for t in ts]
    with db.session() as s:
        assert s.get(db.Change, cid).status == "published"
        assert s.query(db.Audit).filter(db.Audit.action == "change.published").count() == 1
    assert gov.verify_audit()["ok"]


def test_a_changed_field_is_shown_even_when_the_words_are_the_same(as_, live, facts_v3):
    flipped = json.loads(json.dumps(facts_v3).replace('"requires_auth": "true"', '"requires_auth": "false"'))
    cid = draft(flipped, "4")
    f = next(f for f in as_("bob@x.co").get(f"/api/changes/{cid}").json()["facts"] if f["type"] == "Step")
    assert f["known"] and f["was"] == {"requires_auth": ["true"]}


def test_a_small_suggestion_does_not_push_out_a_pending_document(as_, live, facts_v3):
    big = draft(facts_v3, "4")
    assert as_("vic@x.co").post("/api/amend", json={"fact": STEP, "reason": "memo", "requires_auth": False}).status_code == 200
    bob = as_("bob@x.co")
    assert bob.get(f"/api/changes/{big}").json()["status"] == "in_review"
    newer = draft(facts_v3, "5")
    assert bob.get(f"/api/changes/{big}").json()["status"] == "replaced" and bob.get(f"/api/changes/{newer}").json()["status"] == "in_review"


def test_the_queue_shows_only_what_needs_this_person(as_, facts_v3):
    bob, cat, vic = as_("bob@x.co"), as_("cat@x.co"), as_("vic@x.co")
    cid = draft(facts_v3, by="cat@x.co")
    n = lambda c: c.get("/api/me").json()["waiting"]
    assert (n(bob), n(cat), n(vic)) == (1, 0, 0)
    vote(bob, cid)
    assert n(bob) == 0 and [c["waits_for_you"] for c in bob.get("/api/changes").json()] == [False]


def test_undo_brings_back_the_old_rule_and_silences_the_wrong_one(as_):
    f = json.loads((ROOT / "tests/fixtures/filing_v7.json").read_text())
    ann, bob, cat = as_("ann@x.co"), as_("bob@x.co"), as_("cat@x.co")
    both = lambda cid: (vote(bob, cid), vote(cat, cid))[1].json()["status"]
    assert both(draft(f, "7", "WIKI-1")) == "published"
    wrong = json.loads(json.dumps(f).replace("2026-02-01", "2026-03-01").replace('"180"', '"30"'))
    assert wrong != f and both(draft(wrong, "8", "WIKI-1")) == "published"
    from datetime import date
    late = lambda: rules.filing("commercial", date(2026, 4, 1), date(2026, 6, 1))["decision"]
    assert late() == "deny"
    cid = ann.post("/api/restore", json={"doc_id": "WIKI-1", "version": "7", "reason": "v8 was wrong"}).json()["change"]
    assert late() == "deny" and ann.get(f"/api/changes/{cid}").json()["risk"] == "high"
    assert both(cid) == "published" and late() == "on time"
    assert {h["version"]: h["status"] for h in rules.view()["history"]} == {"7": "superseded", "8": "withdrawn", "8.1": "current"}
    assert ann.post("/api/restore", json={"doc_id": "WIKI-1", "version": "8.1", "reason": "xxx"}).status_code == 404


def test_the_independent_checker_agrees_and_catches_forgery(as_, tmp_path, facts_v3, monkeypatch, capsys):
    import sys

    from ngont.store import shared
    from tools import verify_release as v

    assert "ngont" not in {l.split()[1].split(".")[0] for l in Path(v.__file__).read_text().splitlines() if l.startswith(("import ", "from "))}
    root = tmp_path / "copy"
    text = " " * 20000
    for f in facts_v3:
        a, b = f["span"]
        text = text[:a] + f["text"].ljust(b - a)[:b - a] + text[b:]
    heads = {f["heading"] for f in facts_v3} if "heading" in facts_v3[0] else {q.object.value.split("§")[1].rsplit(" chars", 1)[0] for q in graph.facts_to_quads(facts_v3, "SOP-PA-003", "3") if "§" in q.object.value}
    cid = draft(facts_v3, parts=[{"heading": h, "text": text} for h in heads])
    vote(as_("bob@x.co"), cid)
    vote(as_("cat@x.co"), cid)
    for k in shared().keys(""):
        (root / k).parent.mkdir(parents=True, exist_ok=True)
        (root / k).write_bytes(shared().get(k)[0])
    log = tmp_path / "audit.csv"
    log.write_text(as_("aud@x.co").get("/api/audit.csv").text, newline="")
    code = v.main(str(root), str(log))
    assert code == 0, capsys.readouterr().out
    trig = next(root.glob("release/*/ontology.trig"))
    good = trig.read_text()
    trig.write_text(good.replace("before scheduling an outpatient MRI", "after scheduling an outpatient MRI"))
    assert v.main(str(root), str(log)) == 1
    trig.write_text(good)
    log.write_text(log.read_text().replace("cat@x.co", "dan@x.co"), newline="")
    assert v.main(str(root), str(log)) == 1


# ---- audit
def test_audit_shows_edits_and_deletions(as_, live):
    assert gov.verify_audit()["ok"] and gov.verify_audit()["anchors"] >= 1
    with db.session() as s:
        s.query(db.Audit).filter(db.Audit.seq == 2).one().actor = "nobody"
    assert gov.verify_audit() == {"ok": False, "broken_at": 2, "records": 2, "anchors": 1}


def test_a_fully_rewritten_log_does_not_match_the_bucket(as_, live):
    with db.session() as s:
        rows = s.query(db.Audit).order_by(db.Audit.seq).all()
        prev = ""
        for a in rows:
            a.actor = "nobody"
            a.prev, a.hash = prev, gov._hash(prev, a)
            prev = a.hash
    assert gov.verify_audit()["ok"] is False


# ---- chat
class Script:
    """Plays back model replies and keeps the requests."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []
        self.messages = self.beta = NS(create=self.create)
        self.beta.messages = NS(create=self.create)

    def create(self, **kw):
        self.calls.append(json.loads(json.dumps(kw, default=str)))
        r = self.replies.pop(0)
        blocks = [NS(type="tool_use", id="t1", name=r[0], input=r[1])] if isinstance(r, tuple) else [NS(type="text", text=json.dumps(r))]
        return NS(content=blocks, stop_reason="tool_use" if isinstance(r, tuple) else "end_turn", model=kw["model"],
                  usage=NS(input_tokens=1000, output_tokens=100, cache_creation_input_tokens=0, cache_read_input_tokens=0))


OK = {"patient_data": False, "topic": "rules"}


def play(monkeypatch, *replies):
    s = Script(*replies)
    monkeypatch.setattr(claude, "client", lambda: s)
    return s


def ask(c, q="Does 72148 need prior auth?", **kw):
    return c.post("/api/chat", json={"question": q, **kw})


def test_chat_answers_with_a_checked_source(as_, live, monkeypatch):
    s = play(monkeypatch, OK, ("rules_for_code", {"code": "72148", "system": "cpt"}), {"status": "answered", "answer": "Yes.", "citations": [STEP]})
    r = ask(as_("vic@x.co")).json()
    assert r["status"] == "answered" and r["citations"][0]["source"].startswith("SOP-PA-003 v3") and r["citations"][0]["approved_by"] == "bob@x.co, cat@x.co"
    assert s.calls[0]["model"] == "claude-haiku-5-5" and s.calls[1]["model"] == "claude-sonnet-5-6"
    assert gov.spent_this_month() > 0


@pytest.mark.parametrize("cites", [[], ["SOP-FAKE-1"], [STEP, "SOP-FAKE-1"]])
def test_an_answer_without_a_real_source_is_not_given(as_, live, monkeypatch, cites):
    play(monkeypatch, OK, ("rules_for_code", {"code": "72148", "system": "cpt"}), {"status": "answered", "answer": "MADE UP", "citations": cites})
    r = ask(as_("vic@x.co")).json()
    assert r["status"] == "no_rule" and "MADE UP" not in r["answer"]


def test_patient_data_never_reaches_the_model_or_the_database(as_, live, monkeypatch):
    s = play(monkeypatch)
    r = ask(as_("vic@x.co"), "Member ID: ABC123456 needs an MRI").json()
    assert r["status"] == "blocked" and not s.calls
    play(monkeypatch, {"patient_data": True, "topic": "rules"})
    assert ask(as_("vic@x.co"), "John Smith had his MRI denied").json()["status"] == "blocked"
    with db.session() as x:
        assert x.query(db.Message).count() == 0
        assert "Smith" not in json.dumps([a.detail for a in x.query(db.Audit)])


def test_chat_prepares_but_never_changes(as_, live, monkeypatch):
    edit = {"rule_id": STEP, "reason": "memo", "new_text": None, "new_requires_auth": False, "new_denial_codes": None, "new_max_days": None, "new_effective_from": None}
    play(monkeypatch, OK, ("rules_for_code", {"code": "72148", "system": "cpt"}), ("prepare_change", edit), {"status": "answered", "answer": "Ready.", "citations": [STEP]})
    before = release.current_id()
    c = as_("vic@x.co")
    r = ask(c, "This rule is wrong").json()
    assert r["actions"][0]["edits"] == {"requires_auth": False} and release.current_id() == before
    with db.session() as s:
        assert s.query(db.Change).filter(db.Change.kind == "amendment").count() == 0
    a = r["actions"][0]
    assert c.post("/api/amend", json={"fact": a["fact"], "reason": a["reason"], **a["edits"]}).status_code == 200


def test_budget_switch_and_speed_limit(as_, live, monkeypatch):
    s, eve, vic = play(monkeypatch, *[{"patient_data": False, "topic": "greeting"}] * 5), as_("eve@x.co"), as_("vic@x.co")
    eve.put("/api/settings/chat_per_minute", json={"value": 1, "reason": "test"})
    assert ask(vic).status_code == 200 and ask(vic).status_code == 429
    eve.put("/api/settings/monthly_budget_usd", json={"value": 0, "reason": "test"})
    n = len(s.calls)
    assert ask(eve).status_code == 429 and len(s.calls) == n
    eve.put("/api/settings/chat_enabled", json={"value": False, "reason": "test"})
    assert ask(eve).status_code == 503


def test_one_user_cannot_read_anothers_chat(as_, live, monkeypatch):
    s = play(monkeypatch, *[{"patient_data": False, "topic": "greeting"}] * 2)
    r = ask(as_("vic@x.co"), "SECRET-QUESTION").json()
    ask(as_("eve@x.co"), "hello", conversation=r["conversation"])
    assert "SECRET-QUESTION" not in json.dumps(s.calls[1])
    assert as_("eve@x.co").post("/api/chat/flag", json={"message": r["id"], "conversation": r["conversation"], "comment": "xxx"}).status_code == 404


@pytest.mark.parametrize("text,hit", [("SSN 123-45-6789", True), ("MRN: 00482913", True), ("DOB 4/12/1961", True), ("Medicare 1EG4-TE5-MK72", True),
                                      ("Does CPT 72148 need auth?", False), ("Received 2026-11-30 for service on 2026-03-02", False), ("What is the member ID field called?", False),
                                      ("CARC 197 for outpatient MRI", False), ("prior authorization number format", False)])
def test_privacy_patterns(text, hit):
    assert bool(privacy.scan(text)) is hit


# ---- widget
def test_widget_sign_in(as_, app):
    eve = as_("eve@x.co")
    x = eve.post("/api/sites", json={"name": "Claims", "origins": ["https://claims.x.co"]}).json()
    now = int(time.time())
    sign = lambda key=x["key"], **kw: jwt.encode({"sub": "vic@x.co", "aud": str(x["id"]), "iat": now, "exp": now + 300, **kw}, key, "HS256")
    c = as_()
    go = lambda t: c.post("/api/widget/session", json={"site": x["id"], "token": t})
    assert go(sign(key="wrong")).status_code == 401 and go(sign(exp=now + 90000)).status_code == 401 and go(sign(aud="99")).status_code == 401
    c.headers["authorization"] = "Bearer " + go(sign()).json()["token"]
    assert c.get("/api/changes").status_code == 403                     # a widget token chats, nothing else
    assert "frame-ancestors https://claims.x.co" in c.get(f"/widget?site={x['id']}").headers["content-security-policy"]
    assert "frame-ancestors 'none'" in c.get("/").headers["content-security-policy"]
    eve.post(f"/api/sites/{x['id']}/off")
    assert c.post("/api/chat", json={"question": "hi"}).status_code == 401


# ---- sources
def wait(c, job):
    for _ in range(100):
        j = next(j for j in c.get("/api/jobs").json() if j["id"] == job)
        if j["status"] in ("done", "failed"):
            return j
        time.sleep(.05)
    raise AssertionError("job did not end")


SOP = b"# 4. Procedure\nStep 1. Obtain prior authorization before an outpatient MRI. If missing, deny with CARC 197.\nStep 2. Check that the claim form is complete. If not, deny with CARC 16.\n"


def test_upload_to_review_with_evidence(as_, monkeypatch):
    say = lambda c, t, **a: {"class": c, "text": t, "attributes": [{"name": k, "value": v} for k, v in a.items()]}
    s = play(monkeypatch, {"facts": [say("step", "Obtain prior authorization before an outpatient MRI", requires_auth="true"), say("denial_code", "CARC 197"),
                                     say("step", "Check that the claim form is complete"), say("denial_code", "CARC 16"), say("step", "A step the model made up")]})
    ann = as_("ann@x.co")
    up = lambda data, v: wait(ann, ann.post("/api/upload", files={"file": ("sop.md", data)}, data={"doc_id": "SOP-1", "version": v}).json()["job"])
    j = up(SOP, "1")
    assert j["status"] == "done", j
    d = ann.get(f"/api/changes/{j['result']['change']}").json()
    assert {f["text"][:5]: f["fields"]["cites_code"] for f in d["facts"]} == {"Obtai": ["197"], "Check": ["16"]}     # each step has its own code
    assert d["facts"][0]["evidence"]["quote"] == d["facts"][0]["text"]
    bad = up(b"Patient DOB 4/12/1961", "2")
    assert bad["status"] == "failed" and "patient" in bad["error"] and len(s.calls) == 1
    from ngont.store import shared
    assert not shared().keys("inbox/")


def test_code_repository_and_link_proposals(as_, live, monkeypatch, tmp_path):
    pytest.importorskip("tree_sitter_java")
    monkeypatch.setenv("NGONT_BUNDLED_MAPPINGS", "0")
    import shutil
    import subprocess

    src = tmp_path / "um-edits"
    shutil.copytree(ROOT / "samples/code/src", src / "src")
    for a in (["init", "-q", "-b", "main"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@x.co", "-c", "commit.gpgsign=false", "commit", "-qm", "x"]):
        subprocess.run(["git", *a], cwd=src, check=True)
    c = db.Connector(kind="git", name="r", secret="", config={"url": f"file://{src}", "branch": "main", "dialect": "oracle", "database": "oracle"})
    with pytest.raises(gov.Refused):                                    # only https may be cloned
        sources.sync_git(c, "ann@x.co")
    real = subprocess.run
    monkeypatch.setattr(sources.subprocess, "run", lambda a, env, **kw: real(a, env={**env, "GIT_ALLOW_PROTOCOL": "file"}, **kw))
    out = sources.sync_git(c, "ann@x.co")
    assert out["units"] == 5
    assert vote(as_("bob@x.co"), out["change"]).json()["status"] == "published"            # code is low risk
    links = [x for x in as_("bob@x.co").get("/api/changes?status=in_review").json() if x["kind"] == "links"]
    assert links and links[0]["created_by"] == "system"
    assert "code without policy" in {g["status"] for g in as_("vic@x.co").get("/api/gaps").json()}
    assert "skipped" in sources.sync_git(c, "ann@x.co")


def test_database_scan_finds_columns_and_drift(as_, monkeypatch, tmp_path):
    from sqlalchemy import create_engine, text

    from ngont import drift
    url = f"sqlite:///{tmp_path / 's.db'}"
    with create_engine(url).begin() as c:
        c.execute(text("create table um_auth (auth_id varchar(20), status_cd char(1))"))
    snap = sources.snapshot(url, None)
    assert set(drift.columns(snap)) == {"UM_AUTH.AUTH_ID", "UM_AUTH.STATUS_CD"}
    with pytest.raises(gov.Refused) as e:
        monkeypatch.setenv("NGONT_SECRET_DB", "postgresql+psycopg://u:HUNTER2@127.0.0.1:9/x")
        sources.sync_database(db.Connector(kind="database", name="d", config={"engine": "pg"}, secret="ngont-src-db"), "ann@x.co")
    assert "HUNTER2" not in str(e.value)


@pytest.mark.parametrize("url", ["http://x.co", "https://10.0.0.1/a", "https://metadata.google.internal/x", "file:///etc/passwd", "https://u:p@x.co/r", "https://localhost/x"])
def test_bad_source_addresses(as_, url):
    r = as_("eve@x.co").post("/api/connectors", json={"kind": "git", "name": "x", "config": {"url": url}})
    assert r.status_code == 422


def test_connectors_cannot_read_app_secrets(as_):
    r = as_("eve@x.co").post("/api/connectors", json={"kind": "git", "name": "x", "secret": "ngont-anthropic-key", "config": {"url": "https://github.com/a/b"}})
    assert r.status_code == 422


# ---- the older pipeline API
def test_pipeline_api_needs_a_token_and_safe_sources(monkeypatch, facts_v3):
    from ngont import api

    monkeypatch.setenv("NGONT_STORE", "x")
    c = TestClient(api.app)
    body = {"doc_id": "D", "version": "1", "source": "/etc/passwd", "sha256": "a"}
    assert c.post("/run", json=body).status_code == 401
    monkeypatch.setenv("NGONT_API_TOKEN", "tok")
    c.headers["authorization"] = "Bearer tok"
    assert c.post("/run", json=body).status_code == 422
    monkeypatch.setattr(api, "to_sections", lambda s: [])
    monkeypatch.setattr(extract, "facts", lambda *a: facts_v3)
    r = c.post("/run", json={**body, "source": "store:x"}).json()
    ids = [q.subject.value for q in graph.facts_to_quads(facts_v3, "D", "1")]
    ok = {"doc_id": "D", "version": "1", "approved_by": "x", "approved": ids, "draft_sha": r["draft_sha"]}
    assert c.post("/publish", json={**ok, "approved": []}).status_code == 422
    assert c.post("/publish", json={**ok, "draft_sha": "old"}).status_code == 409
    assert c.post("/publish", json=ok).status_code == 200


# ---- Google Cloud Storage
def test_gcs_store_conditions():
    pytest.importorskip("google.cloud.storage")
    from google.api_core.exceptions import PreconditionFailed

    from ngont.store import Conflict, GCSStore

    class Bucket:
        def __init__(self):
            self.o, self.n = {}, 0

        def get_blob(self, name):
            return self.blob(name, self.o[name][1]) if name in self.o else None

        def blob(self, name, gen=None):
            def up(data, content_type=None, if_generation_match=None):
                if if_generation_match is not None and if_generation_match != self.o.get(name, (0, 0))[1]:
                    raise PreconditionFailed("x")
                self.n += 1
                self.o[name] = (data, self.n)
            return NS(name=name, generation=gen, upload_from_string=up, download_as_bytes=lambda if_generation_match=None: self.o[name][0])

        def list_blobs(self, prefix):
            return [NS(name=k) for k in self.o if k.startswith(prefix)]

    b = Bucket()
    s = GCSStore("gs://b/p", NS(bucket=lambda n: b))
    assert s.get("a") is None
    s.put("a", b"1", None)
    with pytest.raises(Conflict):
        s.put("a", b"2", None)
    tag = s.get("a")[1]
    s.put("a", b"3", tag)
    with pytest.raises(Conflict):
        s.put("a", b"4", tag)
    assert s.get("a")[0] == b"3" and s.keys("") == ["a"]


@pytest.fixture(autouse=True)
def no_real_client(monkeypatch):
    monkeypatch.setattr(claude, "client", lambda: pytest.fail("a test tried to call the real API"))


def test_chat_module_schema_is_closed():
    assert all(t["strict"] and not t["input_schema"]["additionalProperties"] for t in chat.TOOLS)
    assert auth.ROLES["auditor"] == {"read", "audit"}
