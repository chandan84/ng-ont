"""Claim code -> rule, approver, timely filing, database drift, constants and SQL files."""
import json
from datetime import date
from pathlib import Path

import pytest

from ngont import code_tree, drift, graph, release, service_codes, validate

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).parent / "fixtures"


def tree(lang):
    return json.loads(next((ROOT / "samples/code/trees").glob(f"*.{lang}.cst.json")).read_text())


# ---- procedure codes
def test_claim_code_finds_the_rule_and_unknown_code_goes_to_a_person():
    m = pytest.importorskip("agents.mcp_server")
    hit = m.rules_for_code(" 72148 ")
    assert hit["found"] and hit["rules"][0]["code"] == "197" and hit["rules"][0]["span"].startswith("SOP-PA-003 v3")
    miss = m.rules_for_code("99213")
    assert not miss["found"] and "person" in miss["next"]
    assert not m.rules_for_code("2148")["found"]                    # part of a code is not a match


def test_code_rows_need_a_reviewer_and_a_live_step(tmp_path, facts_v3):
    s = release.open_store(tmp_path)
    release.publish(s, "SOP-PA-003", "3", graph.facts_to_quads(facts_v3, "SOP-PA-003", "3"), [])
    ok = {"step_id": "sop:SOP-PA-003-6ea2bec359", "code_system": "cpt", "code": "72148", "reviewer_label": "x"}
    bad = [{**ok, "reviewer_label": ""}, {**ok, "step_id": "sop:gone"}]
    assert service_codes.apply(s, [ok, *bad]) == bad


# ---- approver
def test_approver_is_required_and_stored(tmp_path, facts_v3):
    from pydantic import ValidationError

    from ngont.api import Decision

    with pytest.raises(ValidationError):
        Decision(doc_id="D", version="1", approved=[])
    s = release.open_store(tmp_path)
    prov = graph.provenance_quads("SOP-PA-003", "3", source="x.pdf", sha256="a", model="m", prompt="p")
    release.publish(s, "SOP-PA-003", "3", graph.facts_to_quads(facts_v3, "SOP-PA-003", "3"), prov, approved_by="um-policy")
    rows = list(s.query((ROOT / "queries/history.rq").read_text()))
    assert rows[0]["approved_by"].value == "um-policy"


# ---- timely filing
@pytest.fixture
def limits():
    from pyoxigraph import RdfFormat, Store

    s = Store()
    s.load(path=str(ROOT / "release/ontology.trig"), format=RdfFormat.TRIG)
    res = s.query((ROOT / "queries/filing_limits.rq").read_text())
    return [{v.value: r[v].value for v in res.variables} for r in res]


@pytest.mark.parametrize("lob,service,received,decision,limit", [
    ("commercial", "2026-03-02", "2026-11-30", "deny", 180),
    ("commercial", "2026-01-31", "2026-11-30", "on time", 365),       # served before the new limit began
    ("commercial", "2026-02-01", "2026-07-31", "on time", 180),       # day 180 is still on time
    ("commercial", "2026-02-01", "2026-08-01", "deny", 180),          # day 181 is not
    ("medicare advantage", "2026-03-02", "2026-11-30", "on time", 365),
    ("medicaid", "2026-03-02", "2026-11-30", "review", None),
    ("commercial", "2023-06-01", "2023-07-01", "review", None),       # before any approved limit
    ("commercial", "2026-03-02", "2026-03-01", "review", None),
])
def test_timely_filing(limits, lob, service, received, decision, limit):
    from agents.timely_filing import check

    r = check(limits, lob, date.fromisoformat(service), date.fromisoformat(received))
    assert r["decision"] == decision and r.get("limit") == limit
    if decision == "deny":
        assert r["carc"] == "29" and r["source"].startswith("WIKI-884213 v7") and r["approved_by"] == "claims-policy"


def test_a_correction_with_the_same_start_date_wins(limits):
    from agents.timely_filing import check

    v7 = next(r for r in limits if r["lob"] == "commercial" and r["max_days"] == "180")
    fixed = {**v7, "max_days": "200", "approved_at": "2026-03-01T00:00:00+00:00"}
    assert check([fixed, *limits], "commercial", date(2026, 3, 2), date(2026, 11, 30))["limit"] == 200


def test_new_limit_is_one_changed_value_and_missing_date_is_blocked(tmp_path):
    v6, v7 = (json.loads((FIX / f"filing_v{v}.json").read_text()) for v in "67")
    s = release.open_store(tmp_path)
    old = release.publish(s, "W", "6", graph.facts_to_quads(v6, "W", "6"), [])
    d = release.diff(s, old, graph.facts_to_quads(v7, "W", "7"))
    assert [x for x in d["added"] if "max_days" in x][0].count("180") == 1 and sum("max_days" in x for x in d["added"]) == 1
    del v7[0]["attrs"]["effective_from"]
    ok, report = validate.check_quads(graph.facts_to_quads(v7, "W", "7"))
    assert not ok and "effective_from" in report


# ---- database drift (fixtures are real SchemaCrawler 18.1 output)
def scan(name):
    return (FIX / f"scan_{name}.txt").read_text()


