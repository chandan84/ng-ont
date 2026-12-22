"""HTTP endpoints n8n calls. Servers keep nothing of their own, so any server can answer any call,
and every stage is safe to repeat: n8n retries land on whichever server is up."""
import json
from datetime import date, datetime, timezone
from typing import Literal as OneOf

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from pyoxigraph import RdfFormat, parse, serialize

from ngont import code_links, code_tree, drift, extract, graph, lineage, release, service_codes, validate
from ngont.align import COLUMNS, SSSOM_HEADER, align_terms, rows_of, to_tsv
from ngont.config import settings
from ngont.parse import to_sections
from ngont.store import Conflict, mapping, shared

app = FastAPI(title="ng-ont pipeline", version="2.2.0")
NAME = r"^[A-Za-z0-9][A-Za-z0-9._-]*$"          # doc IDs and versions become file names and IRIs


class Approved(BaseModel):
    doc_id: str = Field(pattern=NAME)
    version: str = Field(pattern=NAME)
    source: str                                # s3://..., https://..., or store:... for the shared store
    sha256: str
    template: str | None = None                # a template spreadsheet, read by tables.py without an LLM


class Merged(BaseModel):
    trees: list[str]       # syntax trees (JSON) for every parsed file of the repo at this commit
    source: str            # repo URL
    sha256: str            # hash of the tree bundle


class Decision(BaseModel):
    doc_id: str = Field(pattern=NAME)
    version: str = Field(pattern=NAME)
    approved_by: str = Field(min_length=1)     # who approved it; stored with the version
    approved: list[str]                        # IRIs of approved facts
    rejected: dict[str, str] = {}              # IRI -> reason (feeds the gold set and GEPA)


def _draft(doc_id: str, version: str) -> str:
    return f"drafts/{doc_id}-v{version}.trig"


def _save_draft(doc_id: str, version: str, quads, prov) -> None:
    ok, report = validate.check_quads(quads)
    if not ok:
        raise HTTPException(status_code=422, detail=report)
    shared().put(_draft(doc_id, version), serialize(quads + prov, format=RdfFormat.TRIG))


def _diff(store, doc_id: str, quads) -> dict:
    live = next((g for g in release.current_graphs(store)
                 if str(g.value).startswith(f"{settings.graph_base}{doc_id}/")), None)
    return release.diff(store, live, quads)


@app.get("/healthz")
def healthz():
    """For the load balancer: a server that cannot reach the shared store takes no traffic."""
    return {"ok": True, "release": release.current_id()}


@app.post("/run")
def run(evt: Approved):
    if evt.template:
        from ngont import tables

        facts, model, prompt = tables.read(evt.source, evt.template, evt.doc_id, evt.version), "none (template)", evt.template
    else:
        facts = extract.facts(to_sections(evt.source), evt.doc_id, evt.version)
        model, prompt = settings.extract_model, extract.load_prompt()["version"]
    quads = graph.facts_to_quads(facts, evt.doc_id, evt.version)
    _save_draft(evt.doc_id, evt.version, quads, graph.provenance_quads(
        evt.doc_id, evt.version, source=evt.source, sha256=evt.sha256, model=model, prompt=prompt))
    return {"doc_id": evt.doc_id, "version": evt.version, **_diff(release.load()[0], evt.doc_id, quads)}


@app.post("/run-code")
def run_code(evt: Merged):
    """Same path as /run, for code: lift -> SHACL -> draft graph -> diff -> review."""
    code = code_tree.load(evt.trees)
    doc, ver = code["doc_id"], code["version"]
    quads = code_tree.quads(code)
    prov = graph.provenance_quads(doc, ver, source=evt.source, sha256=evt.sha256,
                                  model="none (deterministic)", prompt=f"code_profiles@{code['profile']}")
    _save_draft(doc, ver, quads, prov)

    store, _ = release.load()
    diff = _diff(store, doc, quads)
    release.publish(store, doc, ver, quads, prov)              # in-memory preview; nothing is saved
    stale = code_links.apply(store, rows_of(mapping("code_links.sssom.tsv")))
    proposals = code_links.propose(store)
    shared().put(f"drafts/proposed.{doc}.code_links.tsv", code_links.tsv(proposals).encode())
    return {"doc_id": doc, "version": ver, **diff, "link_proposals": proposals, "links_to_review": stale,
            "skipped_sql": code["skipped_sql"], "parse_errors": code["parse_errors"]}


