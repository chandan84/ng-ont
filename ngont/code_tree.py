"""Source code as a source: syntax tree (CST) -> CodeUnit facts. Deterministic, no LLM.

Input is a concrete syntax tree as JSON, from any parser:

    {"repo", "commit", "path", "language", "sql_dialect", "database", "root": node}
    node = {"type", "span": [byte, byte], "lines": [first, last], "field"?, "text"? (leaf), "children"?}

Why a CST: it keeps comments and exact positions, so a fact can cite its lines and an SOP tag
in a comment is visible. The tree itself never enters the ontology. It is lifted to one small,
AST-style fact per method or function; SQL inside string literals is parsed to an AST by SQLGlot.
A language is a profile in mappings/code_profiles.json, not new code.
"""
import hashlib
import json
import re
from pathlib import Path

from pyoxigraph import Literal, NamedNode, Quad

from ngont.config import ROOT, settings
from ngont.graph import RDF_TYPE, graph_iri, sop
from ngont.store import read_source

PROFILES = ROOT / "mappings" / "code_profiles.json"
SQL_START = re.compile(r"^\s*(select|insert|update|delete|merge|with)\b", re.I)


def load_profiles() -> dict:
    raw = PROFILES.read_bytes()
    return {"version": hashlib.sha256(raw).hexdigest()[:10], **json.loads(raw)}


def walk(node: dict):
    yield node
    for c in node.get("children", []):
        yield from walk(c)


def leaf_text(node: dict) -> str:
    return "".join(n.get("text", "") for n in walk(node))


def by_field(node: dict, field: str) -> dict | None:
    return next((c for c in node.get("children", []) if c.get("field") == field), None)


def string_value(node: dict, p: dict) -> str:
    return "".join(leaf_text(n) for n in walk(node) if n["type"] in p["string_text"])


def constants(tree: dict, p: dict) -> dict[str, str]:
    """Names given a string value exactly once, e.g. AUTH_MISSING = "197"."""
    found: dict[str, set] = {}
    for n in walk(tree["root"]):
        if n["type"] in p.get("constants", {}):
            name, value = (by_field(n, f) for f in p["constants"][n["type"]])
            if name and value:
                found.setdefault(leaf_text(name), set()).add(string_value(value, p) if value["type"] in p["strings"] else None)
    return {k: v.pop() for k, v in found.items() if len(v) == 1 and None not in v}


def strings(node: dict, p: dict, env: dict[str, str], names: bool = False):
    """Yield (text, complete, used_constants). "a" + "b" and constants are joined, so split SQL is read whole.

    complete is False when part of the text is only known at run time. names=True also resolves a bare constant.
    """
    if node["type"] in p["concat"]:
        text, complete, used = "", True, set()
        for c in node.get("children", []):
            if c.get("text") == c["type"]:                      # the + sign
                continue
            got = next(strings(c, p, env, True), None) if c["type"] in p["concat"] + p["strings"] + p["names"] else None
            if got:
                text, complete, used = text + got[0], complete and got[1], used | got[2]
            else:
                complete = False
        if text:
            yield text, complete, used
        return
    if node["type"] in p["strings"]:
        yield string_value(node, p), True, set()
        return
    if node["type"] in p["names"]:
        key = re.split(r"[.\s]", leaf_text(node))[-1]
        if names and key in env:
            yield env[key], True, {key}
        return
    for c in node.get("children", []):
        yield from strings(c, p, env, names)


def sql_columns(sql: str, dialect: str | None) -> set[str]:
    """TABLE.COLUMN names used by one statement. A column whose table is ambiguous is left out, not guessed."""
    import sqlglot
    from sqlglot import exp

    found: set[str] = set()
    for stmt in filter(None, sqlglot.parse(sql, dialect=dialect)):
        if isinstance(stmt, exp.Create):                     # read the query, not the name being created
            stmt = stmt.expression
            if not isinstance(stmt, exp.Expression):
                continue
        ctes = {c.alias.upper() for c in stmt.find_all(exp.CTE)}
        tables = {t.alias_or_name.upper(): t.name.upper() for t in stmt.find_all(exp.Table) if t.name.upper() not in ctes}
        for col in stmt.find_all(exp.Column):
            q = col.table.upper()
            table = tables.get(q) if q else (next(iter(tables.values())) if len(tables) == 1 and not ctes else None)
            if table:
                found.add(f"{table}.{col.name.upper()}")
    return found


