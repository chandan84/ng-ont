"""One test for each problem that the code review and the security review found."""
import io
import json
import os
import subprocess
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace as NS

import jwt
import pytest

pytest.importorskip("sqlalchemy")
pytest.importorskip("anthropic")
from ngont import align, claude, graph, release, validate  # noqa: E402
from ngont.control import db, privacy, rules, sources  # noqa: E402
from ngont.control import governance as gov  # noqa: E402
from ngont.store import mapping, shared  # noqa: E402
from tests.test_control import ROOT, SOP, STEP, app, as_, draft, live, no_real_client, play, vote, wait  # noqa: E402, F401

FILING = json.loads((ROOT / "tests/fixtures/filing_v7.json").read_text())


def fact(cls, text, doc, version="1", section="1", at=0, **attrs):
    return {"class": cls, "text": text, "attrs": attrs, "span": [at, at + len(text)], "doc": doc, "version": version, "section": section}


def both(as_, cid):
    vote(as_("bob@x.co"), cid)
    return vote(as_("cat@x.co"), cid)


def program(as_, role="editor"):
    c = as_()
    c.headers["authorization"] = "Bearer " + as_("eve@x.co").post("/api/tokens", json={"name": "n8n", "role": role}).json()["token"]
    return c


def widget(as_, email="vic@x.co", name="Claims"):
    x = as_("eve@x.co").post("/api/sites", json={"name": name, "origins": ["https://claims.x.co"]}).json()
    now = int(time.time())
    c = as_()
    r = c.post("/api/widget/session", json={"site": x["id"], "token": jwt.encode({"sub": email, "aud": str(x["id"]), "iat": now, "exp": now + 300}, x["key"], "HS256")})
    if r.status_code == 200:
        c.headers["authorization"] = "Bearer " + r.json()["token"]
    return c, r


# ---- approval
def test_a_second_correction_never_undoes_the_first(as_):
    f = [fact("step", "Ask for authorization first", "A", requires_auth="true"), fact("step", "Send the form", "A", at=90, requires_auth="true")]
    both(as_, draft(f, "1", "A"))
    x, y = sorted(rules.view()["live"])
    vic = as_("vic@x.co")
    one, two = (vic.post("/api/amend", json={"fact": i, "reason": "memo", "requires_auth": False}).json()["change"] for i in (x, y))
    assert both(as_, one).json()["status"] == "published"
    assert both(as_, two).status_code == 409                             # said out loud, not silently undone
    now = rules.view()["live"]
    assert now[x]["requires_auth"] is False and now[y]["requires_auth"] is True
    again = vic.post("/api/amend", json={"fact": y, "reason": "memo", "requires_auth": False}).json()["change"]
    assert both(as_, again).json()["status"] == "published"
    assert {rules.view()["live"][i]["requires_auth"] for i in (x, y)} == {False}
    assert {h["version"] for h in rules.view()["history"]} == {"1", "1.1", "1.2"}


def test_publishing_again_after_a_lost_answer_is_safe(as_, live):
    cid = as_("vic@x.co").post("/api/amend", json={"fact": STEP, "reason": "memo", "requires_auth": False}).json()["change"]
    both(as_, cid)
    with db.session() as s:
        s.get(db.Change, cid).status = "publishing"                     # as if the database had failed after the release
    assert as_("bob@x.co").post(f"/api/changes/{cid}/publish").json()["status"] == "published"


def test_a_retirement_can_be_finished_after_a_lost_answer(as_, live):
    cid = as_("ann@x.co").post("/api/retire", json={"doc_id": "SOP-PA-003", "reason": "old"}).json()["change"]
    both(as_, cid)
    with db.session() as s:
        s.get(db.Change, cid).status = "publishing"
    assert as_("bob@x.co").post(f"/api/changes/{cid}/publish").json()["status"] == "published"


def test_the_owner_of_a_token_cannot_approve_what_it_sent(as_, live):
    cid = program(as_).post("/api/amend", json={"fact": STEP, "reason": "memo", "requires_auth": False}).json()["change"]
    eve = as_("eve@x.co")                                                # she made the token
    assert vote(eve, cid).status_code == 403 and eve.get("/api/me").json()["waiting"] == 0
    assert vote(as_("bob@x.co"), cid).json() == {"status": "in_review", "approvals": 1, "needed": 2}
    assert vote(as_("cat@x.co"), cid).json()["status"] == "published"


def test_a_widget_change_needs_two_others_and_names_its_site(as_, facts_v3):
    both(as_, draft([*facts_v3, *FILING], "3"))
    limit = next(k for k, f in rules.view()["live"].items() if f["type"] == "Step")
    c, _ = widget(as_, "bob@x.co")                                       # whoever holds the key can say this is bob
    cid = c.post("/api/amend", json={"fact": limit, "reason": "memo", "text": "A new wording of the step"}).json()["change"]
    d = as_("cat@x.co").get(f"/api/changes/{cid}").json()
    assert d["created_by"].startswith("widget:") and d["created_by"].endswith("bob@x.co") and d["needed"] == 2
    assert vote(as_("bob@x.co"), cid).status_code == 403
    assert vote(as_("eve@x.co"), cid).json()["status"] == "in_review"    # an admin alone is not enough
    actor = next(a["actor"] for a in as_("aud@x.co").get("/api/audit").json() if a["action"] == "change.submitted")
    assert actor.startswith("widget:")


def test_low_risk_through_a_program_needs_two(as_, live, facts_v3):
    with db.session() as s:
        s.add(db.ApiToken(name="t", role="editor", digest="d", expires_at=db.now(), created_by="ann@x.co"))
    with db.session() as s:
        tid = s.query(db.ApiToken).one().id
    cid = draft(facts_v3, "4", by=f"token:{tid}:t")
    d = as_("bob@x.co").get(f"/api/changes/{cid}").json()
    assert d["risk"] == "low" and d["needed"] == 2
    as_("eve@x.co").put("/api/settings/approval_mode", json={"value": "single", "reason": "pilot"})
    assert vote(as_("bob@x.co"), cid).json()["status"] == "published"    # alone, one approval is enough and stays marked


