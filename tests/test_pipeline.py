from datetime import datetime, timezone

from pyoxigraph import RdfFormat, parse

from ngont import cache, graph, release, validate
from ngont.align import align_terms, read_sssom, write_sssom
from ngont.drift import changed_sections
from ngont.lineage import mapping_event
from ngont.parse import split_sections

WHEN = datetime(2026, 12, 20, tzinfo=timezone.utc)


def prov(doc, v):
    return graph.provenance_quads(doc, v, source=f"s3://sops/{doc}_v{v}.pdf", sha256="abc",
                                  model="test-model", prompt="v1-seed", when=WHEN)


def test_split_sections():
    md = "# SOP\nintro\n## 4. Procedure\nStep 4. Do it.\n\n## 5. Exceptions\nNone."
    s = split_sections(md)
    assert [x["heading"] for x in s] == ["SOP", "4. Procedure", "5. Exceptions"]
    assert s[1]["text"] == "Step 4. Do it."


def test_fact_iris_are_stable_across_versions():
    a = graph.fact_iri("SOP-PA-003", "step", "Obtain  prior Authorization")
    b = graph.fact_iri("SOP-PA-003", "step", "obtain prior authorization")
    assert a == b


def test_quads_go_to_version_graph(facts_v3):
    quads = graph.facts_to_quads(facts_v3, "SOP-PA-003", "3")
    assert {str(q.graph_name.value) for q in quads} == {"https://payer.example/graph/SOP-PA-003/v3"}
    preds = {str(q.predicate.value).rsplit("/", 1)[-1] for q in quads}
    assert {"text", "requires_auth", "cites_code", "mentions", "source_span", "label"} <= preds


def test_shacl_passes_and_fails(facts_v3):
    ok, report = validate.check_quads(graph.facts_to_quads(facts_v3, "SOP-PA-003", "3"))
    assert ok, report
    bad = '@prefix sop: <https://payer.example/sop/> . sop:x a sop:Step ; sop:text "no span" .'
    ok, report = validate.check_turtle(bad)
    assert not ok and "source_span" in report


def test_publish_versions_history_and_current_view(tmp_path, facts_v2, facts_v3):
    store = release.open_store(tmp_path)
    release.publish(store, "SOP-PA-003", "2", graph.facts_to_quads(facts_v2, "SOP-PA-003", "2"), prov("SOP-PA-003", "2"))
    old = release.current_graphs(store)[0]

    draft = graph.facts_to_quads(facts_v3, "SOP-PA-003", "3")
    d = release.diff(store, old, draft)
    assert any("Obtain prior authorization" in x for x in d["added"])
    assert any("Obtain auth before MRI" in x for x in d["removed"])

    release.publish(store, "SOP-PA-003", "3", draft, prov("SOP-PA-003", "3"))
    stats = release.write(store, tmp_path)
    assert stats["graphs"] == 1

    ttl = (tmp_path / "ontology.ttl").read_text()
    assert "Obtain prior authorization" in ttl and "Obtain auth before MRI" not in ttl   # current view only
    trig = list(parse(path=str(tmp_path / "ontology.trig"), format=RdfFormat.TRIG))
    texts = {q.object.value for q in trig if str(q.predicate.value).endswith("/text")}
    assert {"Obtain auth before MRI", "Obtain prior authorization before scheduling an outpatient MRI"} <= texts
    statuses = {(str(q.subject.value)[-2:], q.object.value) for q in trig if str(q.predicate.value).endswith("status")}
    assert statuses == {("v2", "superseded"), ("v3", "current")}


def test_publish_keeps_only_approved(tmp_path, facts_v3):
    store = release.open_store(tmp_path)
    draft = graph.facts_to_quads(facts_v3, "SOP-PA-003", "3")
    step = str(graph.fact_iri("SOP-PA-003", "step", facts_v3[0]["text"]).value)
    release.publish(store, "SOP-PA-003", "3", draft, prov("SOP-PA-003", "3"), approved={step})
    subjects = {str(t.subject.value) for t in release.current_triples(store)}
    assert subjects == {step}


def test_cache_hits_skip_compute(tmp_path):
    calls = []
    k = cache.key(text="x", prompt="p1", model="m", schema="s")
    for _ in range(3):
        cache.cached("extract", k, lambda: calls.append(1) or [{"class": "step"}], root=tmp_path)
    assert len(calls) == 1
    assert cache.key(text="x", prompt="p2", model="m", schema="s") != k


def test_drift_only_changed_sections(tmp_path):
    state = tmp_path / "s.json"
    s1 = [{"heading": "A", "text": "one"}, {"heading": "B", "text": "two"}]
    assert len(changed_sections("D", s1, state)) == 2
    s2 = [{"heading": "A", "text": "one"}, {"heading": "B", "text": "two, edited"}]
    assert [x["heading"] for x in changed_sections("D", s2, state)] == ["B"]


def test_alignment_sssom_and_openlineage(tmp_path):
    cols = {"https://payer.example/db/oracle/UM_AUTH.AUTH_ID": "UM_AUTH.AUTH_ID: prior authorization number",
            "https://payer.example/db/oracle/CLM_LINE.PAID_AMT": "CLM_LINE.PAID_AMT: paid amount"}
    rows = align_terms(["prior authorization number"], cols, use_llm=False, min_conf=0.5)
    assert rows[0]["object_id"].endswith("UM_AUTH.AUTH_ID")
    write_sssom(rows, tmp_path / "m.sssom.tsv")
    back = read_sssom(tmp_path / "m.sssom.tsv")
    assert back[0]["subject_id"] == "sop:PriorAuthorizationNumber"

    ev = mapping_event(back, "test")
    facet = ev.outputs[0].facets["columnLineage"]
    field = facet.fields["PriorAuthorizationNumber"].inputFields[0]
    assert (field.namespace, field.name, field.field) == ("oracle://claims", "UM_AUTH", "AUTH_ID")
