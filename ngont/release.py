"""Release store: every approved SOP version and code commit kept as its own named graph.

release/ontology.trig   full history: all versions + registry (PROV-O)   <- source of truth
release/ontology.ttl    current view: union of each SOP's current version (the Turtle deliverable)

pyoxigraph (Rust) does the merge, diff and serialization in-process, much faster than pure-Python rdflib.
"""
import fcntl
import os
from contextlib import contextmanager
from pathlib import Path

from pyoxigraph import Literal, NamedNode, Quad, RdfFormat, Store, Triple, serialize

from ngont.config import settings
from ngont.graph import NGONT, graph_iri

STATUS = NamedNode(NGONT + "status")
PREFIXES = {
    "sop": settings.sop,
    "skos": "http://www.w3.org/2004/02/skos/core#",
    "prov": "http://www.w3.org/ns/prov#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
    "ngont": NGONT,
}


@contextmanager
def publish_lock(release_dir: Path | None = None):
    """One publisher at a time on this host. Several API hosts need a shared lock instead (Postgres)."""
    d = release_dir or settings.release_dir
    d.mkdir(parents=True, exist_ok=True)
    with (d / ".lock").open("w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def open_store(release_dir: Path | None = None) -> Store:
    store = Store()                                         # in-memory; the TriG file in Git is the truth
    trig = (release_dir or settings.release_dir) / "ontology.trig"
    if trig.exists():
        store.load(path=str(trig), format=RdfFormat.TRIG)
    return store


def current_graphs(store: Store) -> list[NamedNode]:
    reg = NamedNode(settings.registry)
    return [q.subject for q in store.quads_for_pattern(None, STATUS, Literal("current"), reg)]


def _set_status(store: Store, g: NamedNode, status: str) -> None:
    reg = NamedNode(settings.registry)
    for q in list(store.quads_for_pattern(g, STATUS, None, reg)):
        store.remove(q)
    store.add(Quad(g, STATUS, Literal(status), reg))


def diff(store: Store, old: NamedNode | None, new_quads: list[Quad]) -> dict:
    """Triples added/removed between an SOP's current version and a draft."""
    def triples(qs):
        return {(q.subject, q.predicate, q.object) for q in qs}

    before = triples(store.quads_for_pattern(None, None, None, old)) if old else set()
    after = triples(new_quads)
    fmt = lambda t: " ".join(str(x) for x in t)
    return {"added": sorted(map(fmt, after - before)), "removed": sorted(map(fmt, before - after))}


def publish(store: Store, doc_id: str, version: str, draft: list[Quad], prov: list[Quad],
            approved: set[str] | None = None) -> NamedNode:
    """Add the approved part of a draft as a new named graph and make it the current version."""
    g = graph_iri(doc_id, version)
    keep = [q for q in draft if approved is None or str(q.subject.value) in approved]
    dropped = {q.subject for q in draft} - {q.subject for q in keep}
    keep = [q for q in keep if not (q.object in dropped and q.predicate.value == settings.sop + "calls")]
    for q in keep:
        store.add(Quad(q.subject, q.predicate, q.object, g))
    for q in prov:
        store.add(q)
    for old in current_graphs(store):
        if str(old.value).startswith(f"{settings.graph_base}{doc_id}/"):
            _set_status(store, old, "superseded")
    _set_status(store, g, "current")
    return g


def set_mappings(store: Store, rows: list[dict]) -> NamedNode:
    """Replace the mappings graph with the approved SSSOM rows (as SKOS triples)."""
    g = NamedNode(settings.graph_base + "mappings")
    for q in list(store.quads_for_pattern(None, None, None, g)):
        store.remove(q)
    expand = {"sop:": settings.sop, "skos:": PREFIXES["skos"], "db:": settings.base + "db/"}

    def iri(curie: str) -> NamedNode:
        for p, ns in expand.items():
            if curie.startswith(p):
                return NamedNode(ns + curie[len(p):])
        return NamedNode(curie)

    for r in rows:
        store.add(Quad(iri(r["subject_id"]), iri(r["predicate_id"]), iri(r["object_id"]), g))
    _set_status(store, g, "current")
    return g


def current_triples(store: Store) -> list[Triple]:
    seen, out = set(), []
    for g in current_graphs(store):
        for q in store.quads_for_pattern(None, None, None, g):
            t = (q.subject, q.predicate, q.object)
            if t not in seen:
                seen.add(t)
                out.append(Triple(*t))
    return out


def write(store: Store, release_dir: Path | None = None) -> dict:
    d = release_dir or settings.release_dir
    d.mkdir(parents=True, exist_ok=True)
    store.dump(str(d / ".ontology.trig"), RdfFormat.TRIG, prefixes=PREFIXES)
    triples = current_triples(store)
    serialize(triples, str(d / ".ontology.ttl"), RdfFormat.TURTLE, prefixes=PREFIXES)
    for name in ("ontology.trig", "ontology.ttl"):          # swap in whole files: readers never see half a release
        os.replace(d / f".{name}", d / name)
    return {"graphs": len(current_graphs(store)), "triples": len(triples)}