def test_removing_or_rewording_a_plain_step_is_high_risk(as_):
    f = [fact("step", "MRI requests go to the medical director", "P"), fact("step", "File the letter", "P", at=80)]
    both(as_, draft(f, "1", "P"))
    plain = next(i for i, x in rules.view()["live"].items() if "MRI" in x["text"])
    cid = as_("vic@x.co").post("/api/amend", json={"fact": plain, "reason": "memo", "text": "MRI requests go to nobody"}).json()["change"]
    bob = as_("bob@x.co")
    assert bob.get(f"/api/changes/{cid}").json()["risk"] == "high"
    cid = draft([{**x, "version": "2"} for x in f], "2", "P")
    assert bob.get(f"/api/changes/{cid}").json()["risk"] == "low"
    bob.post(f"/api/changes/{cid}/selection", json={"rejected": {gov.sop(plain).value: "x"}})
    assert vote(bob, cid).json() == {"status": "in_review", "approvals": 1, "needed": 2}


def test_a_change_that_cannot_go_live_can_be_closed_or_replaced(as_, live, facts_v3):
    vic, bob = as_("vic@x.co"), as_("bob@x.co")
    a, b = (vic.post("/api/amend", json={"fact": STEP, "reason": "memo", "requires_auth": False}).json()["change"] for _ in "ab")
    both(as_, draft(facts_v3, "4"))
    assert both(as_, a).status_code == 409 and both(as_, b).status_code == 409
    n = lambda: bob.get("/api/overview").json()["failed_changes"]
    assert n() == 2
    assert vote(bob, a, "reject").json()["status"] == "rejected" and n() == 1
    vic.post("/api/amend", json={"fact": STEP, "reason": "memo", "requires_auth": False})
    assert n() == 0 and bob.get(f"/api/changes/{b}").json()["status"] == "replaced"


# ---- links
def test_a_malformed_link_never_blocks_later_releases(as_, live, facts_v3, monkeypatch):
    row = {"subject_id": "sop:PriorAuthorizationNumber", "predicate_id": "skos:exactMatch", "object_id": "db:oracle/A.B: auth number",
           "mapping_justification": "x", "confidence": 1, "reviewer_label": ""}
    assert gov.submit_links("claims.sssom.tsv", [row], "ann@x.co", "links") is None
    cid = gov.submit(kind="links", doc_id="claims.sssom.tsv", title="links", by="ann@x.co", payload={"file": "claims.sssom.tsv", "rows": [row]})
    assert vote(as_("bob@x.co"), cid).status_code == 409                 # even if one gets this far
    assert "auth number" not in mapping("claims.sssom.tsv")
    assert as_("bob@x.co").get(f"/api/changes/{cid}").json()["status"] == "failed"
    assert vote(as_("bob@x.co"), draft(facts_v3, "4")).json()["status"] == "published"


def test_links_of_a_failed_change_are_taken_back(as_, live, facts_v3, monkeypatch):
    before = mapping("service_codes.tsv")
    cid = as_("ann@x.co").post("/api/procedures", json={"fact": STEP, "codes": ["70553"]}).json()["change"]
    real = release.update
    monkeypatch.setattr(release, "update", lambda c: (_ for _ in ()).throw(gov.Conflict("busy")))
    assert both(as_, cid).status_code == 409
    monkeypatch.setattr(release, "update", real)
    assert "70553" not in mapping("service_codes.tsv") and before.count("72148") == mapping("service_codes.tsv").count("72148")
    assert vote(as_("bob@x.co"), cid, "reject").json()["status"] == "rejected"
    vote(as_("bob@x.co"), draft(facts_v3, "4"))
    assert not rules.for_code("70553") and rules.for_code("72148")


def test_an_unexpected_error_leaves_a_change_that_can_be_closed(as_, live, monkeypatch):
    cid = as_("vic@x.co").post("/api/amend", json={"fact": STEP, "reason": "memo", "requires_auth": False}).json()["change"]
    monkeypatch.setattr(release, "update", lambda c: (_ for _ in ()).throw(OSError("bucket")))
    assert both(as_, cid).status_code == 503
    assert vote(as_("bob@x.co"), cid, "reject").json()["status"] == "rejected"


def test_links_that_are_live_but_not_saved_are_finished_by_a_retry(as_, live, monkeypatch):
    cid = as_("ann@x.co").post("/api/procedures", json={"fact": STEP, "codes": ["70553"]}).json()["change"]
    real = gov._merge_links
    monkeypatch.setattr(gov, "_merge_links", lambda c, by: (_ for _ in ()).throw(OSError("bucket")))
    assert both(as_, cid).status_code == 503 and "70553" not in mapping("service_codes.tsv")
    assert vote(as_("bob@x.co"), cid, "reject").status_code == 409       # it is live, so it cannot be called rejected
    monkeypatch.setattr(gov, "_merge_links", real)
    assert as_("bob@x.co").post(f"/api/changes/{cid}/publish").json()["status"] == "published"
    assert "70553" in mapping("service_codes.tsv") and rules.for_code("70553")


def test_links_waiting_to_be_saved_survive_the_next_release(as_, live, facts_v3, monkeypatch):
    cid = as_("ann@x.co").post("/api/procedures", json={"fact": STEP, "codes": ["70553"]}).json()["change"]
    real = gov._merge_links
    monkeypatch.setattr(gov, "_merge_links", lambda c, by: (_ for _ in ()).throw(OSError("bucket")))
    both(as_, cid)
    monkeypatch.setattr(gov, "_merge_links", real)
    assert vote(as_("bob@x.co"), draft(facts_v3, "4")).json()["status"] == "published"
    assert rules.for_code("70553") and as_("bob@x.co").get(f"/api/changes/{cid}").json()["status"] == "published"


def test_a_store_that_is_down_is_recorded_and_can_be_finished_later(as_, live, monkeypatch):
    cid = as_("vic@x.co").post("/api/amend", json={"fact": STEP, "reason": "memo", "requires_auth": False}).json()["change"]
    vote(as_("bob@x.co"), cid)
    with db.session() as s:
        s.get(db.Change, cid).status = "publishing"
    real = release.load
    monkeypatch.setattr(release, "load", lambda: (_ for _ in ()).throw(OSError("bucket")))
    with pytest.raises(gov.Refused, match="does not answer"):
        gov.publish(cid)
    monkeypatch.setattr(release, "load", real)
    with db.session() as s:
        assert "does not answer" in s.get(db.Change, cid).error
    assert gov.publish(cid)["status"] == "published"


