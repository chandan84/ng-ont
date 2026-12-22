"""Files, wiki pages, code and database schemas -> changes that wait for review. Nothing here can publish."""
import base64
import hashlib
import html.parser
import io
import ipaddress
import json
import logging
import os
import re
import subprocess
import tempfile
import threading
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import select

from ngont import align, code_tree, cst, drift, extract, graph, parse, release, tables
from ngont.config import settings
from ngont.control import governance as gov
from ngont.control import privacy
from ngont.control.db import TENANT, Change, Connector, Job, Ticket, aware, now, session
from ngont.store import shared

log = logging.getLogger("ngont")
class PatientData(gov.Refused):
    pass


NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
TYPES = (".pdf", ".docx", ".pptx", ".xlsx", ".csv", ".md", ".txt", ".html")
MAX_UPLOAD, MAX_SECTION = 25_000_000, 12_000
SECRET_PREFIX = "ngont-src-"
ENGINES = {"pg": "postgresql+psycopg", "oracle": "oracle+oracledb", "mysql": "mysql+pymysql", "mssql": "mssql+pymssql"}


# ---- documents -> Markdown -----------------------------------------------------------------------------
class _Html(html.parser.HTMLParser):
    BLOCK = {"p", "div", "li", "tr", "br", "table", "ul", "ol"}

    def __init__(self):
        super().__init__()
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif re.fullmatch(r"h[1-6]", tag):
            self.out.append("\n\n" + "#" * int(tag[1]) + " ")
        elif tag in self.BLOCK:
            self.out.append("\n")
        elif tag in ("td", "th"):
            self.out.append(" | ")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCK or re.fullmatch(r"h[1-6]", tag):
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(re.sub(r"\s+", " ", data))


def html_to_markdown(text: str) -> str:
    p = _Html()
    p.feed(text)
    return re.sub(r"\n{3,}", "\n\n", "".join(p.out)).strip()


def to_markdown(name: str, data: bytes) -> str:
    kind = Path(name).suffix.lower()
    if kind == ".pdf":
        if settings.docling_serve_url:
            shared().put(f"inbox/{hashlib.sha256(data).hexdigest()}.pdf", data)
            return parse.convert_to_markdown(f"store:inbox/{hashlib.sha256(data).hexdigest()}.pdf")
        from pypdf import PdfReader

        pages = [(i, (p.extract_text() or "").strip()) for i, p in enumerate(PdfReader(io.BytesIO(data)).pages, 1)]
        blank = [i for i, t in pages if len(t) < 20]
        if len(blank) > len(pages) / 2:
            raise gov.Refused("This PDF is a scan with no text in it. Run text recognition first, or upload the Word file.", 422)
        return "\n\n".join(f"# Page {i}\n{t}" for i, t in pages if t)
    if kind == ".docx":
        import docx
        from docx.table import Table

        out = []
        for block in docx.Document(io.BytesIO(data)).iter_inner_content():
            if isinstance(block, Table):
                out += [" | ".join(c.text.strip() for c in r.cells) for r in block.rows]
            else:
                level = re.match(r"Heading (\d)", block.style.name or "") if block.style else None
                out.append(("#" * int(level[1]) + " " if level else "") + block.text)
        return "\n".join(out)
    if kind == ".pptx":
        from pptx import Presentation

        return "\n\n".join(f"# Slide {i}\n" + "\n".join(s.text_frame.text for s in slide.shapes if s.has_text_frame)
                           for i, slide in enumerate(Presentation(io.BytesIO(data)).slides, 1))
    if kind == ".xlsx":
        from openpyxl import load_workbook

        return "\n\n".join(f"# Sheet {ws.title}\n" + "\n".join(" | ".join("" if v is None else str(v) for v in row)
                           for row in ws.iter_rows(values_only=True)) for ws in load_workbook(io.BytesIO(data), read_only=True, data_only=True))
    text = data.decode("utf-8", "replace")
    return html_to_markdown(text) if kind == ".html" else text


