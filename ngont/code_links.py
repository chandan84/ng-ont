"""Code unit <-> SOP step links. Proposed by evidence, approved by a person, dropped when either end changes."""
import csv
from pathlib import Path

from pyoxigraph import Literal, NamedNode, Quad, Store

from ngont.align import read_sssom
from ngont.config import settings
from ngont.graph import RDF_TYPE, sop
from ngont.release import _set_status, current_triples

COLUMNS = ["subject_id", "predicate_id", "object_id", "mapping_justification", "confidence",
           "reviewer_label", "logic_hash", "comment"]
SKOS = "http://www.w3.org/2004/02/skos/core#"


def _view(store: Store) -> tuple[dict, dict]:
    """(units, steps) of the current view: IRI -> {property: set of values}."""
    props: dict[str, dict[str, set]] = {}
    for t in current_triples(store):
        props.setdefault(t.subject.value, {}).setdefault(t.predicate.value, set()).add(t.object.value)
    of = lambda cls: {s: p for s, p in props.items() if sop(cls).value in p.get(RDF_TYPE.value, ())}
    steps = of("Step")
    for p in steps.values():
        p["columns"] = {c for t in p.get(sop("mentions").value, ())
                        for m in ("exactMatch", "closeMatch") for c in props.get(t, {}).get(SKOS + m, ())}
    return of("CodeUnit"), steps


def propose(store: Store, min_conf: float = 0.5) -> list[dict]:
    """Shared denial code 0.5, shared column 0.3, SOP named in a comment 0.2. A proposal is a hint, not proof."""
    units, steps = _view(store)
    rows = []
    for u, up in units.items():
        for s, sp in steps.items():
            code = up.get(sop("cites_code").value, set()) & sp.get(sop("cites_code").value, set())
            cols = up.get(sop("uses_column").value, set()) & sp["columns"]
            tags = {t for t in up.get(sop("mentions_sop").value, ()) if any(x.startswith(t + " ") for x in sp[sop("source_span").value])}
            conf = min(.95, round(.5 * bool(code) + .3 * bool(cols) + .2 * bool(tags), 2))
            if conf < min_conf:
                continue
            why = ([f"CARC {c}" for c in sorted(code)] + [c.rsplit("/", 1)[-1] for c in sorted(cols)]
                   + [f"comment names {t}" for t in sorted(tags)])
            rows.append({"subject_id": "sop:" + u.removeprefix(settings.sop), "predicate_id": "sop:implements",
                         "object_id": "sop:" + s.removeprefix(settings.sop),
                         "mapping_justification": "semapv:CompositeMatching", "confidence": conf, "reviewer_label": "",
                         "logic_hash": next(iter(up[sop("logic_hash").value])), "comment": "; ".join(why)})
    return sorted(rows, key=lambda r: (-r["confidence"], r["subject_id"]))


def write(rows: list[dict], path: str | Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        f.write("# Approved links: this code implements this SOP step. logic_hash = the code that was reviewed.\n")
        w = csv.DictWriter(f, fieldnames=COLUMNS, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def apply(store: Store, rows: list[dict]) -> list[dict]:
    """Load approved links into <graph/code-links>. Returns links that need review again.

    A link is stale when the step is gone (the SOP changed) or the code's logic hash differs.
    """
    g = NamedNode(settings.graph_base + "code-links")
    for q in list(store.quads_for_pattern(None, None, None, g)):
        store.remove(q)
    units, steps = _view(store)
    stale = []
    for r in rows:
        u, s = (settings.sop + r[k].removeprefix("sop:") for k in ("subject_id", "object_id"))
        if u in units and s in steps and Literal(r["logic_hash"]).value in units[u][sop("logic_hash").value]:
            store.add(Quad(NamedNode(u), sop("implements"), NamedNode(s), g))
        else:
            stale.append(r)
    _set_status(store, g, "current")
    return stale


def read(path: str | Path) -> list[dict]:
    return read_sssom(path) if Path(path).exists() else []