def test_publishing_twice_at_once_publishes_once(as_, live):
    from concurrent.futures import ThreadPoolExecutor

    cid = as_("vic@x.co").post("/api/amend", json={"fact": STEP, "reason": "memo", "requires_auth": False}).json()["change"]
    vote(as_("bob@x.co"), cid)
    with db.session() as s:
        c = s.get(db.Change, cid)
        c.status = "publishing"
    with ThreadPoolExecutor(4) as pool:
        assert {r["status"] for r in pool.map(lambda _: gov.publish(cid), range(4))} == {"published"}
    assert [a["action"] for a in as_("aud@x.co").get("/api/audit").json()].count("change.published") == 2      # this one, and the one of the fixture


def test_a_correction_of_replaced_content_is_refused_even_with_the_same_version(as_, live, facts_v3):
    a = as_("vic@x.co").post("/api/amend", json={"fact": STEP, "reason": "memo", "requires_auth": False}).json()["change"]
    assert both(as_, draft(facts_v3[1:], "3")).json()["status"] == "published"
    assert both(as_, a).status_code == 409


def test_a_change_cannot_be_closed_while_it_goes_live(as_, live, monkeypatch):
    cid = as_("vic@x.co").post("/api/amend", json={"fact": STEP, "reason": "memo", "requires_auth": False}).json()["change"]
    real = release.update
    monkeypatch.setattr(release, "update", lambda c: (_ for _ in ()).throw(gov.Conflict("busy")))
    both(as_, cid)
    seen = []
    monkeypatch.setattr(release, "update", lambda c: seen.append(vote(as_("cat@x.co"), cid, "reject").status_code) or real(c))
    assert as_("bob@x.co").post(f"/api/changes/{cid}/publish").json()["status"] == "published" and seen == [409]


def test_one_unusable_reply_does_not_lose_the_other_terms(monkeypatch):
    cols = {"https://x/db/pg/T.A": "T.A: auth number", "https://x/db/pg/T.B": "T.B: claim number"}
    good = {"column": "https://x/db/pg/T.B", "predicate": "exactMatch", "confidence": .9}
    s = play(monkeypatch, "not json", good)
    monkeypatch.setattr(claude, "text_of", lambda r: "```json\n{}" if r.content[0].text == '"not json"' else r.content[0].text)
    rows = align.align_terms(["auth number", "claim number", "Claim  Number"], cols)
    assert [r["object_id"] for r in rows] == ["https://x/db/pg/T.B"]
    assert s.calls[0]["output_config"]["format"]["type"] == "json_schema"
    play(monkeypatch, {**good, "column": "https://x/db/pg/MADE.UP"})
    assert align.align_terms(["claim number"], cols) == []


# ---- filing limits
def late(day, lob="commercial"):
    return rules.filing(lob, day, day + timedelta(days=100))


def test_a_repeated_publish_keeps_the_first_approval_date(as_):
    both(as_, draft(limit("1", 180), "1", "F"))
    cid = draft(limit("2", 90), "2", "F")
    both(as_, cid)
    first = rules.view()["history"][0]["approved_at"]
    with db.session() as s:
        s.get(db.Change, cid).status = "publishing"
    assert as_("bob@x.co").post(f"/api/changes/{cid}/publish").status_code == 200
    assert rules.view()["history"][0]["approved_at"] == first


def limit(version, days, lob="commercial"):
    return [{**f, "version": version, "attrs": {**f["attrs"], "max_days": str(days), "effective_from": "2026-01-01"}} for f in FILING if f["attrs"].get("lob") == lob] + [
        fact("denial_code", "CARC 29", "F", version, FILING[0]["section"])]


def test_a_retired_document_gives_no_filing_answer(as_):
    both(as_, draft(limit("1", 180), "1", "F"))
    both(as_, draft(limit("2", 90), "2", "F"))
    assert late(date(2026, 3, 1))["decision"] == "deny"
    both(as_, as_("ann@x.co").post("/api/retire", json={"doc_id": "F", "reason": "old"}).json()["change"])
    assert late(date(2026, 3, 1))["decision"] == "review" and late(db.now().date() + timedelta(days=3))["decision"] == "review"


def test_a_limit_ends_when_a_later_version_drops_it(as_, monkeypatch, capsys):
    both(as_, draft([*limit("1", 180), *limit("1", 365, "medicare advantage")], "1", "F"))
    both(as_, draft(limit("2", 200), "2", "F"))
    soon = db.now().date() + timedelta(days=3)
    assert late(soon, "medicare advantage")["decision"] == "review"
    assert late(date(2026, 3, 1), "medicare advantage")["decision"] == "on time"       # it was in force then
    assert late(soon)["limit"] == 200
    from agents import export_rules

    rows = {(r["lob"], r["max_days"]): r["ends"] for r in export_rules.filing_rows()}  # the export says the same
    assert rows == {("commercial", "180"): "", ("commercial", "200"): "", ("medicare advantage", "365"): db.now().date().isoformat()}


# ---- repeated words
def test_a_document_may_repeat_a_term_a_step_or_a_role(as_):
    f = [fact("term", "Place of service", "R", section="1"), fact("term", "place of service", "R", section="2", at=9), fact("role", "Nurse", "R"), fact("role", "nurse", "R", section="2"),
         fact("step", "Check the form", "R", requires_auth="false"), fact("step", "Check the form", "R", section="2", requires_auth="true")]
    q = graph.facts_to_quads(f, "R", "1")
    assert validate.check_quads(q)[0]
    assert [x.object.value for x in q if x.predicate == graph.sop("requires_auth")] == ["true"]
    two = limit("1", 180) + limit("1", 90)
    assert not validate.check_quads(graph.facts_to_quads(two, "F", "1"))[0]             # two limits in conflict are never merged


def test_two_documents_may_share_a_term(as_):
    for d in ("C", "D"):
        cid = draft([fact("term", "Place of service", d), fact("step", f"Check it for {d}", d)], "1", d)
        assert vote(as_("bob@x.co"), cid).json()["status"] == "published"
    cid = draft([fact("step", "Check it for D", "D", "2")], "2", "D")
    assert [f["text"] for f in as_("bob@x.co").get(f"/api/changes/{cid}").json()["removed_rules"]] == ["Place of service"]