@app.post("/publish")
def publish(d: Decision):
    draft = shared().get(_draft(d.doc_id, d.version))
    if not draft:
        raise HTTPException(status_code=404, detail=f"no draft for {d.doc_id} v{d.version}")
    quads = list(parse(draft[0], format=RdfFormat.TRIG))
    data = [q for q in quads if str(q.graph_name.value) != settings.registry]
    prov = [q for q in quads if str(q.graph_name.value) == settings.registry]
    rows = rows_of(mapping("claims.sssom.tsv"))
    when = datetime.now(timezone.utc)
    shared().put(f"decisions/{d.doc_id}-v{d.version}.json",
                 json.dumps({**d.model_dump(), "at": when.isoformat()}, indent=1).encode())

    def change(store):
        release.publish(store, d.doc_id, d.version, data, prov, approved=set(d.approved), approved_by=d.approved_by, when=when)
        release.set_mappings(store, rows)
        stale = code_links.apply(store, rows_of(mapping("code_links.sssom.tsv")))   # links whose step or code changed drop out
        stale += service_codes.apply(store, rows_of(mapping("service_codes.tsv")))
        ok, report = validate.check_turtle(serialize(release.current_triples(store), format=RdfFormat.TURTLE))
        if not ok:
            raise HTTPException(status_code=422, detail=report)
        return {"links_to_review": stale}

    try:
        result = release.update(change)
    except release.OutOfDate as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Conflict as e:
        raise HTTPException(status_code=503, detail=str(e))            # n8n retries
    if rows:
        lineage.emit(lineage.mapping_event(rows, f"{d.doc_id}-v{d.version}"))
    return result


class Scan(BaseModel):
    engine: OneOf["oracle", "db2", "pg", "mssql", "mysql"]
    day: date                                  # which scan to check


@app.post("/drift")
def drift_check(s: Scan):
    """After the nightly scan: changed columns with the SOP steps and code they touch, plus the column list for /align."""
    now = shared().get(f"snapshots/{s.engine}/{s.day}.txt")
    if not now:
        raise HTTPException(status_code=404, detail=f"no {s.engine} scan for {s.day}")
    earlier = [k for k in shared().keys(f"snapshots/{s.engine}/") if k < f"snapshots/{s.engine}/{s.day}.txt"]
    try:
        found = drift.changes(shared().get(earlier[-1])[0].decode() if earlier else None, now[0].decode())
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    shared().put(f"columns/{s.engine}.tsv", drift.column_list(s.engine, now[0].decode()).encode())
    return {"engine": s.engine, "compared_with": earlier[-1] if earlier else None,
            "changes": drift.impact(release.load()[0], s.engine, found)}


class AlignRequest(BaseModel):
    engine: OneOf["oracle", "db2", "pg", "mssql", "mysql"]
    use_llm: bool = True


@app.post("/align")
def align(req: AlignRequest):
    hit = shared().get(f"columns/{req.engine}.tsv")
    if not hit:
        raise HTTPException(status_code=404, detail=f"no column list for {req.engine}; call /drift first")
    triples = release.current_triples(release.load()[0])
    terms = {t.subject for t in triples if t.predicate == graph.RDF_TYPE and t.object == graph.sop("Term")}
    labels = [t.object.value for t in triples if t.subject in terms and t.predicate == graph.sop("label")]
    rows = align_terms(labels, {r["iri"]: r["label"] for r in rows_of(hit[0].decode())}, use_llm=req.use_llm)
    key = f"drafts/proposed.{req.engine}.sssom.tsv"
    shared().put(key, to_tsv(rows, COLUMNS, SSSOM_HEADER).encode())
    return {"proposals": len(rows), "file": key}