def logic_hash(node: dict, p: dict, used: dict[str, str] | None = None) -> str:
    """Hash of the code without comments or layout, plus the constants it relies on: same logic, same hash."""
    h = hashlib.sha256()

    def visit(n):
        if n["type"] in p["comments"]:
            return
        h.update(f"{n['type']}|{n.get('text', '')};".encode())
        for c in n.get("children", []):
            visit(c)

    visit(node)
    for k in sorted(used or {}):
        h.update(f"{k}={used[k]};".encode())
    return h.hexdigest()[:16]


def lift_sql(tree: dict) -> dict:
    """A stand-alone .sql file: one unit per statement, named after the view or table it makes."""
    import sqlglot
    from sqlglot import exp
    from sqlglot.errors import SqlglotError

    text, units, skipped, line = tree["root"]["text"], [], [], 1
    for n, part in enumerate(re.split(r"(?<=;)", text), 1):
        first = line + part[: len(part) - len(part.lstrip())].count("\n")
        line += part.count("\n")
        if not part.strip(" ;\n\t\r"):
            continue
        where = [first, line]
        try:
            stmt = sqlglot.parse_one(part.strip().rstrip(";"), dialect=tree.get("sql_dialect"))
            if isinstance(stmt, exp.Command):                    # procedures and vendor commands: not understood
                raise SqlglotError("unsupported statement")
            columns = sql_columns(part, tree.get("sql_dialect"))
        except SqlglotError:
            skipped.append(f"{tree['path']} lines {where[0]}-{where[1]}")
            continue
        made = stmt.find(exp.Table) if isinstance(stmt, exp.Create) else None
        units.append({"name": made.name if made else f"statement {n}", "path": tree["path"], "language": "sql", "lines": where,
                      "codes": [], "columns": sorted(columns), "calls": [], "sops": [], "database": tree.get("database", ""),
                      "logic_hash": hashlib.sha256(stmt.sql(comments=False).encode()).hexdigest()[:16]})
    return {"units": units, "skipped_sql": skipped, "parse_errors": 0}


def lift(tree: dict, profiles: dict | None = None, shared: dict[str, str] | None = None) -> dict:
    """One tree -> {"units": [...], "skipped_sql": [places], "parse_errors": n}. Skips are listed, never hidden.

    shared: constants from the repo's other files.
    """
    from sqlglot.errors import SqlglotError

    profiles = profiles or load_profiles()
    lang = tree["language"]
    if lang == "sql":
        return lift_sql(tree)
    if lang not in profiles:
        raise ValueError(f"no profile for language '{lang}' in {PROFILES.name}")
    p = {**profiles["defaults"], **profiles[lang]}
    denial, literal, tag = (re.compile(p[k]) for k in ("denial_calls", "code_literal", "sop_tag"))
    env = {**(shared or {}), **constants(tree, p)}
    units: list[dict] = []
    skipped: list[str] = []

    def facts(node: dict, name: str, comments: list[dict]) -> dict:
        codes, calls, columns, used = set(), set(), set(), set()
        for n in walk(node):
            if n["type"] in p["calls"]:
                target = by_field(n, p["calls"][n["type"]])
                callee = re.split(r"[.\s]", leaf_text(target))[-1] if target else ""
                calls.add(callee)
                args = by_field(n, p["arguments"])
                if args and denial.match(callee):
                    hit = next((x for x in strings(args, p, env, True) if x[1] and literal.match(x[0])), None)
                    if hit:
                        codes.add(hit[0])
                        used |= hit[2]
        for s, complete, names in strings(node, p, env, True):
            if SQL_START.match(s):
                try:
                    if not complete:
                        raise SqlglotError("built at run time")
                    columns |= sql_columns(s, tree.get("sql_dialect"))
                    used |= names
                except SqlglotError:
                    skipped.append(f"{tree['path']} lines {node['lines'][0]}-{node['lines'][1]}")
        notes = " ".join(leaf_text(c) for c in comments + [n for n in walk(node) if n["type"] in p["comments"]])
        return {"name": name, "path": tree["path"], "language": lang, "lines": node["lines"],
                "codes": sorted(codes), "columns": sorted(columns), "calls": sorted(calls - {""}),
                "sops": sorted(set(tag.findall(notes))), "logic_hash": logic_hash(node, p, {k: env[k] for k in used}),
                "database": tree.get("database", "")}

    def visit(node: dict, scope: list[str]):
        pending: list[dict] = []                       # comments sitting directly above the next item
        for c in node.get("children", []):
            if c["type"] in p["comments"]:
                pending.append(c)
                continue
            named = by_field(c, p["name_field"]) if c["type"] in p["containers"] + p["units"] else None
            if named and c["type"] in p["units"]:
                units.append(facts(c, ".".join(scope + [leaf_text(named)]), pending))
            else:
                visit(c, scope + [leaf_text(named)] if named else scope)
            pending = []

    visit(tree["root"], [])
    seen: dict[str, int] = {}
    for u in units:                                     # overloads: name, name#2, ...
        seen[u["name"]] = seen.get(u["name"], 0) + 1
        if seen[u["name"]] > 1:
            u["name"] += f"#{seen[u['name']]}"
    errors = sum(n["type"] in ("ERROR", "MISSING") for n in walk(tree["root"]))
    return {"units": units, "skipped_sql": skipped, "parse_errors": errors}