def sections(markdown: str) -> list[dict]:
    """By heading. Long ones are cut at a paragraph; repeated headings get a number, so a citation names one place."""
    out, seen = [], {}
    for s in parse.split_sections(markdown):
        parts, buf = [], ""
        for para in re.split(r"(?<=\n)", s["text"]):
            if buf and len(buf) + len(para) > MAX_SECTION:
                parts.append(buf)
                buf = ""
            buf += para
        parts.append(buf)
        for text in parts:
            n = seen[s["heading"]] = seen.get(s["heading"], 0) + 1
            out.append({"heading": s["heading"] + (f" (part {n})" if n > 1 else ""), "text": text})
    return out


def _template(name: str, data: bytes) -> str | None:
    """A spreadsheet that follows a known template is read exactly, without a model."""
    import pandas as pd

    for key, spec in tables.TEMPLATES.items():
        try:
            df = (pd.read_excel(io.BytesIO(data), sheet_name=spec["sheet"], nrows=0) if name.endswith(".xlsx")
                  else pd.read_csv(io.BytesIO(data), nrows=0) if name.endswith(".csv") else None)
        except ValueError:
            continue
        if df is not None and set(spec["columns"]) <= set(df.columns):
            return key
    return None


def ingest(name: str, data: bytes, doc_id: str, version: str, by: str, origin: str) -> dict:
    if not (NAME.match(doc_id) and NAME.match(version)):
        raise gov.Refused("Use letters, digits, dots and dashes for the document ID and version.", 422)
    sha = hashlib.sha256(data).hexdigest()
    key = f"documents/{doc_id}/v{version}/{sha[:12]}{Path(name).suffix.lower()}"
    text = to_markdown(name, data)
    found = privacy.scan(text)
    if found:
        raise PatientData(f"This document seems to hold patient or personal data ({', '.join(found)}). Remove it and upload again.", 422)
    shared().put(key, data)
    template = _template(name.lower(), data)
    if template:
        parts = []
        facts, model, prompt = tables.read(f"store:{key}", template, doc_id, version), "none (template)", template
    else:
        if not gov.get_settings()["ingest_enabled"]:
            raise gov.Refused("Reading documents with Claude is switched off.", 403)
        parts = sections(text)
        facts, model, prompt = extract.facts(parts, doc_id, version), settings.extract_model, extract.load_prompt()["version"]
    shared().put(f"texts/{doc_id}/v{version}.json", json.dumps(parts, ensure_ascii=False).encode())
    change = gov.submit(kind="document", doc_id=doc_id, version=version, title=f"{doc_id} version {version}", by=by,
                        quads=graph.facts_to_quads(facts, doc_id, version),
                        prov=graph.provenance_quads(doc_id, version, source=origin or f"store:{key}", sha256=sha, model=model, prompt=prompt),
                        payload={"file": name, "sha256": sha, "store": key, "model": model, "prompt": prompt})
    return {"change": change, "facts": len(facts)}


# ---- connectors ----------------------------------------------------------------------------------------
def secret(name: str) -> str:
    """Only secrets named ngont-src-... can be read, so a connector cannot ask for the app's own keys."""
    if not name:
        return ""
    if not re.fullmatch(SECRET_PREFIX + r"[a-z0-9-]{1,80}", name):
        raise gov.Refused(f"Secret names must start with {SECRET_PREFIX}", 422)
    local = os.environ.get("NGONT_SECRET_" + name.removeprefix(SECRET_PREFIX).upper().replace("-", "_"))
    if local:
        return local
    from google.cloud import secretmanager

    path = f"projects/{os.environ['GOOGLE_CLOUD_PROJECT']}/secrets/{name}/versions/latest"
    return secretmanager.SecretManagerServiceClient().access_secret_version(name=path).payload.data.decode().strip()


def safe_url(url: str) -> str:
    u = urlsplit(url)
    host = u.hostname or ""
    try:
        ipaddress.ip_address(host)
        bare = True
    except ValueError:
        bare = False
    if u.scheme != "https" or bare or "." not in host or host.endswith((".internal", ".local")) or u.username:
        raise gov.Refused("Use a normal https:// address without a login in it.", 422)
    return url.rstrip("/")


