"""The live rules as plain records, for the pages and for chat. Rebuilt only when a new release goes live."""
import re
from datetime import date
from functools import lru_cache

from pyoxigraph import NamedNode, RdfFormat, Store

from ngont import release
from ngont.config import settings
from ngont.graph import NGONT, RDF_TYPE
from ngont.store import shared

SPAN = re.compile(r"(\S+) v(\S+) §(.*) chars (\d+)-(\d+)$")


@lru_cache(maxsize=2)
def _view(rid: str | None) -> dict:
    store = Store()
    if rid:
        store.load(shared().get(f"release/{rid}/ontology.trig")[0], format=RdfFormat.TRIG)
    reg = NamedNode(settings.registry)
    meta: dict[str, dict] = {}
    for q in store.quads_for_pattern(None, None, None, reg):
        if q.predicate.value.startswith(NGONT) and q.subject.value.startswith(settings.graph_base):
            meta.setdefault(q.subject.value, {})[q.predicate.value.removeprefix(NGONT)] = q.object.value
    facts, history = {}, []
    for g, m in meta.items():
        if "docId" not in m:
            continue
        history.append({"doc": m["docId"], "version": m["version"], "status": m["status"], "approved_by": m.get("approvedBy", ""),
                        "approved_at": m.get("approvedAt", ""), "retired_by": m.get("retiredBy", "")})
        per: dict[str, dict] = {}
        for q in store.quads_for_pattern(None, None, None, NamedNode(g)):
            per.setdefault(q.subject.value, {}).setdefault(q.predicate.value.rsplit("/", 1)[-1].rsplit("#", 1)[-1], []).append(q.object.value)
        for iri, p in per.items():
            one = lambda k, p=p: p.get(k, [""])[0]
            facts[(g, iri)] = {
                "id": iri.removeprefix(settings.sop), "type": one("type").removeprefix(settings.sop), "text": one("text") or one("label"),
                "doc": m["docId"], "version": m["version"], "status": m["status"], "source": one("source_span"),
                "approved_by": m.get("approvedBy", ""), "approved_at": m.get("approvedAt", ""),
                "requires_auth": {"true": True, "false": False}.get(one("requires_auth")), "codes": sorted(p.get("cites_code", [])),
                "columns": sorted(c.split("/db/")[-1] for c in p.get("uses_column", [])), "language": one("language"),
                "mentions": sorted(x.removeprefix(settings.sop) for x in p.get("mentions", [])), "procedures": [],
                **{k: one(k) for k in ("lob", "max_days", "counted_from", "effective_from") if k in p}}
    live: dict[str, dict] = {}
    for f in sorted(facts.values(), key=lambda f: (f["doc"], f["version"])):       # several documents can name one term: show the first
        if f["status"] == "current":
            live.setdefault(f["id"], f)
    for t in release.current_triples(store):
        s, p, o = t.subject.value.removeprefix(settings.sop), t.predicate.value.rsplit("/", 1)[-1], t.object.value
        if s in live and p == "applies_to":
            live[s]["procedures"].append(o.split("/code/")[-1])
        elif s in live and p.endswith("Match"):
            live[s]["columns"].append(o.split("/db/")[-1])
        elif s in live and p == "implements":
            live[s].setdefault("implements", []).append(o.removeprefix(settings.sop))
    return {"release": rid or "", "live": live, "texts": {(m["docId"], m["version"]): m.get("textSha", "") for m in meta.values() if "docId" in m}, "all": list(facts.values()),
            "history": sorted(history, key=lambda h: (h["doc"], h["approved_at"]), reverse=True)}


def view() -> dict:
    return _view(release.current_id())


def search(text: str, types: tuple = ("Step", "FilingLimit", "Term", "Role"), limit: int = 12) -> list[dict]:
    from rapidfuzz import fuzz

    pool = [f for f in view()["live"].values() if f["type"] in types]
    if not text.strip():
        order = ("FilingLimit", "Step", "Term", "Role", "CodeUnit")
        return sorted(pool, key=lambda f: (order.index(f["type"]), f["doc"], f["source"]))[:limit]
    q = text.lower()
    hay = lambda f: " ".join([f["text"], f["doc"], *f["codes"], *f["procedures"], *f["columns"], f.get("lob", "")]).lower()
    scored = [(max(fuzz.token_set_ratio(q, hay(f)), fuzz.partial_token_sort_ratio(q, hay(f)) * .9), f) for f in pool]
    return [f for s, f in sorted(scored, key=lambda x: -x[0]) if s >= 45][:limit]


def for_code(code: str, system: str = "cpt") -> list[dict]:
    want = f"{system.lower()}/{code.strip().upper()}"
    return [f for f in view()["live"].values() if want in f["procedures"]]


def filing(lob: str, service: date, received: date) -> dict:
    """The limit in force on the date of service. Old approved versions count until a later one
    drops the limit. Limits of a retired document do not count."""
    from agents.timely_filing import check, in_force

    limits = in_force([f for f in view()["all"] if f["type"] == "FilingLimit"], view()["history"])
    rows = [{**f, "carc": (f["codes"] or [""])[0]} for f in limits]
    out = check(rows, lob, service, received)
    used = next((r for r in rows if r["source"] == out.get("source") and r["max_days"] == str(out.get("limit"))), None)
    return {**out, "rule": used}


def gaps() -> list[dict]:
    """Policy and code, side by side. 'linked' means a person approved the link, not that the code is correct."""
    live = view()["live"].values()
    steps, units, out = [f for f in live if f["type"] == "Step"], [f for f in live if f["type"] == "CodeUnit"], []
    if not units:
        return []
    by_id = {f["id"]: f for f in steps}
    for s in steps:
        for c in s["codes"]:
            us = [u for u in units if s["id"] in u.get("implements", []) and c in u["codes"]]
            out += [{"status": "linked", "code": c, "policy": s, "unit": u} for u in us] or [{"status": "policy without code", "code": c, "policy": s, "unit": None}]
    for u in units:
        covered = {c for i in u.get("implements", []) if i in by_id for c in by_id[i]["codes"]}
        out += [{"status": "code without policy", "code": c, "policy": None, "unit": u} for c in u["codes"] if c not in covered]
    return sorted(out, key=lambda r: ({"code without policy": 0, "policy without code": 1, "linked": 2}[r["status"]], r["code"]))


def text_key(doc: str, version: str, sha: str) -> str:
    """Named by its content, so a later upload can never replace the text an approved rule came from."""
    return f"texts/{doc}/v{version}/{sha}.json"


def evidence(source: str, draft: tuple[str, str, str] | None = None) -> dict | None:
    """The section a rule came from, with the exact words marked. draft: (doc, version, text hash) of a change under review."""
    import json

    m = SPAN.search(source)
    if not m:
        return None
    doc, ver, head, a, b = m[1], m[2], m[3], int(m[4]), int(m[5])
    sha = draft[2] if draft and draft[:2] == (doc, ver) else view()["texts"].get((doc, ver))
    hit = shared().get(text_key(doc, ver, sha)) if sha else None
    part = next((s for s in json.loads(hit[0]) if s["heading"] == head), None) if hit else None
    return {"heading": head, "before": part["text"][max(0, a - 600):a], "quote": part["text"][a:b], "after": part["text"][b:b + 600]} if part else None
