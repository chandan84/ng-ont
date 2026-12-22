"""Write concrete syntax trees as JSON with tree-sitter. Any parser that emits the same JSON works too.

python scripts/dump_cst.py --repo um-edits --commit "$(git rev-parse --short HEAD)" --out out/trees src/**/*.java
"""
import argparse
import importlib
import json
from pathlib import Path

LANGS = {".java": "java", ".py": "python"}      # add a suffix here and a profile in mappings/code_profiles.json


def node(n, src: bytes, field: str | None = None) -> dict:
    d = {"type": "MISSING" if n.is_missing else n.type, "span": [n.start_byte, n.end_byte],
         "lines": [n.start_point[0] + 1, n.end_point[0] + 1]}
    if field:
        d["field"] = field
    if n.child_count:
        d["children"] = [node(c, src, n.field_name_for_child(i)) for i, c in enumerate(n.children)]
    else:
        d["text"] = src[n.start_byte:n.end_byte].decode("utf-8", "replace")
    return d


def main() -> None:
    from tree_sitter import Language, Parser

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--repo", required=True)
    ap.add_argument("--commit", required=True)
    ap.add_argument("--root", default=".", help="paths in the output are relative to this folder")
    ap.add_argument("--out", default="out/trees")
    ap.add_argument("--sql-dialect", default="oracle")
    ap.add_argument("--database", default="oracle", help="database name used in column IRIs")
    a = ap.parse_args()
    Path(a.out).mkdir(parents=True, exist_ok=True)
    for f in map(Path, a.files):
        lang = LANGS[f.suffix]
        src = f.read_bytes()
        tree = Parser(Language(importlib.import_module(f"tree_sitter_{lang}").language())).parse(src)
        rel = f.resolve().relative_to(Path(a.root).resolve()).as_posix()
        out = Path(a.out) / (rel.replace("/", "__") + ".cst.json")
        out.write_text(json.dumps({"repo": a.repo, "commit": a.commit, "path": rel, "language": lang,
                                   "sql_dialect": a.sql_dialect, "database": a.database,
                                   "root": node(tree.root_node, src)}, separators=(",", ":")) + "\n")
        print(out)


if __name__ == "__main__":
    main()
