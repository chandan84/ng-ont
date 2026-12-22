"""Export approved rules as CSV for your rules engine's change control.

python -m agents.export_rules auth   > auth_rules.csv
python -m agents.export_rules filing > filing_limits.csv
"""
import csv
import sys

from agents.mcp_server import QUERIES, sparql
from agents.timely_filing import in_force

AUTH = """
PREFIX sop:  <https://payer.example/sop/>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
SELECT ?step ?text ?code ?procedure ?column ?source WHERE {
  ?step a sop:Step ; sop:requires_auth true ; sop:text ?text ; sop:source_span ?source .
  OPTIONAL { ?step sop:cites_code ?code }
  OPTIONAL { ?step sop:applies_to ?p . BIND(REPLACE(STR(?p), "^.*/code/", "") AS ?procedure) }
  OPTIONAL { ?step sop:mentions ?term . ?term skos:exactMatch ?column }
} ORDER BY ?step ?procedure"""
FIELDS = {"auth": ["step", "text", "code", "procedure", "column", "source"],
          "filing": ["lob", "max_days", "counted_from", "carc", "effective_from", "source", "approved_by", "approved_at", "ends"]}


def filing_rows() -> list[dict]:
    """Past versions too, because an old claim is judged by the limit in force on its date of service. `ends` is the first day it no longer counts."""
    from pyoxigraph import RdfFormat, Store

    from ngont.release import file_or_sample

    store = Store()
    store.load(file_or_sample("ontology.trig"), format=RdfFormat.TRIG)
    res = store.query((QUERIES / "filing_limits.rq").read_text())
    limits = [{v.value: s[v].value for v in res.variables} for s in res]
    seen = store.query((QUERIES / "history.rq").read_text())
    return in_force(limits, [{v.value: s[v].value if s[v] else "" for v in seen.variables} for s in seen])


def main(kind: str = "auth") -> None:
    writer = csv.DictWriter(sys.stdout, fieldnames=FIELDS[kind])
    writer.writeheader()
    for row in filing_rows() if kind == "filing" else sparql(AUTH):
        writer.writerow({k: row.get(k, "") for k in FIELDS[kind]})


if __name__ == "__main__":
    main(*sys.argv[1:2])
