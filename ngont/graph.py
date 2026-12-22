"""Facts -> quads. One named graph per SOP version; provenance in the registry graph.

Fact IRIs are content-addressed (doc + class + normalized text), so the same fact keeps
the same IRI across versions and version-to-version diffs are meaningful.
"""
import hashlib
from datetime import datetime, timezone

from pyoxigraph import Literal, NamedNode, Quad

from ngont.config import settings

RDF_TYPE = NamedNode("http://www.w3.org/1999/02/22-rdf-syntax-ns#type")
XSD = "http://www.w3.org/2001/XMLSchema#"
PROV = "http://www.w3.org/ns/prov#"
NGONT = "https://w3id.org/ngont/"
CLASSES = {"step": "Step", "term": "Term", "role": "Role", "filing_limit": "FilingLimit"}


def sop(local: str) -> NamedNode:
    return NamedNode(settings.sop + local)


def prov(local: str) -> NamedNode:
    return NamedNode(PROV + local)


def ng(local: str) -> NamedNode:
    return NamedNode(NGONT + local)


def graph_iri(doc_id: str, version: str) -> NamedNode:
    return NamedNode(f"{settings.graph_base}{doc_id}/v{version}")


def norm(text: str) -> str:
    return " ".join(text.lower().split())


def fact_iri(doc_id: str, cls: str, text: str) -> NamedNode:
    h = hashlib.sha256(f"{doc_id}|{cls}|{norm(text)}".encode()).hexdigest()[:10]
    return sop(f"{doc_id}-{h}")


def term_iri(label: str) -> NamedNode:
    return sop("".join(w.capitalize() for w in norm(label).split()))


def codes_by_step(fs: list[dict]) -> dict[int, list[str]]:
    """A denial code belongs to the closest step written before it, not to every step in the section."""
    steps = sorted((i for i, f in enumerate(fs) if f["class"] == "step"), key=lambda i: fs[i]["span"][0])
    out: dict[int, list[str]] = {}
    for f in fs:
        if f["class"] == "denial_code" and steps:
            before = [i for i in steps if fs[i]["span"][0] <= f["span"][0]]
            out.setdefault((before or steps[:1])[-1], []).append(f["text"].split()[-1])
    return out


def facts_to_quads(facts: list[dict], doc_id: str, version: str) -> list[Quad]:
    g = graph_iri(doc_id, version)
    quads: list[Quad] = []
    by_section: dict[str, list[dict]] = {}
    for f in facts:
        by_section.setdefault(f["section"], []).append(f)

    for section, fs in by_section.items():
        codes = [f["text"].split()[-1] for f in fs if f["class"] == "denial_code"]
        terms = [term_iri(f["text"]) for f in fs if f["class"] == "term"]
        near = codes_by_step(fs)
        for i, f in enumerate(fs):
            cls = CLASSES.get(f["class"])
            if not cls:
                continue
            a, b = f["span"]
            span = f"{doc_id} v{version} §{section} chars {a}-{b}"
            # a filing limit is named by its line of business, so a new number shows as one changed value
            name = f["attrs"]["lob"] if cls == "FilingLimit" else f["text"]
            s = term_iri(name) if cls == "Term" else fact_iri(doc_id, f["class"], name)
            quads.append(Quad(s, RDF_TYPE, sop(cls), g))
            if cls == "Step":
                quads.append(Quad(s, sop("text"), Literal(f["text"]), g))
                if "requires_auth" in f.get("attrs", {}):
                    flag = str(f["attrs"]["requires_auth"]).lower() == "true"
                    quads.append(Quad(s, sop("requires_auth"),
                                      Literal("true" if flag else "false", datatype=NamedNode(XSD + "boolean")), g))
                own = f.get("attrs", {}).get("cites_code")           # template rows carry their own code
                for c in ([own] if isinstance(own, str) else own) if own else near.get(i, []):
                    quads.append(Quad(s, sop("cites_code"), Literal(c), g))
                for t in terms:
                    quads.append(Quad(s, sop("mentions"), t, g))
            elif cls == "FilingLimit":
                quads.append(Quad(s, sop("text"), Literal(f["text"]), g))
                for k, dt in (("lob", None), ("max_days", "integer"), ("counted_from", None), ("effective_from", "date")):
                    if k in f["attrs"]:                      # a missing one fails SHACL, so it cannot slip through
                        v = str(f["attrs"][k])
                        quads.append(Quad(s, sop(k), Literal(v, datatype=NamedNode(XSD + dt)) if dt else Literal(v), g))
                for c in codes:
                    quads.append(Quad(s, sop("cites_code"), Literal(c), g))
            else:
                quads.append(Quad(s, sop("label"), Literal(f["text"]), g))
            quads.append(Quad(s, sop("source_span"), Literal(span), g))
    return _merge_repeats(quads)


def _merge_repeats(quads: list[Quad]) -> list[Quad]:
    """A document may say the same thing twice. That is one fact, cited where it stands first.
    If one place asks for prior authorization and another does not, it is asked for. Two different filing limits
    for one line of business stay in conflict, so the schema check refuses them."""
    first, auth, out = set(), sop("requires_auth"), []
    needed = {q.subject for q in quads if q.predicate == auth and q.object.value == "true"}
    for q in dict.fromkeys(quads):
        if q.predicate in (sop("text"), sop("label"), sop("source_span")):
            if (q.subject, q.predicate) in first:
                continue
            first.add((q.subject, q.predicate))
        if q.predicate == auth and q.object.value == "false" and q.subject in needed:
            continue
        out.append(q)
    return out


def provenance_quads(doc_id: str, version: str, *, source: str, sha256: str, model: str,
                     prompt: str, status: str = "draft", when: datetime | None = None) -> list[Quad]:
    """PROV-O record for one SOP version, in the registry graph."""
    when = when or datetime.now(timezone.utc)
    g, reg = graph_iri(doc_id, version), NamedNode(settings.registry)
    run = NamedNode(f"{settings.base}run/{doc_id}/v{version}/{when:%Y%m%dT%H%M%SZ}")
    src = NamedNode(f"urn:sha256:{sha256}")
    ts = Literal(when.isoformat(), datatype=NamedNode(XSD + "dateTime"))
    return [
        Quad(g, RDF_TYPE, prov("Entity"), reg),
        Quad(g, prov("wasDerivedFrom"), src, reg),
        Quad(g, prov("wasGeneratedBy"), run, reg),
        Quad(g, prov("generatedAtTime"), ts, reg),
        Quad(g, ng("docId"), Literal(doc_id), reg),
        Quad(g, ng("version"), Literal(version), reg),
        Quad(g, ng("status"), Literal(status), reg),
        Quad(src, ng("location"), Literal(source), reg),
        Quad(run, RDF_TYPE, prov("Activity"), reg),
        Quad(run, ng("model"), Literal(model), reg),
        Quad(run, ng("promptVersion"), Literal(prompt), reg),
    ]