# ---- people
def test_removed_people_and_strangers_cannot_use_the_widget(as_):
    assert widget(as_, "stranger@x.co")[1].status_code == 403
    c, _ = widget(as_)
    as_("eve@x.co").put("/api/users", json={"email": "vic@x.co", "role": "viewer", "active": False})
    assert c.post("/api/chat", json={"question": "hi"}).status_code == 401
    assert widget(as_)[1].status_code == 403


def test_a_long_site_name_does_not_break_the_chat(as_, monkeypatch):
    c, _ = widget(as_, name="N" * 80)
    play(monkeypatch, {"patient_data": False, "topic": "greeting"})
    assert c.post("/api/chat", json={"question": "hi"}).status_code == 200
    with db.session() as s:
        assert len(s.query(db.Message).one().channel) <= 80              # Postgres enforces this


def test_a_guessed_message_number_shows_nothing(as_, monkeypatch):
    play(monkeypatch, {"patient_data": False, "topic": "greeting"})
    m = as_("vic@x.co").post("/api/chat", json={"question": "hello"}).json()
    c, _ = widget(as_)                                                   # someone who can sign as vic
    assert c.post("/api/chat/flag", json={"message": m["id"], "conversation": "0" * 32, "comment": "xxx"}).status_code == 404


# ---- patient data
BAD = "wrong for member ID ABC123456"


def test_no_text_field_stores_patient_data(as_, live, facts_v3):
    ann, bob, eve, vic = (as_(e + "@x.co") for e in ("ann", "bob", "eve", "vic"))
    cid = draft(facts_v3, "4")
    with db.session() as s:
        s.add(db.Ticket(kind="chat", title="t", created_by="x"))
    tid = bob.get("/api/tickets").json()[0]["id"]
    step = next(f["iri"] for f in bob.get(f"/api/changes/{cid}").json()["facts"])
    tries = [
        vic.post("/api/amend", json={"fact": STEP, "reason": BAD, "requires_auth": False}), vic.post("/api/amend", json={"fact": STEP, "reason": "memo", "text": BAD}),
        vic.post("/api/amend", json={"fact": STEP, "reason": "memo", "text": "MRN\t0012345"}), vic.post("/api/amend", json={"fact": STEP, "reason": "memo", "text": "Member ID | Plan\nABC123456 | gold"}),
        ann.post("/api/upload", files={"file": ("a.md", SOP)}, data={"doc_id": "D", "version": "123-45-6789"}),
        eve.post("/api/connectors", json={"kind": "git", "name": "n", "config": {"url": "https://github.com/a/b", "branch": "MRN-0012345"}}),
        ann.post("/api/retire", json={"doc_id": "SOP-PA-003", "reason": BAD}), ann.post("/api/restore", json={"doc_id": "SOP-PA-003", "version": "3", "reason": BAD}),
        vote(bob, cid, "reject", comment=BAD), bob.post(f"/api/changes/{cid}/selection", json={"rejected": {step: BAD}}),
        bob.post(f"/api/tickets/{tid}/resolve", json={"resolution": BAD}), eve.put("/api/settings/chat_enabled", json={"value": True, "reason": BAD}),
        ann.post("/api/upload", files={"file": ("MRN_0012345.md", SOP)}, data={"doc_id": "D", "version": "1"}),
        eve.post("/api/connectors", json={"kind": "git", "name": BAD, "config": {"url": "https://github.com/a/b"}}),
        eve.post("/api/tokens", json={"name": BAD}), eve.post("/api/sites", json={"name": BAD, "origins": ["https://x.co"]})]
    assert {r.status_code for r in tries} <= {404, 422} and sum(r.status_code == 404 for r in tries) <= 1
    with db.session() as s:
        everything = json.dumps([[str(getattr(r, c.key)) for c in m.__table__.columns] for m in (db.Audit, db.Change, db.Review, db.Ticket, db.Job, db.Connector) for r in s.query(m)])
    assert "ABC123456" not in everything and "0012345" not in everything and not shared().keys("inbox/")


@pytest.mark.parametrize("text", [
    "Member ID | ABC123456", "DOB | 01/02/1960", "MRN | 0012345", "SSN: 123456789", "SSN 123 45 6789", "Date of birth: 1 January 1960", "born on 3rd March 1971",
    "| Name | Member ID |\n|---|---|\n| x | ABC123456 |", "member_id,dob,plan\nABC123456,1960-01-02,gold", "Name\tMRN\nx\t0012345", "a;SSN\nb;123456789",
    "# Sheet 1\nPlan | Date of birth\ngold | 1960-01-02 00:00:00", "**Patient number:** 99887766", "DOB: 1/2/60", "Patient DOB,x\n01/02/1960,1", "Plan | Member SSN\ngold | 123456789",
    "Member ID Number | x\nABC123456 | y", "Date of Birth (DOB) | x\n01/02/1960 | y", "a,patient_mrn\nb,0012345", "MRN: 72148",
    "Member ID | Notes\nABC123456 | Member ID verified\nDEF123456 | ok", "MRN | 12345", "MRN_12345", "Name | MRN\nx | 12345", "Name | Hospital MRN\nx | 12345", "Name | Aetna Member ID\nx | W123456"])
def test_patient_data_in_common_forms(text):
    assert privacy.scan(text)


@pytest.mark.parametrize("text", [
    "Check the member ID, then CPT 72148.", "Enter the subscriber ID, 2026-11-30 at the latest.", "Field | Type\nMember ID | text\nPlan | number", "Member ID, plan, date\nmust match, always, 2026-01-01",
    "Code | Meaning\n197 | No authorization", "Social Security number is required", "Limit applies from 1 February 2026", "Call 5551234567 for help",
    "Enter the MRN, CPT-72148", "Member ID, HCPCS-J1885", "MRN | 10-digit number", "Codes needing an MRN | Note\n72148 | x", "Name, DOB, MRN, 72148"])
def test_policy_text_is_not_mistaken_for_patient_data(text):
    assert not privacy.scan(text)


