"""Procedure codes -> SOP steps, so a claim's CPT code finds the rule without guessing.

mappings/service_codes.tsv holds the reviewed rows. Only the code number is stored: CPT descriptions
are licensed by the AMA. A row whose step no longer exists (the SOP was reworded) goes back to review.
"""
from pyoxigraph import NamedNode, Quad, Store

from ngont.config import settings
from ngont.graph import RDF_TYPE, sop
from ngont.release import _set_status, current_triples


def code_iri(system: str, code: str) -> NamedNode:
    return NamedNode(f"{settings.base}code/{system.lower()}/{code.strip().upper()}")


def apply(store: Store, rows: list[dict]) -> list[dict]:
    """Load reviewed rows into <graph/service-codes>. Returns the rows that need review again."""
    g = NamedNode(settings.graph_base + "service-codes")
    for q in list(store.quads_for_pattern(None, None, None, g)):
        store.remove(q)
    steps = {t.subject.value for t in current_triples(store)
             if t.predicate == RDF_TYPE and t.object == sop("Step")}
    stale = []
    for r in rows:
        step = settings.sop + r["step_id"].removeprefix("sop:")
        if step in steps and r["reviewer_label"].strip():
            store.add(Quad(NamedNode(step), sop("applies_to"), code_iri(r["code_system"], r["code"]), g))
        else:
            stale.append(r)
    _set_status(store, g, "current")
    return stale
