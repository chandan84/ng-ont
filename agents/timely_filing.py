"""Reference check for the exported filing limits. Your rules engine does the same with its own table.

python -m agents.export_rules filing > filing_limits.csv
python -m agents.timely_filing filing_limits.csv commercial 2026-03-02 2026-11-30
"""
import csv
import json
import sys
from datetime import date


def check(rows: list[dict], lob: str, service: date, received: date) -> dict:
    """Uses the limit in force on the date of service. No limit, or a bad date, goes to a person."""
    if received < service:
        return {"decision": "review", "reason": "Received before the date of service."}
    fits = [r for r in rows if r["lob"] == lob.lower() and r["counted_from"] == "date_of_service"
            and date.fromisoformat(r["effective_from"]) <= service]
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
