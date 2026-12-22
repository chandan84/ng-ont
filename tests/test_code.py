import json
from pathlib import Path

import pytest

from ngont import code_links, code_tree, graph, release, validate
from ngont.align import read_sssom

ROOT = Path(__file__).resolve().parent.parent
TREES = sorted((ROOT / "samples" / "code" / "trees").glob("*.cst.json"))
SOP = graph.settings.sop


def java():
    return json.loads(next(p for p in TREES if ".java" in p.name).read_text())


def units(tree):
    return {u["name"]: u for u in code_tree.lift(tree)["units"]}


def edit(tree, old, new, kind=None):
    for n in code_tree.walk(tree["root"]):
        if n.get("text") == old and (kind is None or n["type"] == kind):
            n["text"] = new
    return tree


@pytest.fixture
def store(tmp_path, facts_v3):
    s = release.open_store(tmp_path)
    release.publish(s, "SOP-PA-003", "3", graph.facts_to_quads(facts_v3, "SOP-PA-003", "3"), [])
    release.set_mappings(s, read_sssom(ROOT / "mappings" / "claims.sssom.tsv"))
    code = code_tree.load(TREES)
    release.publish(s, code["doc_id"], code["version"], code_tree.quads(code), [])
    return s


def query(store, name):
    from pyoxigraph import Store

    view = Store()
    from pyoxigraph import Quad
    view.extend(Quad(*t) for t in release.current_triples(store))
    res = view.query((ROOT / "queries" / name).read_text())
    return [{v.value: s[v].value for v in res.variables if s[v] is not None} for s in res]


def test_sample_trees_match_their_source():
    for p in TREES:
        t = json.loads(p.read_text())
        src = (ROOT / "samples" / "code" / t["path"]).read_bytes()
        for n in code_tree.walk(t["root"]):
            if "text" in n:
                a, b = n["span"]
                assert src[a:b].decode() == n["text"]


def test_lift_java_and_python():
    u = units(java())
    auth = u["PriorAuthEdit.requirePriorAuth"]
    assert auth["codes"] == ["197"] and auth["sops"] == ["SOP-PA-003"] and "needsAuth" in auth["calls"]
    assert "UM_AUTH.AUTH_ID" in auth["columns"] and "UM_AUTH.EXP_DT" in auth["columns"]    # split SQL is joined
    assert u["PriorAuthEdit.requireReferringProvider"]["codes"] == ["16"]
    py = units(json.loads(next(p for p in TREES if ".py" in p.name).read_text()))
    assert py["expiring_auths"]["columns"] == ["UM_AUTH.AUTH_EXPIRY_DT", "UM_AUTH.AUTH_ID"]


def test_comments_do_not_change_the_logic_hash_but_code_does():
    name = "PriorAuthEdit.requireReferringProvider"
    before = units(java())[name]["logic_hash"]
    commented = java()
    body = next(n for n in code_tree.walk(commented["root"]) if n["type"] == "block")
    body["children"].insert(1, {"type": "line_comment", "span": [0, 0], "lines": [1, 1], "text": "// note"})
    assert units(commented) == units(java())
    assert units(edit(java(), "16", "197"))[name]["logic_hash"] != before


def test_numbers_and_bad_sql_are_not_guessed():
    t = edit(java(), "deny", "log")                    # a code-like string outside a denial call is ignored
    assert all(not u["codes"] for u in units(t).values())
    t = edit(java(), "SELECT CPT FROM UM_AUTH_RULE WHERE CPT = ?", "SELECT FROM WHERE (")
    assert code_tree.lift(t)["skipped_sql"] == ["src/PriorAuthEdit.java lines 23-25"]
    assert code_tree.sql_columns("SELECT AUTH_ID FROM A JOIN B ON A.ID = B.ID", "oracle") == {"A.ID", "B.ID"}


def test_unknown_language_and_mixed_commits_fail(tmp_path):
    with pytest.raises(ValueError, match="no profile"):
        code_tree.lift({**java(), "language": "klingon"})
    other = tmp_path / "x.json"
    other.write_text(json.dumps({**java(), "commit": "zzz"}))
    with pytest.raises(ValueError, match="one repo and commit"):
        code_tree.load([*TREES, other])


def test_unknown_carc_fails_shacl():
    code = code_tree.load(TREES)
    ok, report = validate.check_quads(code_tree.quads(code))
    assert ok, report
    code["units"][0]["codes"] = ["999"]
    assert not validate.check_quads(code_tree.quads(code))[0]


def test_link_gaps_and_impact(store):
    rows = code_links.propose(store)
    assert len(rows) == 1 and rows[0]["confidence"] == .95
    status = lambda: sorted((r["status"], r["code"]) for r in query(store, "policy_code_gaps.rq"))
    assert status() == [("code without policy", "16"), ("code without policy", "197"), ("policy without code", "197")]
    assert code_links.apply(store, rows) == rows                 # nobody reviewed them yet
    rows = [{**r, "reviewer_label": "um-policy"} for r in rows]
    assert code_links.apply(store, rows) == []
    assert status() == [("code without policy", "16"), ("implemented", "197")]
    hit = {r["unit"]: r["reach"] for r in query(store, "code_impact.rq") if r["column"].endswith("AUTH_EXPIRY_DT")}
    assert hit == {"expiring_auths": "direct", "send_expiry_letters": "through a call"}


def test_links_go_stale_when_either_side_changes(store, facts_v2):
    rows = code_links.propose(store)
    assert code_links.apply(store, [{**rows[0], "logic_hash": "old"}])            # code changed
    release.publish(store, "SOP-PA-003", "4", graph.facts_to_quads(facts_v2, "SOP-PA-003", "4"), [])
    assert code_links.apply(store, rows) == rows                                   # SOP step changed


def test_rejected_callee_leaves_no_dangling_call(tmp_path):
    s = release.open_store(tmp_path)
    code = code_tree.load(TREES)
    qs = code_tree.quads(code)
    keep = {q.subject.value for q in qs} - {code_tree.unit_iri(code["doc_id"], u).value
                                            for u in code["units"] if u["name"] == "PriorAuthEdit.needsAuth"}
    release.publish(s, code["doc_id"], code["version"], qs, [], approved=keep)
    assert validate.check_quads([q for q in s])[0]


def test_api_run_code_then_publish(store_dir, monkeypatch):
    from ngont import api

    monkeypatch.setattr(api.lineage, "emit", lambda e: None)
    r = api.run_code(api.Merged(trees=[str(p) for p in TREES], source="git", sha256="x"))
    assert r["doc_id"] == "CODE-um-edits" and r["added"] and release.current_id() is None      # nothing live before approval
    ids = [code_tree.unit_iri(r["doc_id"], u).value for u in code_tree.load(TREES)["units"]]
    d = api.Decision(doc_id=r["doc_id"], version=r["version"], approved_by="t", approved=ids)
    p = api.publish(d)
    assert p["graphs"] == 4 and len(p["links_to_review"]) == 4           # no SOP in this store, so its links wait
    assert b"PriorAuthEdit.requirePriorAuth" in release.current_file("ontology.ttl")
    again = api.publish(d)                                               # n8n retried
    assert again["triples"] == p["triples"]
