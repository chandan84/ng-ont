"""HTTP endpoints n8n calls. Each stage is idempotent, so n8n retries are safe."""
import json

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from pyoxigraph import RdfFormat, parse, serialize

from ngont import extract, graph, lineage, release, validate
from ngont.align import read_sssom
from ngont.config import settings
from ngont.parse import to_sections

app = FastAPI(title="ng-ont pipeline", version="2.0.0")


class Approved(BaseModel):
    doc_id: str
    version: str
    source: str            # path or URL of the approved file
    sha256: str


class Decision(BaseModel):
    doc_id: str
    version: str
    approved: list[str]                # IRIs of approved facts
    rejected: dict[str, str] = {}      # IRI -> reason (feeds the gold set and GEPA)


def _draft_path(doc_id: str, version: str):
    return settings.draft_dir / f"{doc_id}-v{version}.trig"


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.post("/run")
def run(evt: Approved):
    facts = extract.facts(to_sections(evt.source), evt.doc_id, evt.version)
    quads = graph.facts_to_quads(facts, evt.doc_id, evt.version)
    ok, report = validate.check_quads(quads)
    if not ok:
        raise HTTPException(status_code=422, detail=report)

    prompt = extract.load_prompt()
    prov = graph.provenance_quads(evt.doc_id, evt.version, source=evt.source, sha256=evt.sha256,
                                  model=settings.extract_model, prompt=prompt["version"])
    settings.draft_dir.mkdir(parents=True, exist_ok=True)
    serialize(quads + prov, str(_draft_path(evt.doc_id, evt.version)), RdfFormat.TRIG)

    store = release.open_store()
    current = next((g for g in release.current_graphs(store)
                    if str(g.value).startswith(f"{settings.graph_base}{evt.doc_id}/")), None)
    return {"doc_id": evt.doc_id, "version": evt.version, **release.diff(store, current, quads)}


@app.post("/publish")
def publish(d: Decision):
    quads = list(parse(path=str(_draft_path(d.doc_id, d.version)), format=RdfFormat.TRIG))
    reg = settings.registry
    data = [q for q in quads if str(q.graph_name.value) != reg]
    prov = [q for q in quads if str(q.graph_name.value) == reg]

    store = release.open_store()
    release.publish(store, d.doc_id, d.version, data, prov, approved=set(d.approved))
    mappings = settings.release_dir.parent / "mappings" / "claims.sssom.tsv"
    rows = read_sssom(mappings) if mappings.exists() else []
    if rows:
        release.set_mappings(store, rows)
    ok, report = validate.check_turtle(serialize(release.current_triples(store), format=RdfFormat.TURTLE))
    if not ok:
        raise HTTPException(status_code=422, detail=report)
    if rows:
        lineage.emit(lineage.mapping_event(rows, f"{d.doc_id}-v{d.version}"))
    stats = release.write(store)
    (settings.draft_dir / f"{d.doc_id}-v{d.version}.rejected.json").write_text(json.dumps(d.rejected, indent=1))
    return stats


class AlignRequest(BaseModel):
    columns_tsv: str = "out/columns.tsv"      # iri<TAB>label, exported after the nightly scan
    use_llm: bool = True


@app.post("/align")
def align(req: AlignRequest):
    import csv

    from ngont.align import align_terms, write_sssom

    store = release.open_store()
    terms = [t.object.value for t in release.current_triples(store) if str(t.predicate.value) == settings.sop + "label"]
    with open(req.columns_tsv, newline="") as f:
        columns = {r["iri"]: r["label"] for r in csv.DictReader(f, delimiter="\t")}
    rows = align_terms(terms, columns, use_llm=req.use_llm)
    out = settings.draft_dir / "proposed.sssom.tsv"
    write_sssom(rows, out)
    return {"proposals": len(rows), "file": str(out)}
