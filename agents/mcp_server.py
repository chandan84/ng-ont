"""MCP server: claims agents query the ontology through fixed, safe tools.

Reads the release in-process with pyoxigraph (no server needed); set FUSEKI_URL to query
a shared Fuseki endpoint instead.
"""
import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer      # MCP Python SDK 2.x (FastMCP was renamed)

ROOT = Path(__file__).resolve().parent.parent
QUERIES = ROOT / "queries"
mcp = MCPServer("ng-ont", instructions="Approved, versioned SOP facts with source citations.")


def sparql(query: str) -> list[dict]:
    if os.environ.get("FUSEKI_URL"):
        import requests

        r = requests.post(os.environ["FUSEKI_URL"].rstrip("/") + "/sparql", data={"query": query},
                          headers={"Accept": "application/sparql-results+json"}, timeout=20)
        r.raise_for_status()
        return [{k: v["value"] for k, v in row.items()} for row in r.json()["results"]["bindings"]]

    from pyoxigraph import RdfFormat, Store

    store = Store()
    store.load(path=str(ROOT / "release" / "ontology.ttl"), format=RdfFormat.TURTLE)
    res = store.query(query)
    return [{v.value: s[v].value for v in res.variables if s[v] is not None} for s in res]


@mcp.tool()
def steps_requiring_auth(keyword: str = "") -> list[dict]:
    """SOP steps that require prior auth, each with its SOP citation. Optional keyword filter."""
    rows = sparql((QUERIES / "auth_steps.rq").read_text())
    return [r for r in rows if keyword.lower() in r["text"].lower()]


@mcp.tool()
def columns_for_term(term: str) -> list[dict]:
    """Database columns an SOP term maps to (approved SSSOM mappings)."""
    rows = sparql((QUERIES / "lineage.rq").read_text())
    return [r for r in rows if term.lower().replace(" ", "") in r["term"].lower()]


if __name__ == "__main__":
    mcp.run()