def test_drift_reports_what_a_change_touches():
    found = drift.changes(scan("before"), scan("after"))
    assert {c["column"]: c["change"] for c in found} == {
        "UM_AUTH.AUTH_EXPIRY_DT": "added", "V_AUTH.AUTH_ID": "removed", "UM_AUTH.AUTH_STATUS_CD": "type"}
    got = {c["column"]: c for c in drift.impact(release.open_store(ROOT / "release"), "oracle",
                                                [*found, {"column": "UM_AUTH.AUTH_ID", "change": "type"}])}
    assert got["UM_AUTH.AUTH_ID"]["steps"] == ["SOP-PA-003 v3 §4. Procedure chars 8-70"]
    assert any("PriorAuthEdit.java lines 9-21" in x for x in got["UM_AUTH.AUTH_ID"]["code"])
    assert len(got["UM_AUTH.AUTH_EXPIRY_DT"]["code"]) == 2 and got["UM_AUTH.AUTH_STATUS_CD"]["code"] == []


def test_column_list_uses_the_database_comment():
    assert "db/oracle/UM_AUTH.AUTH_ID\tUM_AUTH.AUTH_ID: Prior authorization number" in drift.column_list("oracle", scan("after"))


def test_first_scan_and_broken_scan():
    assert drift.changes(None, scan("after")) == []
    with pytest.raises(ValueError, match="scan failed"):
        drift.changes(scan("before"), "connection refused")


def test_nightly_scan_through_the_api():
    from ngont import api
    from ngont.store import shared

    shared().put("snapshots/oracle/2026-12-20.txt", scan("before").encode())
    shared().put("snapshots/oracle/2026-12-21.txt", scan("after").encode())
    r = api.drift_check(api.Scan(engine="oracle", day="2026-12-21"))
    assert len(r["changes"]) == 3 and r["compared_with"].endswith("2026-12-20.txt")
    assert shared().get("columns/oracle.tsv")


# ---- template spreadsheets
def test_template_sheet_is_read_without_an_llm(tmp_path):
    pytest.importorskip("pandas")
    from ngont import api
    from ngont.store import shared

    shared().put("inbox/SOP-PA-011.csv", b"Step #,Action,Auth required,Denial code,Owner\n1,Check eligibility,N,,UM\n2,Deny when no auth is on file,Y,197,UM\n")
    r = api.run(api.Approved(doc_id="SOP-PA-011", version="2", source="store:inbox/SOP-PA-011.csv", sha256="x", template="step-table-v2"))
    codes = [x for x in r["added"] if "cites_code" in x]
    assert len(codes) == 1 and "197" in codes[0]


# ---- code: constants, run-time SQL, .sql files
def swap(t, method, replacement):
    """Replace the "197" string in a method with another node."""
    for n in code_tree.walk(t["root"]):
        for i, c in enumerate(n.get("children", [])):
            if c["type"] == "string_literal" and code_tree.leaf_text(c) == '"197"':
                n["children"][i] = replacement
    return t


NAME = {"type": "identifier", "span": [0, 0], "lines": [1, 1], "text": "AUTH_MISSING"}


def test_constant_in_another_file_is_resolved_and_changes_the_hash():
    t = swap(tree("java"), "requirePriorAuth", NAME)
    unit = lambda env: next(u for u in code_tree.lift(t, shared=env)["units"] if u["name"].endswith("requirePriorAuth"))
    assert unit({"AUTH_MISSING": "197"})["codes"] == ["197"] and unit({})["codes"] == []
    assert unit({"AUTH_MISSING": "197"})["logic_hash"] != unit({"AUTH_MISSING": "16"})["logic_hash"]


def test_run_time_sql_is_listed_not_guessed():
    t = tree("java")
    for n in code_tree.walk(t["root"]):
        if n["type"] == "binary_expression" and "SELECT AUTH_ID" in code_tree.leaf_text(n):
            n["children"][2] = {**NAME, "text": "whereClause"}
    out = code_tree.lift(t)
    assert out["skipped_sql"] == ["src/PriorAuthEdit.java lines 9-21"]
    assert next(u for u in out["units"] if u["name"].endswith("requirePriorAuth"))["columns"] == []


def test_sql_file():
    text = ("CREATE VIEW V_OPEN_AUTH AS\nSELECT AUTH_ID FROM UM_AUTH;\n\nUPDATE UM_AUTH SET AUTH_STATUS_CD = 'X' WHERE AUTH_ID = 1;\n"
            "SELECT FROM WHERE (;\n")
    t = {"repo": "r", "commit": "c", "path": "a.sql", "language": "sql", "sql_dialect": "oracle", "database": "oracle",
         "root": {"type": "source_file", "span": [0, len(text)], "lines": [1, 6], "text": text}}
    out = code_tree.lift(t)
    assert [(u["name"], u["lines"], u["columns"]) for u in out["units"]] == [
        ("V_OPEN_AUTH", [1, 2], ["UM_AUTH.AUTH_ID"]), ("statement 2", [4, 4], ["UM_AUTH.AUTH_ID", "UM_AUTH.AUTH_STATUS_CD"])]
    assert out["skipped_sql"] == ["a.sql lines 5-5"]
    assert validate.check_quads(code_tree.quads({"doc_id": "CODE-r", "version": "c", "units": out["units"]}))[0]
