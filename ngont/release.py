"""Releases: every approved SOP version and code commit kept as its own named graph.

In the shared store:
  release/<id>/ontology.trig   full history: all versions + registry (PROV-O)   <- source of truth
  release/<id>/ontology.ttl    current view: union of each source's current version (the Turtle deliverable)
  release/current.json         which <id> is live

A release folder is never changed after it is written. Publishing writes a new folder, then switches
current.json only if nobody switched it first. Readers always see one whole release, and two servers
publishing at once cannot lose each other's work: the slower one starts again from the new release.
"""
import json
import random
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from pyoxigraph import Literal, NamedNode, Quad, RdfFormat, Store, Triple, serialize

from ngont.config import ROOT, settings
from ngont.graph import NGONT, graph_iri
from ngont.store import Conflict, shared

STATUS = NamedNode(NGONT + "status")
PREFIXES = {
    "sop": settings.sop,
    "skos": "http://www.w3.org/2004/02/skos/core#",
    "prov": "http://www.w3.org/ns/prov#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
    "ngont": NGONT,
}


POINTER = "release/current.json"


def open_store(folder: Path) -> Store:
    """Load a release from a plain folder, such as the copy in Git."""
    store = Store()
    if (folder / "ontology.trig").exists():
        store.load(path=str(folder / "ontology.trig"), format=RdfFormat.TRIG)
    return store


def current_id() -> str | None:
    hit = shared().get(POINTER)
    return json.loads(hit[0])["id"] if hit else None


def file_or_sample(name: str) -> bytes:
    """The live file. Only a development setup (no NGONT_STORE) falls back to the sample in this repo."""
    data = current_file(name)
    if data is None:
        if not settings.is_dev:
            raise RuntimeError(f"nothing is published in {settings.store}; check NGONT_STORE or publish first")
        data = (ROOT / "release" / name).read_bytes()
    return data


def current_file(name: str) -> bytes | None:
    rid = current_id()
    if not rid:
        return None
    hit = shared().get(f"release/{rid}/{name}")
    if not hit:
        raise RuntimeError(f"release {rid} is live but {name} is missing from the store")
    return hit[0]


def load() -> tuple[Store, str | None]:
    """The live release, and the tag commit() needs to replace it."""
    store, hit = Store(), shared().get(POINTER)
    if not hit:
        return store, None
    data = shared().get(f"release/{json.loads(hit[0])['id']}/ontology.trig")
    if not data:
        raise RuntimeError("the live release is missing from the store")
    store.load(data[0], format=RdfFormat.TRIG)
    return store, hit[1]


def commit(store: Store, tag: str | None) -> dict:
    """Write a new release and make it live. Raises Conflict if another server published since load()."""
    rid = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"
    triples, where = current_triples(store), shared()
    where.put(f"release/{rid}/ontology.trig", store.dump(format=RdfFormat.TRIG, prefixes=PREFIXES))
    where.put(f"release/{rid}/ontology.ttl", serialize(triples, format=RdfFormat.TURTLE, prefixes=PREFIXES))
    where.put(POINTER, json.dumps({"id": rid, "triples": len(triples)}).encode(), tag)
    return {"release": rid, "graphs": len(current_graphs(store)), "triples": len(triples)}


def update(change, tries: int = 12) -> dict:
    """Load, change, commit; start again if another server got there first."""
    for n in range(tries):
        store, tag = load()
        extra = change(store) or {}
        try:
            return {**commit(store, tag), **extra}
        except Conflict:
            time.sleep(random.uniform(0, min(2.0, 0.05 * 2 ** n)))
    raise Conflict("too many servers are publishing at once; try again")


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


def _order(version: str) -> tuple[int, ...] | None:
    """3 -> (3,), 3.1 -> (3, 1). None for a commit hash, which has no order."""
    parts = version.split(".")
    return tuple(map(int, parts)) if all(p.isdigit() for p in parts) else None


class OutOfDate(Exception):
    """An older version tried to replace a newer one."""


