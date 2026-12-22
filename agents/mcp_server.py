"""MCP server: claims agents query the ontology through fixed, safe tools.

Each server keeps the live release in memory and checks before every question whether a newer one was
published, so all servers give the same answer. Set FUSEKI_URL to query a Fuseki endpoint instead.
"""
import os
from functools import lru_cache
from pathlib import Path

from mcp.server.mcpserver import MCPServer      # MCP Python SDK 2.x (FastMCP was renamed)

ROOT = Path(__file__).resolve().parent.parent
QUERIES = ROOT / "queries"
mcp = MCPServer("ng-ont", instructions="Approved, versioned SOP and code facts with source citations.")


@lru_cache(maxsize=1)
def _live(release_id: str | None):
    from pyoxigraph import RdfFormat, Store

    from ngont.release import file_or_sample
    from ngont.store import shared

    store = Store()
    data = shared().get(f"release/{release_id}/ontology.ttl")[0] if release_id else file_or_sample("ontology.ttl")
    store.load(data, format=RdfFormat.TURTLE)
    return store


def sparql(query: str) -> list[dict]:
    from ngont.config import settings

    query = query.replace("https://payer.example/", settings.base)
    if os.environ.get("FUSEKI_URL"):
        import requests

        r = requests.post(os.environ["FUSEKI_URL"].rstrip("/") + "/sparql", data={"query": query},
                          headers={"Accept": "application/sparql-results+json"}, timeout=20)
        r.raise_for_status()
        return [{k: v["value"] for k, v in row.items()} for row in r.json()["results"]["bindings"]]

    from ngont.release import current_id

    res = _live(current_id()).query(query)
    return [{v.value: s[v].value for v in res.variables if s[v] is not None} for s in res]


NOT_FOUND = "No approved rule is linked to this. That does not mean no rule exists. Send it to a person."


@mcp.tool()
def rules_for_code(code: str, system: str = "cpt") -> dict:
    """Approved SOP rules for a procedure code on a claim (e.g. 72148). Start here, not with a word search."""
    end = f"/code/{system.lower()}/{code.strip().upper()}"
    rows = [r for r in sparql((QUERIES / "rules_for_code.rq").read_text()) if r["procedure"].endswith(end)]
    return {"found": True, "rules": rows} if rows else {"found": False, "rules": [], "next": NOT_FOUND}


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


@mcp.tool()
def policy_code_gaps(status: str = "") -> list[dict]:
    """Compare policy with code: implemented, policy without code, or code without policy. Optional status filter."""
    rows = sparql((QUERIES / "policy_code_gaps.rq").read_text())
    return [r for r in rows if status.lower() in r["status"]]


@mcp.tool()
def code_using_column(column: str) -> list[dict]:
    """Methods and functions that use a database column (e.g. UM_AUTH.AUTH_ID), directly or through a call."""
    rows = sparql((QUERIES / "code_impact.rq").read_text())
    return [r for r in rows if r["column"].lower().endswith("/" + column.lower())]


@mcp.tool()
def find_code(text: str) -> list[dict]:
    """Find code by name, denial code or column. Each hit has the file, commit and lines to cite."""
    rows = sparql((QUERIES / "code_units.rq").read_text())
    return [r for r in rows if text.lower() in " ".join(r.values()).lower()]


if __name__ == "__main__":
    mcp.run()