def check_connector(kind: str, config: dict, secret_name: str) -> dict:
    if secret_name and not re.fullmatch(SECRET_PREFIX + r"[a-z0-9-]{1,80}", secret_name):
        raise gov.Refused(f"Secret names must start with {SECRET_PREFIX}", 422)
    if kind == "confluence":
        pages = [str(p) for p in config.get("pages", [])]
        if not pages or not all(p.isdigit() for p in pages):
            raise gov.Refused("List at least one page ID (digits only).", 422)
        return {"url": safe_url(config.get("url", "")), "user": str(config.get("user", "")), "pages": pages}
    if kind == "git":
        branch = str(config.get("branch") or "main")
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._/-]*", branch):
            raise gov.Refused("That branch name is not valid.", 422)
        return {"url": safe_url(config.get("url", "")), "branch": branch, "dialect": str(config.get("dialect") or "oracle"),
                "database": str(config.get("database") or "oracle")}
    if kind == "database":
        if config.get("engine") not in ENGINES or not secret_name:
            raise gov.Refused("Choose an engine and give the name of the secret that holds the connection URL.", 422)
        return {"engine": config["engine"], "schema": str(config.get("schema") or "") or None}
    raise gov.Refused("unknown connector", 422)


def sync_confluence(c: Connector, by: str) -> dict:
    import requests

    done = []
    for page_id in c.config["pages"]:
        r = requests.get(f"{c.config['url']}/wiki/api/v2/pages/{page_id}", params={"body-format": "view"},
                         auth=(c.config["user"], secret(c.secret)), timeout=30, allow_redirects=False)
        if r.status_code != 200:
            raise gov.Refused(f"Confluence answered {r.status_code} for page {page_id}.", 502)
        page = r.json()
        doc, ver = f"WIKI-{page_id}", str(page["version"]["number"])
        with session() as s:
            if s.scalar(select(Change.id).where(Change.tenant == TENANT, Change.doc_id == doc, Change.version == ver).limit(1)):
                done.append({"page": page_id, "version": ver, "skipped": "already read"})
                continue
        body = f"<h1>{page['title']}</h1>\n{page['body']['view']['value']}".encode()
        done.append({"page": page_id, "version": ver,
                     **ingest(f"{doc}.html", body, doc, ver, by, f"{c.config['url']}/wiki/pages/{page_id}")})
    return {"pages": done}