def test_every_part_of_an_office_file_is_read():
    import docx
    from docx.oxml import parse_xml
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    from pptx import Presentation
    from pptx.util import Inches

    d = docx.Document()
    d.add_paragraph("Plain words")
    d.sections[0].header.paragraphs[0].text = "HEADER-1"
    d.sections[0].footer.paragraphs[0].text = "FOOTER-1"
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    d.element.body.insert(0, parse_xml(f"<w:sdt {w}><w:sdtContent><w:p><w:r><w:t>CONTROL-1</w:t></w:r></w:p></w:sdtContent></w:sdt>"))
    d.paragraphs[0]._p.append(parse_xml(f'<w:ins {w} w:id="1" w:author="a"><w:r><w:t>INSERTED-1</w:t></w:r></w:ins>'))
    d.add_table(1, 1).cell(0, 0).add_table(1, 1).cell(0, 0).text = "NESTED-1"
    f = io.BytesIO()
    d.save(f)
    text = sources.to_markdown("a.docx", f.getvalue())
    assert all(x in text for x in ("Plain words", "HEADER-1", "FOOTER-1", "CONTROL-1", "INSERTED-1", "NESTED-1")) and text.count("Plain words") == 1

    p = Presentation()
    s = p.slides.add_slide(p.slide_layouts[6])
    t = s.shapes.add_table(1, 2, 0, 0, Inches(3), Inches(1)).table
    t.cell(0, 0).text, t.cell(0, 1).text = "Member ID", "ABC123456"
    s.shapes.add_group_shape().shapes.add_textbox(0, 0, 99, 99).text_frame.text = "GROUPED-1"
    s.notes_slide.notes_text_frame.text = "NOTE-1"
    f = io.BytesIO()
    p.save(f)
    text = sources.to_markdown("a.pptx", f.getvalue())
    assert "Member ID | ABC123456" in text and "GROUPED-1" in text and "NOTE-1" in text and privacy.scan(text)

    b = Workbook()
    b.active["A1"] = "CELL-1"
    b.active["A1"].comment = Comment("COMMENT-1", "a")
    f = io.BytesIO()
    b.save(f)
    text = sources.to_markdown("a.xlsx", f.getvalue())
    assert "CELL-1" in text and "COMMENT-1" in text


def test_wiki_tables_keep_their_rows():
    page = "<table><tr><th><p>Name</p></th><th><p>Member ID</p></th></tr><tr><td><p>x</p></td><td><p>ABC123456</p><ul><li>y</li></ul></td></tr></table><p>After</p>"
    text = sources.html_to_markdown(page)
    assert privacy.scan(text.replace("y", "")) and "Name" in text.splitlines()[0] and "Member ID" in text.splitlines()[0] and text.splitlines()[-1] == "After"


@pytest.mark.parametrize("page, want", [
    ("<table><tr><th>Member ID</th><th>x</th></tr><tr><td>ABC<span>123456</span></td><td>721<b>48</b></td></tr></table>", "| Member ID | x\n| ABC123456 | 72148"),
    ("<table><tr><td>x<td>y</table><h1>Filing</h1><p>One</p>", "| x | y\n\n# Filing\n\nOne"),
    ("<table><tr><td><h1>Filing</h1><p>One</p><h2>Two</h2><p>x</p></td></tr></table>", "# Filing\n\nOne\n\n## Two\n\nx"),
    ("<table><tr><td><div>CPT 72148</div>Requires auth</td><td>b</td></tr></table>", "| CPT 72148 Requires auth | b"),
    ("<table><tr><td>a</td><td><table><tr><th>Member ID</th><th>n</th></tr><tr><td>ABC123456</td><td>1</td></tr></table></td></tr></table>", "| a |\n| Member ID | n\n| ABC123456 | 1"),
    ("<p>a</p><table><tr><td>open", "a\nopen"),
    ("<table><tr><th>Name</th><th>Member ID</th></tr><tr><td colspan=2>Group A</td></tr><tr><td>x</td><td>ABC123456</td></tr></table>", "| Name | Member ID\n| Group A |\n| x | ABC123456"),
    ("<table><tr><th colspan=2>Name</th><th>MRN</th></tr><tr><td rowspan=2>x</td><td>y</td><td>1</td></tr><tr><td>z</td><td>2</td></tr></table>", "| Name |  | MRN\n| x | y | 1\n| x | z | 2"),
    ("<table><tr><td>90<hr>120</td><td>7<sup>1</sup></td></tr></table>", "| 90 120 | 7 1"), ("<tr><td>no table</td></tr><p>b</p>", "no table\nb")])
def test_html_tables(page, want):
    assert "\n".join(x for x in sources.html_to_markdown(page).splitlines() if x) == "\n".join(x for x in want.splitlines() if x)


def test_identifiers_in_office_tables_with_line_breaks():
    import docx
    from docx.oxml import parse_xml
    from openpyxl import Workbook
    from pptx import Presentation

    def word(change):
        d, f = docx.Document(), io.BytesIO()
        change(d)
        d.save(f)
        return sources.to_markdown("a.docx", f.getvalue())

    def table(d, move=False):
        t = d.add_table(2, 3)
        for c, x in zip(t._cells, ("Name", "", "Member ID", "x\ny", "z", "ABC123456")):
            c.text = x
        t.cell(0, 0).merge(t.cell(0, 1))
        if move:                                                         # into a content control, which python-docx does not show
            d.element.body.insert(0, box := parse_xml('<w:sdt xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:sdtContent/></w:sdt>'))
            box[0].append(t._tbl)
    for move in (False, True):
        text = word(lambda d: table(d, move))
        assert "| Name |  | Member ID\n| x y | z | ABC123456" in text and text.count("ABC123456") == 1 and privacy.scan(text)

    def deleted(d):
        w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        d.add_paragraph("Fine")._p.append(parse_xml(f'<w:del {w} w:id="1" w:author="a"><w:r><w:delText>MRN: 0012345</w:delText></w:r></w:del>'))
    with pytest.raises(sources.PatientData, match="Track Changes"):
        word(deleted)

    def harmless(d):
        w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        d.add_paragraph("72148 needs prior authorization")
        d.add_paragraph("Fine")._p.append(parse_xml(f'<w:del {w} w:id="1" w:author="a"><w:r><w:delText> MRN</w:delText></w:r></w:del>'))

    def nested(d):
        t = d.add_table(3, 2)
        for c, x in zip(t._cells, ("Name", "Member ID", "x", "", "y", "ABC123456")):
            c.text = x
        t.cell(1, 1).add_table(1, 1).cell(0, 0).text = "note"
    assert privacy.scan(word(nested))

    b, f = Workbook(), io.BytesIO()
    for row in (("Name", "Member ID"), ("x\ny", "ABC123456")):
        b.active.append(row)
    b.active.oddHeader.center.text = "HEADER-1"
    b.active.oddFooter.left.text = "MRN: 0012345"
    b.save(f)
    text = sources.to_markdown("a.xlsx", f.getvalue())
    assert privacy.scan(text) == ["medical record number", "member ID"] and "HEADER-1" in text
    assert not privacy.scan(word(harmless))
    assert privacy.scan(sources.to_markdown("a.csv", b'Name,Member ID\n"x\ny",ABC123456\n'))

    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    from pptx.opc.package import Part
    from pptx.opc.packuri import PackURI
    p, f = Presentation(), io.BytesIO()
    s = p.slides.add_slide(p.slide_layouts[6])
    x = b'<p:cmLst xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"><p:cm><p:text>MRN: 0012345</p:text></p:cm></p:cmLst>'
    s.part.relate_to(Part(PackURI("/ppt/comments/comment1.xml"), "application/xml", p.part.package, x), RT.COMMENTS)
    p.save(f)
    assert privacy.scan(sources.to_markdown("a.pptx", f.getvalue()))


