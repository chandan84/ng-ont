"""Source file -> concrete syntax tree as JSON, with tree-sitter."""
import importlib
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


def tree(f: Path, root: Path, *, repo: str, commit: str, sql_dialect: str = "oracle", database: str = "oracle") -> dict:
    src = f.read_bytes()
    if f.suffix == ".sql":                       # SQLGlot parses these later, so the text is passed on whole
        lang, text = "sql", src.decode("utf-8", "replace")
        top = {"type": "source_file", "span": [0, len(src)], "lines": [1, text.count("\n") + 1], "text": text}
    else:
        from tree_sitter import Language, Parser

        lang = LANGS[f.suffix]
        top = node(Parser(Language(importlib.import_module(f"tree_sitter_{lang}").language())).parse(src).root_node, src)
    return {"repo": repo, "commit": commit, "path": f.resolve().relative_to(root.resolve()).as_posix(), "language": lang,
            "sql_dialect": sql_dialect, "database": database, "root": top}
