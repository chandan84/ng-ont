"""Write concrete syntax trees as JSON with tree-sitter. Any parser that emits the same JSON works too.

python scripts/dump_cst.py --repo um-edits --commit "$(git rev-parse --short HEAD)" --out out/trees src/**/*.java
"""
import argparse
import json
from pathlib import Path

from ngont.cst import tree

def main() -> None:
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
        t = tree(f, Path(a.root), repo=a.repo, commit=a.commit, sql_dialect=a.sql_dialect, database=a.database)
        out = Path(a.out) / (t["path"].replace("/", "__") + ".cst.json")
        out.write_text(json.dumps(t, separators=(",", ":")) + "\n")
        print(out)


if __name__ == "__main__":
    main()