def test_numbered_rows_are_not_headings():
    page = "<table><tr><th>#</th><th>Rule</th></tr><tr><td>#1</td><td>MRI needs authorization</td></tr></table>"
    assert "MRI needs authorization" in "".join(p["text"] for p in sources.sections(sources.html_to_markdown(page)))


def test_a_stray_quote_in_a_csv_hides_nothing(as_):
    with pytest.raises(sources.PatientData):
        sources.ingest("a.csv", b'Note,Name,MRN\n"open,x,0012345\nb,y,0012346\n', "D", "1", "ann@x.co", "")


def test_word_hyphens_and_diagrams():
    import docx
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.opc.packuri import PackURI
    from docx.opc.part import Part
    from docx.oxml import parse_xml

    d = docx.Document()
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    d.element.body.insert(0, parse_xml(f"<w:p {w}><w:pPr><w:tabs><w:tab/></w:tabs></w:pPr><w:r><w:t>Ask for pre</w:t><w:noBreakHyphen/><w:t>authorization</w:t></w:r></w:p>"))
    x = b'<d:m xmlns:d="urn:d" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:p><a:r><a:t>DIAGRAM-1</a:t></a:r></a:p></d:m>'
    d.part.relate_to(Part(PackURI("/word/diagrams/data1.xml"), "application/xml", x, d.part.package), RT.CHART)
    f = io.BytesIO()
    d.save(f)
    text = sources.to_markdown("a.docx", f.getvalue())
    assert text.startswith("Ask for pre-authorization\n") and "preauthorization" not in text and "DIAGRAM-1" in text


def test_pages_without_text_are_reported(monkeypatch):
    import pypdf

    words = "Claims need prior authorization here."
    monkeypatch.setattr(pypdf, "PdfReader", lambda f: NS(pages=[NS(extract_text=lambda t=t: t) for t in (words, "", words)], get_fields=lambda: {"mrn": {"/V": "0012345"}, "s": {"/FT": "/Sig", "/V": {"/Contents": b"SIGNED"}},
                                                                                            "l": {"/V": ["Gold", b"Silver"]}, "odd": {"/V": {}}, "z": {"/V": {"a": 1}}}))
    notes = []
    text = sources.to_markdown("a.pdf", b"x", notes)
    assert notes and "Page 2" in notes[0] and "0012345" in text and "SIGNED" not in text and "l: Gold, Silver" in text and "field z" in notes[-1] and privacy.scan(text)


def test_a_refused_pdf_leaves_no_copy(as_, monkeypatch):
    monkeypatch.setattr(sources, "settings", NS(docling_serve_url="http://docling"))
    seen = []
    monkeypatch.setattr(sources.parse, "convert_to_markdown", lambda s: seen.append(s) or "Member ID: ABC123456")
    ann = as_("ann@x.co")
    j = wait(ann, ann.post("/api/upload", files={"file": ("a.pdf", b"%PDF")}, data={"doc_id": "D", "version": "1"}).json()["job"])
    assert j["status"] == "failed" and seen and not shared().keys("inbox/") and not shared().keys("documents/")


# ---- sources
SAY = {"facts": [{"class": "step", "text": "Obtain prior authorization before an outpatient MRI", "attributes": []}]}


def test_an_upload_never_changes_the_evidence_of_a_live_rule(as_, monkeypatch):
    other = b"# 4. Procedure\nXXXX XX Obtain prior authorization before an outpatient MRI, always and everywhere."
    play(monkeypatch, SAY, SAY)
    first = sources.ingest("a.md", SOP, "S", "3", "ann@x.co", "")["change"]
    both(as_, first)
    src = next(f["source"] for f in rules.view()["live"].values())
    seen = as_("vic@x.co").get("/api/evidence", params={"source": src}).json()
    second = sources.ingest("a.md", other, "S", "3", "ann@x.co", "")["change"]
    assert as_("vic@x.co").get("/api/evidence", params={"source": src}).json() == seen and seen["before"] == "Step 1. "
    d = as_("bob@x.co").get(f"/api/changes/{second}").json()["facts"][0]["evidence"]
    assert d["before"] == "XXXX XX " and d["quote"].startswith("Obtain")                 # the reviewer sees the new text


def wiki(monkeypatch, pages):
    import requests

    def get(url, **kw):
        p = pages[url.rsplit("/", 1)[-1]]
        return NS(status_code=404) if p is None else NS(status_code=200, json=lambda: {"title": "T", "version": {"number": p[0]}, "body": {"view": {"value": p[1]}}})
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(sources.extract, "facts", lambda parts, d, v: [fact("step", "Send the form", d, v)] if "Send the form" in parts[-1]["text"] else [])
    c = db.Connector(kind="confluence", name="w", secret="", config={"url": "https://x.atlassian.net", "user": "u", "pages": list(pages)})
    with db.session() as s:
        s.add(c)
    return c