def load(paths: list[str | Path]) -> dict:
    """Lift every tree of one repo at one commit."""
    trees = [json.loads(read_source(str(p))) for p in paths]
    ids = {(t["repo"], t["commit"]) for t in trees}
    if len(ids) != 1:
        raise ValueError(f"trees must share one repo and commit, got {sorted(ids)}")
    repo, commit = ids.pop()
    profiles = load_profiles()
    env: dict[str, set] = {}
    for t in trees:
        if t["language"] in profiles:
            for k, v in constants(t, {**profiles["defaults"], **profiles[t["language"]]}).items():
                env.setdefault(k, set()).add(v)
    shared = {k: next(iter(v)) for k, v in env.items() if len(v) == 1}      # two values for one name: not guessed
    lifted = [lift(t, profiles, shared) for t in trees]
    return {"doc_id": f"CODE-{repo}", "version": commit, "profile": profiles["version"],
            "units": [u for x in lifted for u in x["units"]],
            "skipped_sql": sorted({s for x in lifted for s in x["skipped_sql"]}),
            "parse_errors": sum(x["parse_errors"] for x in lifted)}


def unit_iri(doc_id: str, u: dict) -> NamedNode:
    """Stable across commits: repo + path + qualified name."""
    h = hashlib.sha256(f"{doc_id}|{u['path']}|{u['name']}".encode()).hexdigest()[:10]
    return sop(f"{doc_id}-{h}")


def quads(code: dict) -> list[Quad]:
    doc, ver, units = code["doc_id"], code["version"], code["units"]
    g, out = graph_iri(doc, ver), []
    by_name: dict[str, list[dict]] = {}
    for u in units:
        by_name.setdefault(u["name"].split(".")[-1], []).append(u)
    for u in units:
        s = unit_iri(doc, u)
        a, b = u["lines"]

        def add(pred, obj, s=s):
            out.append(Quad(s, sop(pred), obj, g))

        out.append(Quad(s, RDF_TYPE, sop("CodeUnit"), g))
        add("label", Literal(u["name"]))
        add("language", Literal(u["language"]))
        add("logic_hash", Literal(u["logic_hash"]))
        add("source_span", Literal(f"{doc} v{ver} {u['path']} lines {a}-{b}"))
        for c in u["codes"]:
            add("cites_code", Literal(c))
        for c in u["columns"]:
            add("uses_column", NamedNode(f"{settings.base}db/{u['database']}/{c}"))
        for t in u["sops"]:
            add("mentions_sop", Literal(t))
        for callee in u["calls"]:
            hits = by_name.get(callee, [])
            if len(hits) == 1 and hits[0] is not u:       # ambiguous names are left out, not guessed
                add("calls", unit_iri(doc, hits[0]))
    return out
