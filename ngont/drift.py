"""What changed in a database since the last nightly scan, and what does that touch?

Reads SchemaCrawler text output, one file per engine and day: snapshots/<engine>/<date>.txt in the shared store.
Column comments are kept, because they are the best hint for matching SOP terms.
"""
import csv
import io
import re

from pyoxigraph import Store

from ngont.config import settings
from ngont.graph import sop
from ngont.release import current_triples

TABLE = re.compile(r"^(\S+)\s+\[.*\b(?:table|view)\b.*\]\s*$", re.I)
COLUMN = re.compile(r"^  (\S+)\s{2,}(\S.*?)\s*$")
REMARK = re.compile(r"^\s{10,}(\S.*?)\s*$")


def columns(snapshot: str) -> dict[str, dict]:
    """TABLE.COLUMN -> {type, remark}. Keys and indexes sit below a blank line and are ignored."""
    out, table, last = {}, None, None
    for line in snapshot.splitlines():
        if m := TABLE.match(line):
            table, last = m[1].split(".")[-1].strip('"').upper(), None
        elif not line.strip():
            table = None
        elif table and (m := COLUMN.match(line)):
            last = f"{table}.{m[1].strip(chr(34)).upper()}"
            out[last] = {"type": m[2], "remark": ""}
        elif table and last and (m := REMARK.match(line)):
            out[last]["remark"] = f"{out[last]['remark']} {m[1]}".strip()
    return out


def changes(prev: str | None, now: str) -> list[dict]:
    b = columns(now)
    if not b:
        raise ValueError("no columns found: the scan failed or its format changed")
    if prev is None:
        return []                                                # first scan: nothing to compare with
    a = columns(prev)
    return ([{"column": c, "change": "added", "now": b[c]["type"]} for c in sorted(b.keys() - a.keys())]
            + [{"column": c, "change": "removed", "was": a[c]["type"]} for c in sorted(a.keys() - b.keys())]
            + [{"column": c, "change": "type", "was": a[c]["type"], "now": b[c]["type"]}
               for c in sorted(a.keys() & b.keys()) if a[c]["type"] != b[c]["type"]])


def impact(store: Store, database: str, found: list[dict]) -> list[dict]:
    """Add the SOP terms, SOP steps and code that use each changed column."""
    triples = [(t.subject.value, t.predicate.value, t.object.value) for t in current_triples(store)]
    label = {s: o for s, p, o in triples if p == sop("label").value}
    span = {s: o for s, p, o in triples if p == sop("source_span").value}
    match = ("http://www.w3.org/2004/02/skos/core#exactMatch", "http://www.w3.org/2004/02/skos/core#closeMatch")
    out = []
    for c in found:
        iri = f"{settings.base}db/{database}/{c['column']}"
        terms = {s for s, p, o in triples if p in match and o == iri}
        users = {s for s, p, o in triples if p == sop("uses_column").value and o == iri}
        while more := {s for s, p, o in triples if p == sop("calls").value and o in users} - users:
            users |= more
        out.append({**c, "terms": sorted(label.get(t, t.rsplit("/", 1)[-1]) for t in terms),
                    "steps": sorted(span.get(s, s) for s, p, o in triples if p == sop("mentions").value and o in terms),
                    "code": sorted(span[u] for u in users)})
    return out


def column_list(database: str, snapshot: str) -> str:
    """iri<TAB>label, for /align. The label uses the column comment when there is one."""
    f = io.StringIO()
    w = csv.writer(f, delimiter="\t", lineterminator="\n")
    w.writerow(["iri", "label"])
    for c, d in columns(snapshot).items():
        w.writerow([f"{settings.base}db/{database}/{c}", f"{c}: {d['remark'] or c.split('.')[1].replace('_', ' ').lower()}"])
    return f.getvalue()