def publish(store: Store, doc_id: str, version: str, draft: list[Quad], prov: list[Quad],
            approved: set[str] | None = None, approved_by: str = "", when: datetime | None = None) -> NamedNode:
    """Add the approved part of a draft as a new named graph and make it the current version."""
    g, reg = graph_iri(doc_id, version), NamedNode(settings.registry)
    if any(store.quads_for_pattern(g, STATUS, Literal("superseded"), reg)):
        raise OutOfDate(f"{doc_id} v{version} was already replaced by a newer version")
    live = [q.object.value for old in current_graphs(store) if old.value.startswith(f"{settings.graph_base}{doc_id}/")
            for q in store.quads_for_pattern(old, NamedNode(NGONT + "version"), None, reg)]
    mine = _order(version)
    if mine and any((o := _order(v)) and o > mine for v in live):
        raise OutOfDate(f"{doc_id} v{live[0]} is already live, so v{version} cannot replace it")
    for old in [*store.quads_for_pattern(None, None, None, g), *store.quads_for_pattern(g, None, None, reg)]:
        store.remove(old)                                  # publishing the same version again replaces it cleanly
    keep = [q for q in draft if approved is None or str(q.subject.value) in approved]
    dropped = {q.subject for q in draft} - {q.subject for q in keep}
    keep = [q for q in keep if q.object not in dropped]            # no link may point at a rejected fact
    for q in keep:
        store.add(Quad(q.subject, q.predicate, q.object, g))
    for q in prov:
        store.add(q)
    if approved_by:
        at = (when or datetime.now(timezone.utc)).isoformat()
        store.add(Quad(g, NamedNode(NGONT + "approvedBy"), Literal(approved_by), reg))
        store.add(Quad(g, NamedNode(NGONT + "approvedAt"),
                       Literal(at, datatype=NamedNode("http://www.w3.org/2001/XMLSchema#dateTime")), reg))
    for old in current_graphs(store):
        if str(old.value).startswith(f"{settings.graph_base}{doc_id}/"):
            _set_status(store, old, "superseded")
    _set_status(store, g, "current")
    return g


def withdraw(store: Store, doc_id: str, after: str, before: str) -> None:
    """After an undo, the versions in between never count again, not even for past dates of service."""
    reg, low, high = NamedNode(settings.registry), _order(after), _order(before)
    for q in list(store.quads_for_pattern(None, NamedNode(NGONT + "docId"), Literal(doc_id), reg)):
        v = _order(next(store.quads_for_pattern(q.subject, NamedNode(NGONT + "version"), None, reg)).object.value)
        if v and low < v < high:
            _set_status(store, q.subject, "withdrawn")


def retire(store: Store, doc_id: str, by: str, when: datetime | None = None) -> NamedNode:
    """Take a source out of force. Its versions stay in the history."""
    reg = NamedNode(settings.registry)
    for g in current_graphs(store):
        if g.value.startswith(f"{settings.graph_base}{doc_id}/"):
            _set_status(store, g, "retired")
            store.add(Quad(g, NamedNode(NGONT + "retiredBy"), Literal(by), reg))
            store.add(Quad(g, NamedNode(NGONT + "retiredAt"), Literal((when or datetime.now(timezone.utc)).isoformat()), reg))
            return g
    raise OutOfDate(f"{doc_id} is not live")


def expand(curie: str) -> NamedNode:
    """Raises ValueError when the result is not a valid IRI."""
    for p, ns in {"sop:": settings.sop, "skos:": PREFIXES["skos"], "db:": settings.base + "db/"}.items():
        if curie.startswith(p):
            return NamedNode(ns + curie[len(p):])
    return NamedNode(curie)


def set_mappings(store: Store, rows: list[dict]) -> NamedNode:
    """Replace the mappings graph with the approved SSSOM rows (as SKOS triples)."""
    g = NamedNode(settings.graph_base + "mappings")
    for q in list(store.quads_for_pattern(None, None, None, g)):
        store.remove(q)
    for r in rows:
        if not r["reviewer_label"].strip():            # a proposal nobody reviewed is not a fact
            continue
        store.add(Quad(expand(r["subject_id"]), expand(r["predicate_id"]), expand(r["object_id"]), g))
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


def write(store: Store, folder: Path) -> dict:
    """Write a release to a plain folder (the sample in Git, tests)."""
    folder.mkdir(parents=True, exist_ok=True)
    triples = current_triples(store)
    store.dump(str(folder / "ontology.trig"), RdfFormat.TRIG, prefixes=PREFIXES)
    serialize(triples, str(folder / "ontology.ttl"), RdfFormat.TURTLE, prefixes=PREFIXES)
    return {"graphs": len(current_graphs(store)), "triples": len(triples)}