def test_one_bad_wiki_page_does_not_stop_the_others(as_, monkeypatch):
    c = wiki(monkeypatch, {"101": (1, "<p>Index</p>"), "102": None, "103": (1, "<p>Member ID: ABC123456</p>"), "104": (1, "<p>Send the form</p>")})
    ann = as_("ann@x.co")
    j = wait(ann, ann.post(f"/api/connectors/{c.id}/run").json()["job"])
    assert j["status"] == "failed" and "Page 102" in j["error"] and "Page 103" in j["error"] and "101" not in j["error"]
    assert [("change" in p, p.get("skipped")) for p in j["result"]["pages"]] == [(False, "no rules on this page"), (True, None)]


def test_a_wiki_page_needs_two_approvers(as_, monkeypatch):
    out = sources.sync_confluence(wiki(monkeypatch, {"104": (1, "<p>Send the form</p>")}), "system")
    d = as_("bob@x.co").get(f"/api/changes/{out['pages'][0]['change']}").json()
    assert d["risk"] == "low" and d["needed"] == 2                       # its author may be one of the approvers


def test_a_wiki_page_that_was_emptied_is_reported_while_its_old_version_waits(as_, monkeypatch):
    pages = {"104": (5, "<p>Send the form</p>")}
    c = wiki(monkeypatch, pages)
    sources.sync_confluence(c, "system")
    pages["104"] = (6, "<p>Nothing here</p>")
    assert "version 5 is still open" in sources.sync_confluence(c, "system")["failed"][0]
    with db.session() as s:
        s.query(db.Change).one().status = "failed"
    assert "version 5 is still open" in sources.sync_confluence(c, "system")["failed"][0]


def test_two_databases_of_one_kind_stay_apart(as_, monkeypatch, tmp_path):
    from sqlalchemy import create_engine, text

    monkeypatch.setitem(sources.ENGINES, "pg", "sqlite")
    cons = []
    for n in ("claims", "members"):
        url = f"sqlite:///{tmp_path / n}.db"
        with create_engine(url).begin() as c:
            c.execute(text(f"create table {n} (id int)"))
        monkeypatch.setenv(f"NGONT_SECRET_{n.upper()}", url)
        cons.append(db.Connector(kind="database", name=n, secret=f"ngont-src-{n}", config={"engine": "pg"}))
        with db.session() as s:
            s.add(cons[-1])
    today = db.now()
    [sources.sync_database(c, "system") for c in cons]
    monkeypatch.setattr(sources, "now", lambda: today + timedelta(days=1))
    assert [sources.sync_database(c, "system")["changed"] for c in cons] == [0, 0]
    seen = {}
    monkeypatch.setattr(sources.align, "align_terms", lambda labels, cols: seen.update(cols) or [])
    sources.match_columns("pg", "ann@x.co")
    assert {k.rsplit("/", 1)[-1] for k in seen} == {"CLAIMS.ID", "MEMBERS.ID"}
    as_("eve@x.co").delete(f"/api/connectors/{cons[0].id}")
    assert not shared().keys(f"sources/{cons[0].id}/")


# ---- jobs
def test_a_job_whose_server_died_can_run_again(as_, monkeypatch):
    from ngont.control import auth

    monkeypatch.setattr(auth, "verify_google_caller", lambda r: None)
    monkeypatch.setitem(sources.KINDS, "file", lambda p, by: {"ok": 1})
    monkeypatch.setattr(sources, "dispatch", lambda i: None)
    with db.session() as s:
        for started in (1, 40):
            s.add(db.Job(kind="file", title="t", payload={}, created_by="ann@x.co", status="running", started_at=db.now() - timedelta(minutes=started)))
        s.add(db.Job(kind="file", title="t", payload={}, created_by="ann@x.co", at=db.now() - timedelta(minutes=40)))
    ann = as_("ann@x.co")
    lost, dead, busy = [(j["id"], j["stuck"]) for j in ann.get("/api/jobs").json()]
    assert (lost[1], dead[1], busy[1]) == (True, True, False)
    assert ann.post(f"/internal/jobs/{busy[0]}").status_code == 503      # so the queue asks again later
    assert ann.post(f"/api/jobs/{busy[0]}/retry").status_code == 409
    assert ann.post(f"/api/jobs/{lost[0]}/retry").status_code == 200
    assert ann.post(f"/internal/jobs/{dead[0]}").status_code == 200
    assert next(j for j in ann.get("/api/jobs").json() if j["id"] == dead[0])["status"] == "done"


def test_a_job_that_cannot_start_says_so(as_, monkeypatch):
    monkeypatch.setattr(sources, "_dispatch", lambda i: (_ for _ in ()).throw(OSError("queue")))
    ann = as_("ann@x.co")
    jid = ann.post("/api/upload", files={"file": ("a.md", SOP)}, data={"doc_id": "D", "version": "1"}).json()["job"]
    assert next(j for j in ann.get("/api/jobs").json() if j["id"] == jid)["status"] == "failed"


def test_the_retries_of_the_queue_outlast_a_dead_job():
    text = (ROOT / "deploy/terraform/main.tf").read_text()
    n = lambda k: int(__import__("re").search(k + r'\s*=\s*"?(\d+)', text)[1])
    waits = [min(n("min_backoff") * 2 ** i, n("max_backoff")) for i in range(n("max_attempts") - 1)]
    assert sum(waits[:-1]) > 31 * 60


def test_a_started_job_is_not_called_failed_when_only_the_answer_was_lost(as_, monkeypatch):
    def lost(i):
        with db.session() as s:
            s.get(db.Job, i).status = "done"
        raise OSError("timeout")
    monkeypatch.setattr(sources, "_dispatch", lost)
    ann = as_("ann@x.co")
    jid = ann.post("/api/upload", files={"file": ("a.md", SOP)}, data={"doc_id": "D", "version": "1"}).json()["job"]
    assert next(j for j in ann.get("/api/jobs").json() if j["id"] == jid)["status"] == "done"