def sync_git(c: Connector, by: str) -> dict:
    repo = Path(urlsplit(c.config["url"]).path).name.removesuffix(".git")
    if not NAME.match(repo):
        raise gov.Refused("That repository name cannot be used.", 422)
    env = {"PATH": os.environ["PATH"], "HOME": "/nonexistent", "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1", "GIT_ALLOW_PROTOCOL": "https"}
    env |= {k: v for k, v in os.environ.items() if k.lower() in ("https_proxy", "no_proxy", "ssl_cert_file", "git_ssl_cainfo")}
    token = secret(c.secret)
    if token:                                               # in the environment, so it never shows in the process list
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        env |= {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.extraHeader", "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}"}
    with tempfile.TemporaryDirectory() as tmp:
        root, trees = Path(tmp) / "src", Path(tmp) / "trees"
        run = lambda *a: subprocess.run(["git", *a], env=env, capture_output=True, text=True, timeout=600)
        got = run("-c", "core.symlinks=false", "clone", "-q", "--depth", "1", "--no-recurse-submodules", "--branch", c.config["branch"],
                  "--", c.config["url"], str(root))
        if got.returncode:
            raise gov.Refused("Git could not read this repository. Check the address, the branch and the token.", 502)
        commit = run("-C", str(root), "rev-parse", "--short=12", "HEAD").stdout.strip()
        files = [f for f in sorted(root.rglob("*")) if f.suffix in (*cst.LANGS, ".sql") and f.is_file() and not f.is_symlink() and ".git" not in f.parts]
        big = [f for f in files if f.stat().st_size > 1_000_000]
        files = [f for f in files if f not in big]
        if not files:
            raise gov.Refused("There are no Java, Python or SQL files in this repository.", 422)
        if len(files) > 5000:
            raise gov.Refused("More than 5,000 source files. Split the repository first.", 422)
        trees.mkdir()
        paths, sha = [], hashlib.sha256()
        for i, f in enumerate(files):
            p = trees / f"{i}.json"
            p.write_text(json.dumps(cst.tree(f, root, repo=repo, commit=commit, sql_dialect=c.config["dialect"], database=c.config["database"])))
            sha.update(p.read_bytes())
            paths.append(str(p))
        code = code_tree.load(paths)
    doc = code["doc_id"]
    with session() as s:
        if s.scalar(select(Change.id).where(Change.tenant == TENANT, Change.doc_id == doc, Change.version == commit,
                                            Change.status.in_(("in_review", "published"))).limit(1)):
            return {"skipped": f"commit {commit} was already read"}
    left_out = {"skipped_sql": code["skipped_sql"], "parse_errors": code["parse_errors"], "too_big": [f.name for f in big]}
    change = gov.submit(kind="code", doc_id=doc, version=commit, title=f"Code in {repo} at {commit}", by=by, quads=code_tree.quads(code),
                        prov=graph.provenance_quads(doc, commit, source=c.config["url"], sha256=sha.hexdigest(), model="none (deterministic)",
                                                    prompt=f"code_profiles@{code['profile']}"), payload=left_out)
    return {"change": change, "files": len(files), "units": len(code["units"]), **left_out}


def snapshot(url: str, schema: str | None) -> str:
    """Tables, columns, types and comments, in the text form drift.py reads. No table data is read."""
    from sqlalchemy import create_engine, inspect

    e = create_engine(url, pool_pre_ping=True)
    try:
        i, out = inspect(e), []
        for kind, names in (("table", i.get_table_names(schema)), ("view", i.get_view_names(schema))):
            for t in sorted(names):
                out.append(f"{t.replace(' ', '_')}   [{kind}]")
                for col in i.get_columns(t, schema):
                    out.append(f"  {str(col['name']).replace(' ', '_')}  {col['type']}")
                    if col.get("comment"):
                        out.append(" " * 32 + " ".join(col["comment"].split()))
                out.append("")
        return "\n".join(out)
    finally:
        e.dispose()


def sync_database(c: Connector, by: str) -> dict:
    engine, url = c.config["engine"], secret(c.secret)
    if not url.startswith(ENGINES[engine] + "://"):
        raise gov.Refused(f"The secret must hold a URL that starts with {ENGINES[engine]}://", 422)
    try:
        text = snapshot(url, c.config.get("schema"))
    except Exception as e:                                  # the driver's message can contain the password
        raise gov.Refused(f"Could not read the database ({type(e).__name__}). Check the network path, the login and the schema.", 502)
    day = now().date().isoformat()
    old = [k for k in shared().keys(f"snapshots/{engine}/") if k < f"snapshots/{engine}/{day}.txt"]
    try:
        found = drift.changes(shared().get(old[-1])[0].decode() if old else None, text)
    except ValueError:
        raise gov.Refused("No columns found. Check the schema name and the login's rights.", 422)
    shared().put(f"snapshots/{engine}/{day}.txt", text.encode())
    shared().put(f"columns/{engine}.tsv", drift.column_list(engine, text).encode())
    touched = [x for x in drift.impact(release.load()[0], engine, found) if x["steps"] or x["code"]]
    if touched:
        with session() as s:
            s.add(Ticket(kind="drift", title=f"{len(touched)} database changes touch live rules or code ({engine})",
                         detail={"engine": engine, "changes": touched}, created_by=by))
    return {"columns": len(drift.columns(text)), "changed": len(found), "touches_rules": len(touched)}


