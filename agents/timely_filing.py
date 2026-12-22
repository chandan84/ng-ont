"""Reference check for the exported filing limits. Your rules engine does the same with its own table.

python -m agents.export_rules filing > filing_limits.csv
python -m agents.timely_filing filing_limits.csv commercial 2026-03-02 2026-11-30
"""
import csv
import json
import sys
from datetime import date


def in_force(limits: list[dict], versions: list[dict]) -> list[dict]:
    """Drop limits that no longer count, and give the others an end date.

    limits: doc, version, lob, status, ... versions: doc, version, status, approved_at of every version, with or without limits.
    A limit ends on the day a later version left it out. Once a document is retired, none of its limits up to then count:
    a person must look, because the newest one was withdrawn from use and an older one would be wrong.
    """
    has = {(r["doc"], r["version"], r["lob"].lower()) for r in limits}
    out = []
    for r in limits:
        if r["status"] == "current":
            out.append({**r, "ends": ""})
        elif r["status"] == "superseded":
            later = sorted((v for v in versions if v["doc"] == r["doc"] and v["approved_at"] > r["approved_at"]
                            and v["status"] in ("superseded", "current", "retired")), key=lambda v: v["approved_at"])
            if not any(v["status"] == "retired" for v in later):
                gone = next((v for v in later if (v["doc"], v["version"], r["lob"].lower()) not in has), None)
                out.append({**r, "ends": gone["approved_at"][:10] if gone else ""})
    return out


def check(rows: list[dict], lob: str, service: date, received: date) -> dict:
    """Uses the limit in force on the date of service. No limit, or a bad date, goes to a person."""
    if received < service:
        return {"decision": "review", "reason": "Received before the date of service."}
    fits = [r for r in rows if r["lob"] == lob.lower() and r["counted_from"] == "date_of_service"
            and date.fromisoformat(r["effective_from"]) <= service
            and not (r.get("ends") and date.fromisoformat(r["ends"]) <= service)]
    if not fits:
        return {"decision": "review", "reason": f"No approved filing limit for '{lob}' on {service}."}
    r = max(fits, key=lambda r: (r["effective_from"], r["approved_at"]))       # same start date: the latest approval wins
    days, limit = (received - service).days, int(r["max_days"])
    out = {"decision": "deny" if days > limit else "on time", "days": days, "limit": limit,
           "source": r["source"], "approved_by": r["approved_by"]}
    return {**out, "carc": r["carc"]} if days > limit else out


if __name__ == "__main__":
    path, lob, service, received = sys.argv[1:5]
    with open(path, newline="") as f:
        print(json.dumps(check(list(csv.DictReader(f)), lob, date.fromisoformat(service), date.fromisoformat(received)), indent=1))
