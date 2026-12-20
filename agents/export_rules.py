"""Export approved auth rules + mapped columns as CSV for configuration change control."""
import csv
import sys

from agents.mcp_server import sparql

QUERY = """
PREFIX sop:  <https://payer.example/sop/>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
SELECT ?step ?text ?code ?column WHERE {
  ?step a sop:Step ; sop:requires_auth true ; sop:text ?text .
  OPTIONAL { ?step sop:cites_code ?code }
  OPTIONAL { ?step sop:mentions ?term . ?term skos:exactMatch ?column }
}"""

if __name__ == "__main__":
    writer = csv.DictWriter(sys.stdout, fieldnames=["step", "text", "code", "column"])
    writer.writeheader()
    for row in sparql(QUERY):
        writer.writerow({k: row.get(k, "") for k in writer.fieldnames})
