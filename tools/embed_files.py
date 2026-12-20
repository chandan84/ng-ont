"""Embed repo files into site/files.js so the explorer shows the real code (no server needed)."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = [
    "README.md", "docs/architecture.md", "pyproject.toml", "Makefile", ".env.example", "docker-compose.yml",
    "Dockerfile", ".github/workflows/ci.yml", ".github/workflows/pages.yml",
    "schema/sop.yaml", "prompts/extract.json",
    "ngont/config.py", "ngont/parse.py", "ngont/tables.py", "ngont/wiki.py", "ngont/cache.py",
    "ngont/extract.py", "ngont/llm.py", "ngont/graph.py", "ngont/align.py", "ngont/validate.py",
    "ngont/release.py", "ngont/drift.py", "ngont/evaluate.py", "ngont/optimize.py", "ngont/lineage.py",
    "ngont/unity_export.py", "ngont/api.py",
    "scripts/db_scan.sh", "n8n/dedupe.js", "n8n/README.md",
    "agents/mcp_server.py", "agents/export_rules.py",
    "queries/auth_steps.rq", "queries/lineage.rq", "queries/history.rq",
    "mappings/claims.sssom.tsv", "release/ontology.ttl", "release/ontology.trig",
    "tests/test_pipeline.py",
]
LANG = {".py": "python", ".sh": "bash", ".yml": "yaml", ".yaml": "yaml", ".json": "json", ".md": "markdown",
        ".toml": "toml", ".js": "javascript", ".rq": "sparql", ".ttl": "turtle", ".trig": "turtle",
        ".tsv": "none", ".example": "properties"}


def lang(p: str) -> str:
    if p.endswith("Makefile"):
        return "makefile"
    if p.endswith("Dockerfile"):
        return "docker"
    return LANG.get(Path(p).suffix, "none")


def main() -> None:
    out = {p: {"lang": lang(p), "code": (ROOT / p).read_text()} for p in FILES if (ROOT / p).exists()}
    (ROOT / "site" / "files.js").write_text("window.NGONT_FILES = " + json.dumps(out, ensure_ascii=False) + ";\n")
    print(f"embedded {len(out)} files")


if __name__ == "__main__":
    main()