def match_columns(engine: str, by: str) -> dict:
    hit = shared().get(f"columns/{engine}.tsv")
    if not hit:
        raise gov.Refused(f"Scan a {engine} database first.", 404)
    triples = release.current_triples(release.load()[0])
    terms = {t.subject for t in triples if t.predicate == graph.RDF_TYPE and t.object == graph.sop("Term")}
    labels = [t.object.value for t in triples if t.subject in terms and t.predicate == graph.sop("label")]
    rows = align.align_terms(labels, {r["iri"]: r["label"] for r in align.rows_of(hit[0].decode())})
    rows = [{**r, "object_id": "db:" + r["object_id"].split("/db/", 1)[-1]} for r in rows]
    return {"terms": len(labels), "proposed": len(rows),
            "change": gov.submit_links("claims.sssom.tsv", rows, by, f"{len(rows)} terms matched to {engine} columns")}


# ---- jobs ----------------------------------------------------------------------------------------------
def _run_connector(p: dict, by: str) -> dict:
    with session() as s:
        c = s.get(Connector, p["connector"])
    if not c or c.tenant != TENANT:
        raise gov.Refused("This source was removed.", 404)
    return {"confluence": sync_confluence, "git": sync_git, "database": sync_database}[c.kind](c, by)


def _run_file(p: dict, by: str) -> dict:
    hit = shared().get(p["key"])
    if not hit:
        raise gov.Refused("The uploaded file is gone. Upload it again.", 404)
    try:
        out = ingest(p["name"], hit[0], p["doc_id"], p["version"], by, "")
    except PatientData:                                     # do not keep a copy of it
        shared().delete(p["key"])
        raise
    shared().delete(p["key"])
    return out


KINDS = {"file": _run_file, "connector": _run_connector, "columns": lambda p, by: match_columns(p["engine"], by)}


def enqueue(kind: str, title: str, payload: dict, by: str) -> int:
    with session() as s:
        j = Job(kind=kind, title=title, payload=payload, created_by=by)
        s.add(j)
        s.flush()
        gov.audit(s, by, "job.started", f"job:{j.id}", kind=kind, title=title)
    dispatch(j.id)
    return j.id


def dispatch(job_id: int) -> None:
    queue = os.environ.get("TASKS_QUEUE")
    if not queue:                                           # one machine: run it right here
        threading.Thread(target=run_job, args=(job_id,), daemon=True).start()
        return
    from google.cloud import tasks_v2
    from google.protobuf import duration_pb2

    base = os.environ["PUBLIC_URL"]
    tasks_v2.CloudTasksClient().create_task(parent=queue, task=tasks_v2.Task(
        dispatch_deadline=duration_pb2.Duration(seconds=1800),
        http_request=tasks_v2.HttpRequest(url=f"{base}/internal/jobs/{job_id}", http_method=tasks_v2.HttpMethod.POST,
                                          oidc_token=tasks_v2.OidcToken(service_account_email=os.environ["INVOKER_SA"], audience=base))))


def run_job(job_id: int) -> None:
    with session() as s:
        j = s.scalar(select(Job).where(Job.tenant == TENANT, Job.id == job_id).with_for_update())
        dead = j and j.status == "running" and aware(j.started_at) < now() - timedelta(minutes=31)
        if not j or not (j.status == "queued" or dead):
            return                                          # Cloud Tasks may deliver a job twice
        j.status, j.started_at, j.error = "running", now(), ""
    try:
        result, error = KINDS[j.kind](j.payload, j.created_by), ""
    except gov.Refused as e:
        result, error = {}, str(e)
    except Exception as e:
        log.exception("job %s", job_id)
        result, error = {}, f"{type(e).__name__}. The server log has the details (job {job_id})."
    with session() as s:
        j = s.get(Job, job_id)
        j.status, j.result, j.error, j.finished_at = "failed" if error else "done", json.loads(json.dumps(result, default=str)), error, now()
        gov.audit(s, "system", f"job.{j.status}", f"job:{job_id}", error=error[:300])