# ---- tools
def test_the_checker_accepts_a_template_and_a_widget_change(as_, tmp_path, capsys):
    import pandas as pd

    from tools import verify_release as v

    f = io.BytesIO()
    pd.DataFrame({"Step #": [1, 2, 3], "Action": ["Check auth", "Send form", None], "Auth required": ["Y", "N", ""], "Denial code": ["197", None, None], "Owner": ["UM", "UM", ""]}).to_excel(f, sheet_name="Steps", index=False)
    out = sources.ingest("steps.xlsx", f.getvalue(), "T", "1", "ann@x.co", "")
    assert out["facts"] == 2 and both(as_, out["change"]).json()["status"] == "published"
    fid = next(k for k, x in rules.view()["live"].items() if x["text"] == "Send form")
    assert rules.evidence(rules.view()["live"][fid]["source"])["quote"] == "Send form"
    both(as_, widget(as_)[0].post("/api/amend", json={"fact": fid, "reason": "memo", "requires_auth": True}).json()["change"])

    def check():
        root = tmp_path / "copy"
        for k in shared().keys(""):
            (root / k).parent.mkdir(parents=True, exist_ok=True)
            (root / k).write_bytes(shared().get(k)[0])
        (tmp_path / "a.csv").write_text(as_("aud@x.co").get("/api/audit.csv").text, newline="")
        return v.main(str(root), str(tmp_path / "a.csv")), capsys.readouterr().out
    assert check()[0] == 0, check()[1]
    log = [{"target": "change:1", "action": "change.submitted", "actor": "token:1:n8n", "detail": {"owner": "eve@x.co", "via": "token"}},
           *({"target": "change:1", "action": "change.approved", "actor": a, "detail": {"content": "c", "mode": "standard", "risk": "low"}} for a in ("eve@x.co", "bob@x.co")),
           {"target": "change:1", "action": "change.published", "actor": "system", "detail": {"content": "c"}}]
    assert v.check_approvals(log)                                        # the owner of the token does not count


def test_power_down_can_be_repeated_and_never_stops_half_way(tmp_path):
    fake = tmp_path / "gcloud"
    fake.write_text('#!/usr/bin/env bash\necho "$*" >> "$LOG"\ncase "$*" in\n *"jobs describe"*) echo "${NOW:-PAUSED}" ;;\n *"jobs pause"*) exit 1 ;;\n *"update ngont-app"*) exit "${APP:-0}" ;;\nesac\n')
    fake.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "LOG": str(tmp_path / "log")}
    go = lambda **kw: subprocess.run(["bash", str(ROOT / "deploy/power.sh"), "down", "p"], env={**env, **kw}, capture_output=True, text=True)
    assert go().returncode == 0
    r = go(NOW="ENABLED")                                                # it runs, and pausing it fails
    assert r.returncode == 1 and "nightly-job" in r.stderr and "database: NEVER" in r.stdout
    r = go(APP="1")
    assert r.returncode == 1 and "ngont-app" in r.stderr and "database: NEVER" in r.stdout and "ngont-fuseki: 0" in r.stdout


def test_claude_works_in_the_plain_pipeline_install():
    import tomllib

    extras = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["optional-dependencies"]
    assert all(any(x.startswith("anthropic") for x in extras[k]) for k in ("extract", "align"))


def test_the_optimizer_sends_claude_to_anthropic(monkeypatch):
    from ngont import optimize

    made = []

    class Stop(Exception):
        pass

    def configure(lm):
        raise Stop
    monkeypatch.setitem(sys.modules, "dspy", NS(LM=lambda m, **kw: made.append((m, kw)), configure=configure))
    with pytest.raises(Stop):
        optimize.main("x", "light")
    assert made == [("anthropic/claude-sonnet-5-6", {})]


def test_an_identifier_is_found_in_any_table_shape():
    """Random tables with merged cells, line breaks, subheadings and inner tables, in every format we read."""
    import csv
    import random

    import docx
    from openpyxl import Workbook

    rnd = random.Random(7)
    words = ["x", "a\nb", "Group | A", "#1", "", "see 72148", "12 days", 'say "hi"', "a, b; c"]
    kinds = [("Member ID", "ABC123456"), ("Patient DOB", "01/02/1960"), ("Hospital MRN", "0012345"), ("SSN", "123456789")]
    for n in range(60):
        wide, high, (head, value) = rnd.randint(2, 5), rnd.randint(1, 5), rnd.choice(kinds)
        col, row = rnd.randrange(wide), rnd.randint(1, high)
        grid = [[rnd.choice(words) for _ in range(wide)] for _ in range(high + 1)]
        grid[0] = [f"H{i}" for i in range(wide)]
        grid[0][col], grid[row][col] = head, value

        page = "<table>"
        for r, cells in enumerate(grid):
            page += "<tr>"
            c = 0
            while c < wide:
                span = 2 if c + 1 < wide and col not in (c, c + 1) and rnd.random() < .3 else 1
                inner = "<table><tr><td>n</td></tr></table>" if (r, c) != (0, col) and c != col and rnd.random() < .2 else ""
                page += f"<td colspan={span}><p>" + cells[c].replace("\n", "</p><p>") + f"</p>{inner}</td>"
                c += span
            page += "</tr>"
            if r and rnd.random() < .2:
                page += f"<tr><td colspan={wide}>Group</td></tr>"
        assert privacy.scan(sources.html_to_markdown(page + "</table>")), page

        d, f = docx.Document(), io.BytesIO()
        t = d.add_table(high + 1, wide)
        for c, x in zip(t._cells, [x for cells in grid for x in cells]):
            c.text = x
        if col > 1:
            t.cell(0, 0).merge(t.cell(0, 1))
        t.cell(high, wide - 1 if col < wide - 1 else 0).add_table(1, 1).cell(0, 0).text = "n"
        d.save(f)
        assert privacy.scan(sources.to_markdown("a.docx", f.getvalue())), grid

        b, f, out = Workbook(), io.BytesIO(), io.StringIO()
        for cells in grid:
            b.active.append(cells)
        b.save(f)
        assert privacy.scan(sources.to_markdown("a.xlsx", f.getvalue())), grid
        csv.writer(out, delimiter=rnd.choice(",;\t")).writerows(grid)
        assert privacy.scan(sources.to_markdown("a.csv", out.getvalue().encode())), out.getvalue()
