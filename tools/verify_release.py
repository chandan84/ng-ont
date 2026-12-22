"""Check a release without trusting the app: this file imports nothing from ngont.

gcloud storage cp -r gs://PROJECT-ngont-store/ng-ont ./store      # and download audit.csv from the Audit page
python tools/verify_release.py ./store audit.csv
Needs only: pip install pyoxigraph
"""
import csv
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from pyoxigraph import RdfFormat, parse

SPAN = re.compile(r"(\S+) v(\S+) §(.*) chars (\d+)-(\d+)$")
HIGH = {"requires_auth", "cites_code", "max_days", "effective_from", "counted_from", "lob"}


def check_audit(file: Path, store: Path, tenant: str) -> tuple[list[str], list[dict]]:
    bad, prev, rows, hashes = [], "", [], {}
    plain = lambda x: x[1:] if x[:1] == "'" and x[1:2] in ("=", "+", "-", "@") else x       # undo the spreadsheet guard
    for n, r in enumerate(csv.DictReader(file.open(newline="", encoding="utf-8")), 1):
        detail = json.loads(r["detail"])
        body = json.dumps([prev, tenant, n, r["at"], plain(r["actor"]), r["action"], plain(r["target"]), detail], sort_keys=True, ensure_ascii=False)
        if int(r["seq"]) != n or r["prev"] != prev or hashlib.sha256(body.encode()).hexdigest() != r["hash"]:
            return [f"audit: record {n} was altered, or one before it is missing"], rows
        prev = hashes[n] = r["hash"]
        rows.append({**r, "actor": plain(r["actor"]), "target": plain(r["target"]), "detail": detail})
    for p in sorted((store / "audit/heads").glob("*.json")):
        h = json.loads(p.read_text())
        if hashes.get(h["seq"]) != h["hash"]:
            bad.append(f"audit: record {h['seq']} does not match the copy in the bucket")
    return bad, rows


def check_approvals(rows: list[dict]) -> list[str]:
    bad, made, votes = [], {}, defaultdict(dict)
    unproven = ("token:", "widget:")                         # callers whose name does not prove that a second person was there
    for r in rows:
        t, d = r["target"], r["detail"]
        if r["action"] == "change.submitted":
            made[t] = ({r["actor"], d.get("owner"), r["actor"].split(":", 2)[-1]}, bool(d.get("via")) or r["actor"].startswith(unproven))
        elif r["action"] == "change.approved":
            votes[t, d["content"]][r["actor"]] = d
        elif r["action"] == "change.published":
            got = votes[t, d["content"]]
            single = any(v["mode"] == "single" for v in got.values())
            who, doubt = made.get(t, (set(), True))
            others = [a for a in got if a not in who]
            need = 2 if doubt or any(v["risk"] == "high" for v in got.values()) else 1
            if single:
                print(f"note: {t} went live in single-person mode ({', '.join(got)})")
            elif len(others) < need:
                bad.append(f"approval: {t} went live with {len(others)} of {need} approvals")
    return bad


def check_facts(store: Path) -> tuple[list[str], int, int]:
    rid = json.loads((store / "release/current.json").read_text())["id"]
    graphs, meta = defaultdict(lambda: defaultdict(lambda: defaultdict(list))), defaultdict(dict)
    for q in parse((store / f"release/{rid}/ontology.trig").read_bytes(), format=RdfFormat.TRIG):
        key, val = re.split(r"[/#]", q.predicate.value)[-1], getattr(q.object, "value", "")
        if q.graph_name.value.endswith("/graph/registry"):
            meta[q.subject.value][key] = val
        else:
            graphs[q.graph_name.value][q.subject.value][key].append(val)
    bad, found, amended = [], 0, 0
    texts = {(m["docId"], m["version"]): m.get("textSha") for m in meta.values() if "docId" in m}
    for g, m in meta.items():
        if m.get("status") != "current" or "docId" not in m:
            continue
        if not m.get("approvedBy"):
            bad.append(f"rule: {m['docId']} v{m['version']} is live without an approver")
        for iri, p in graphs[g].items():
            span = (p.get("source_span") or [""])[0]
            hit = SPAN.fullmatch(span)
            if " amendment, was: " in span:
                amended += 1
            elif "CodeUnit" in "".join(p["type"]):
                continue                                    # code is checked against Git: the version is the commit
            elif not hit:
                bad.append(f"rule: {iri} names no source")
            else:
                doc, ver, head, a, b = hit[1], hit[2], hit[3], int(hit[4]), int(hit[5])
                f = store / f"texts/{doc}/v{ver}/{texts.get((doc, ver))}.json"
                if f.exists() and hashlib.sha256(f.read_bytes()).hexdigest() != f.stem:
                    bad.append(f"text: {f.name} of {doc} v{ver} was altered")
                parts = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
                quotes = {s["text"][a:b] for s in parts if s["heading"] == head}
                want = (p.get("text") or p.get("label") or [""])[0]
                if want in quotes:
                    found += 1
                else:
                    bad.append(f"rule: '{want[:80]}' is not in {span}")
    return bad, found, amended


def main(store: str, audit: str, tenant: str = "default") -> int:
    root = Path(store)
    bad, rows = check_audit(Path(audit), root, tenant)
    bad += check_approvals(rows)
    more, found, amended = check_facts(root)
    bad += more
    print(f"{len(rows)} audit records, {found} live rules found word for word in their source, {amended} changed by an amendment")
    print("\n".join(bad) or "ok")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
