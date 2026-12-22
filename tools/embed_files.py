"""Embed repo files into site/files.js so the explorer shows the real code (no server needed)."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = [
    "README.md", "docs/architecture.md", "pyproject.toml", "Makefile", ".env.example", "docker-compose.yml",
    "Dockerfile", ".github/workflows/ci.yml",
    "schema/sop.yaml", "prompts/extract.json",
    "ngont/config.py", "ngont/store.py", "ngont/sync_fuseki.py", "ngont/parse.py", "ngont/tables.py", "ngont/wiki.py", "ngont/cache.py",
    "ngont/extract.py", "ngont/llm.py", "ngont/graph.py", "ngont/align.py", "ngont/validate.py",
    "ngont/release.py", "ngont/drift.py", "ngont/evaluate.py", "ngont/optimize.py", "ngont/lineage.py",
    "ngont/unity_export.py", "ngont/api.py",
    "ngont/code_tree.py", "ngont/code_links.py", "mappings/code_profiles.json", "mappings/code_links.sssom.tsv",
    "samples/code/src/PriorAuthEdit.java", "samples/code/src/auth_expiry.py", "scripts/dump_cst.py",
    "scripts/db_scan.sh", "scripts/save_release.sh", "scripts/backup.sh", "ngont/service_codes.py", "mappings/service_codes.tsv",
    "agents/timely_filing.py", "queries/rules_for_code.rq", "queries/filing_limits.rq", "n8n/dedupe.js", "n8n/README.md",
    "agents/mcp_server.py", "agents/export_rules.py",
    "queries/auth_steps.rq", "queries/lineage.rq", "queries/history.rq",
    "queries/policy_code_gaps.rq", "queries/code_impact.rq", "queries/code_units.rq",
    "mappings/claims.sssom.tsv", "release/ontology.ttl", "release/ontology.trig",
    "tests/test_pipeline.py", "tests/test_code.py", "tests/test_gaps.py", "tests/test_store.py",
]
LANG = {".py": "python", ".java": "clike", ".sh": "bash", ".yml": "yaml", ".yaml": "yaml", ".json": "json", ".md": "markdown",
        ".toml": "toml", ".js": "javascript", ".rq": "sparql", ".ttl": "turtle", ".trig": "turtle",
        ".tsv": "none", ".example": "properties"}


def lang(p: str) -> str:
    if p.endswith("Makefile"):
        return "makefile"
    if p.endswith("Dockerfile"):
        return "docker"
    return LANG.get(Path(p).suffix, "none")


def sample_tree() -> dict:
    """The sample Java tree plus its lifted facts, each with the source position that supports it."""
    from ngont import code_tree as ct

    tree = json.loads(next((ROOT / "samples/code/trees").glob("*.java.cst.json")).read_text())
    src = (ROOT / "samples/code" / tree["path"]).read_text()
    p = {**ct.load_profiles()["defaults"], **ct.load_profiles()["java"]}
    nodes = list(ct.walk(tree["root"]))
    methods = {tuple(n["lines"]): n for n in nodes if n["type"] in p["units"]}
    units = []
    for u in ct.lift(tree)["units"]:
        m = methods[tuple(u["lines"])]
        inner = list(ct.walk(m))
        tags = [n for n in nodes if n["type"] in p["comments"] and 0 < m["span"][0] - n["span"][1] < 10]
        name = ct.by_field(m, p["name_field"])
        sql = [n for n in inner if n["type"] in p["concat"] + p["strings"] and ct.SQL_START.match(next(ct.strings(n, p, {}), ("",))[0])]
        facts = [("Name", u["name"], name)]
        facts += [("Denial code", f"CARC {c}", n) for c in u["codes"] for n in inner
                  if n["type"] in p["strings"] and ct.string_value(n, p) == c]
        facts += [("SOP named in a comment", t, tags[0]) for t in u["sops"] if tags]
        facts += [("Columns in SQL", ", ".join(u["columns"]), sql[0])] if u["columns"] else []
        facts += [("Calls in this file", c, n) for c in u["calls"] for n in inner if n["type"] in p["calls"]
                  and ct.leaf_text(ct.by_field(n, "name")) == c and any(x["name"].endswith("." + c) for x in ct.lift(tree)["units"])]
        facts += [("Lines to cite", f"{u['path']} lines {u['lines'][0]}-{u['lines'][1]}", m), ("Logic hash", u["logic_hash"], m)]
        start = tags[0] if u["sops"] and tags else m
        units.append({"name": u["name"], "span": [src.rfind("\n", 0, start["span"][0]) + 1, m["span"][1]], "lines": [start["lines"][0], m["lines"][1]],
                      "facts": [{"k": k, "v": v, "span": n["span"]} for k, v, n in facts]})
    return {"path": tree["path"], "source": src, "root": tree["root"], "units": units}


def main() -> None:
    out = {p: {"lang": lang(p), "code": (ROOT / p).read_text()} for p in FILES if (ROOT / p).exists()}
    (ROOT / "site" / "files.js").write_text("window.NGONT_FILES = " + json.dumps(out, ensure_ascii=False) + ";\n"
        "window.NGONT_TREE = " + json.dumps(sample_tree(), ensure_ascii=False, separators=(",", ":")) + ";\n")
    print(f"embedded {len(out)} files")


if __name__ == "__main__":
    main()
