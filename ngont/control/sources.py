"""Files, wiki pages, code and database schemas -> changes that wait for review. Nothing here can publish."""
import base64
import csv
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
import uuid
import zipfile
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import select

from ngont import align, code_tree, cst, drift, extract, graph, parse, release, tables
from ngont.config import settings
from ngont.control import governance as gov
from ngont.control import privacy, rules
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
def _cell(text: str) -> str:
    return " ".join(text.replace("|", "/").split())


def _line(cells: list[str]) -> str:
    """One table row on one line. The patient-data check needs that, to see which heading stands above a value."""
    return "| " + " | ".join(cells)


class _Html(html.parser.HTMLParser):
    INLINE = {"a", "abbr", "b", "bdi", "bdo", "big", "cite", "code", "del", "em", "font", "i", "img", "ins", "kbd", "label", "mark", "q", "s", "samp", "small",
              "span", "strike", "strong", "time", "tt", "u", "var", "wbr", "html", "body", "head", "tbody", "thead", "tfoot", "colgroup", "col"}

    def __init__(self):
        super().__init__()
        self.skip, self.page, self.tables = 0, [], []        # a table: its rows of [parts, width, height], what stands beside the cells, the tables inside it

    def _out(self) -> list:
        """Where text goes now: the open cell, or beside the table, or the page."""
        if not self.tables:
            return self.page
        t = self.tables[-1]
        return t["cell"][0] if t["cell"] else t["beside"]

    def handle_starttag(self, tag, attrs):
        t = self.tables[-1] if self.tables else None
        if tag in ("script", "style"):
            self.skip += 1
        elif tag == "table":
            self.tables.append({"rows": [], "cell": None, "beside": [], "inner": []})
        elif tag == "tr" and t:
            t["rows"].append([])
            t["cell"] = None
        elif tag in ("td", "th") and t:
            a = dict(attrs)
            size = lambda k: min(int(a[k]), 100) if (a.get(k) or "").isdecimal() else 1
            t["cell"] = [[], max(1, size("colspan")), max(1, size("rowspan"))]
            if not t["rows"]:
                t["rows"].append([])
            t["rows"][-1].append(t["cell"])
        elif re.fullmatch(r"h[1-6]", tag):
            self._out().append("\n\n" + "#" * int(tag[1]) + " ")
        elif tag not in self.INLINE:
            self._out().append(" " if tag in ("sup", "sub") else "\n")

    def handle_endtag(self, tag):
        t = self.tables[-1] if self.tables else None
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag == "table" and t:
            self._end_table()
        elif tag in ("tr", "td", "th") and t:
            t["cell"] = None
        elif tag not in self.INLINE:
            self._out().append(" " if tag in ("sup", "sub") else "\n")

    def handle_data(self, data):
        if not self.skip:
            self._out().append(re.sub(r"\s+", " ", data))

    def _end_table(self):
        t = self.tables.pop()
        beside = "".join(t["beside"]).strip()
        if all(len(r) < 2 for r in t["rows"]):               # it only arranges the page, so its headings and paragraphs stay
            lines = ["".join(c[0]) for r in t["rows"] for c in r]
        else:
            lines, below = [], {}                            # below: column -> [text, rows still to fill], for cells that reach down
            for r in t["rows"]:
                cells, todo = [], [(_cell(re.sub(r"^\s*#+ ", "", "".join(c[0]))), c[1], c[2]) for c in r]
                while todo or len(cells) in below:
                    if len(cells) in below:
                        held = below[len(cells)]
                        held[1] -= 1
                        if not held[1]:
                            del below[len(cells)]
                        cells.append(held[0])
                        continue
                    text, wide, high = todo.pop(0)
                    for x in [text] + [""] * (wide - 1):
                        if high > 1:
                            below[len(cells)] = [x, high - 1]
                        cells.append(x)
                lines.append(_line(cells))
        text = "\n".join(["", *([beside] if beside else []), *lines, *t["inner"], ""])
        parent = self.tables[-1] if self.tables else None
        if parent and sum(map(len, parent["rows"])) > 1:
            parent["inner"].append(text.strip())             # after the outer table, so that no row of it is torn apart
        else:
            self._out().append(text)

    def text(self) -> str:
        while self.tables:
            self._end_table()
        return "".join(self.page)


def html_to_markdown(text: str) -> str:
    p = _Html()
    p.feed(text)
    p.close()
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]*\n[ \t]*", "\n", p.text())).strip()


GONE = {"moveFrom", "del"}                                    # tracked deletions: not part of the document, but still in the file
SIGNS = {"tab": "\t", "br": "\n", "cr": "\n", "noBreakHyphen": "-"}


def _local(e) -> str:
    return e.tag.rsplit("}", 1)[-1] if isinstance(e.tag, str) else ""


def _para(p, leave=GONE) -> str:
    """All visible text of one paragraph, with tracked insertions and form fields, which the libraries leave out."""
    return "".join((e.text or "") if _local(e) in ("t", "delText") else SIGNS.get(_local(e), "") or _para(e, leave)
                   for e in p if _local(e) not in {"txbxContent", "Fallback", "pPr", *leave})


def _within(e, name: str) -> list:
    """The rows of a table or the cells of a row, also inside content controls, but not those of a table in a cell."""
    return [x for c in e for x in ([c] if _local(c) == name else [] if _local(c) == "tbl" else _within(c, name))]


def _rows(table, leave=GONE) -> list[str]:
    """One line per row. A merged cell keeps its columns in place: empty to the right, repeated downwards."""
    out, inner, above = [], [], {}
    for tr in _within(table, "tr"):
        cells = []
        for tc in _within(tr, "tc"):
            look = {_local(x): next(iter(x.attrib.values()), "") for p in tc if _local(p) == "tcPr" for x in p}
            text = _cell(" ".join(_lines(tc, leave, tables=False)))
            if "vMerge" in look and look["vMerge"] != "restart":
                text = above.get(len(cells), "")
            above[len(cells)] = text
            cells += [text] + [""] * (int(look.get("gridSpan") or 1) - 1)
            inner += [line for t in _within(tc, "tbl") for line in _rows(t, leave)]
        out.append(_line(cells))
    return out + inner                                       # tables inside cells come after this one, so that none of its rows is torn apart


def _lines(e, leave=GONE, tables=True) -> list[str]:
    """Every paragraph, table row, comment and chart label of an Office part, wherever it stands."""
    out = []
    for c in e:
        name = _local(c)
        if name in {"Fallback", "pPr", *leave}:
            continue
        if name == "tbl":
            out += _rows(c, leave) if tables else []
        elif name == "text":                                 # comments in Excel and in older PowerPoint files
            out.append("".join(c.itertext()))
        elif name == "strCache":
            out.append(" | ".join(v.text or "" for v in c.iter() if _local(v) == "v"))
        else:
            out += ([_para(c, leave)] if name == "p" else []) + _lines(c, leave, tables)
    return [t for t in out if t.strip(" |\t\n")]


def _missed(have: str, texts: list[str]) -> list[str]:
    """Paragraphs that the normal reader did not return."""
    flat, out = re.sub(r"\s+", "", have), []
    for t in texts:
        if (bare := re.sub(r"\s+", "", t)) not in flat:
            out.append(t.strip())
            flat += "\0" + bare
    return out


def _pictures(package) -> int:
    return sum(str(p.content_type).startswith("image/") for p in package.iter_parts())


def _pdf(data: bytes, notes: list[str]) -> str:
    if settings.docling_serve_url:
        key = f"inbox/{uuid.uuid4().hex}.pdf"
        shared().put(key, data)
        try:
            text = parse.convert_to_markdown(f"store:{key}")
        finally:
            shared().delete(key)                            # a refused file must not stay behind
        if n := text.count("<!-- image -->"):
            notes.append(f"{n} {'picture' if n == 1 else 'pictures'} in the file")
        return text
    from pypdf import PdfReader

    pdf = PdfReader(io.BytesIO(data))
    pages = [(i, (p.extract_text() or "").strip()) for i, p in enumerate(pdf.pages, 1)]
    blank = [i for i, t in pages if len(t) < 20]
    if len(blank) > len(pages) / 2:
        raise gov.Refused("This PDF is a scan with no text in it. Run text recognition first, or upload the Word file.", 422)
    if blank:
        notes.append(f"{'Page' if len(blank) == 1 else 'Pages'} {', '.join(map(str, blank))}: almost no text, perhaps a picture")
    form = []
    for k, f in (pdf.get_fields() or {}).items():
        v = f.get("/V")
        parts = [x.decode("latin-1") if isinstance(x, bytes) else x for x in (v if isinstance(v, list) else [v])]
        if f.get("/FT") == "/Sig" or v in (None, "", "/Off"):  # a signature is bytes, not text
            continue
        if all(isinstance(x, (str, int, float)) for x in parts):
            form.append(f"{k}: {', '.join(map(str, parts))}")
        else:
            notes.append(f"Form field {k}: it could not be read")
    return "\n\n".join([f"# Page {i}\n{t}" for i, t in pages if t] + (["# Form fields\n" + "\n".join(form)] if form else []))


def _docx(data: bytes, notes: list[str]) -> str:
    import docx
    from docx.oxml import parse_xml
    from docx.table import Table

    d, out = docx.Document(io.BytesIO(data)), []
    for block in d.iter_inner_content():
        if isinstance(block, Table):
            out += _rows(block._tbl)
        else:
            level = re.match(r"Heading (\d)", block.style.name or "") if block.style else None
            out.append(("#" * int(level[1]) + " " if level else "") + _para(block._p))
    roots = [d.element.body, *(parse_xml(p.blob) for p in d.part.package.iter_parts()
                               if re.search(r"/(header|footer|footnotes|endnotes|comments|diagrams/data|charts/chart)\d*\.xml$", str(p.partname)))]
    full = [x for r in roots for x in _lines(r, leave=set())]
    gone = [*("".join(e.itertext()) for r in roots for e in r.iter() if _local(e) in GONE), *full, "\n".join(x for x in full if x[0] == "|")]
    if any(map(privacy.scan, gone)) and not privacy.scan("\n".join(x for r in roots for x in _lines(r))):
        raise PatientData("Text that was deleted with Track Changes is still in this file, and it seems to hold patient data. Accept all changes in Word, save, and upload again.", 422)
    if more := _missed("\n".join(out), [x for r in roots for x in _lines(r)]):
        out += ["# Headers, notes, text boxes and diagrams", *more]
    if n := _pictures(d.part.package):
        notes.append(f"{n} {'picture' if n == 1 else 'pictures'} in the file")
    return "\n".join(out)


def _pptx(data: bytes, notes: list[str]) -> str:
    from pptx import Presentation
    from pptx.oxml import parse_xml

    deck, out = Presentation(io.BytesIO(data)), []
    for i, slide in enumerate(deck.slides, 1):
        text, rest = _lines(slide.element), _lines(slide.notes_slide.element) if slide.has_notes_slide else []
        for rel in slide.part.rels.values():
            if not rel.is_external and re.search(r"/(diagrams/data|charts/chart|comments/)[^/]*\.xml$", str(rel.target_part.partname)):
                rest += _lines(parse_xml(rel.target_part.blob))
        out.append("\n".join([f"# Slide {i}", *text, *_missed("\n".join(text), rest)]))
    if n := _pictures(deck.part.package):
        notes.append(f"{n} {'picture' if n == 1 else 'pictures'} in the file")
    return "\n\n".join(out)


def _page_headers(z: zipfile.ZipFile, name: str) -> list[str]:
    """What prints at the top and bottom of each page. Read in blocks, because a sheet can unpack to hundreds of megabytes."""
    found, tail = {}, b""
    with z.open(name) as f:
        while block := f.read(1 << 20):
            tail += block
            for x in re.findall(rb"<(?:odd|even|first)(?:Header|Footer)>([^<]*)</", tail):
                found[re.sub(r'&(?:"[^"]*"|K[0-9A-Fa-f]{6}|\d+|[A-Z])', "\n", html.unescape(x.decode("utf-8", "replace"))).replace("&&", "&")] = 1        # &L, &14: layout, not text
            tail = tail[-8192:]
    return list(found)


def _xlsx(data: bytes, notes: list[str]) -> str:
    from docx.oxml import parse_xml
    from openpyxl import load_workbook

    out = [f"# Sheet {ws.title}\n" + "\n".join(_line(["" if v is None else _cell(str(v)) for v in row]) for row in ws.iter_rows(values_only=True))
           for ws in load_workbook(io.BytesIO(data), read_only=True, data_only=True).worksheets]
    side = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for n in z.namelist():
            if re.match(r"xl/(comments|threadedComments|drawings|diagrams/data|charts/chart)/?[^/]*\.xml$", n):
                side += _lines(parse_xml(z.read(n)))
            elif re.match(r"xl/worksheets/[^/]+\.xml$", n):
                side += _page_headers(z, n)
        if n := sum(x.startswith("xl/media/") for x in z.namelist()):
            notes.append(f"{n} {'picture' if n == 1 else 'pictures'} in the file")
    if more := _missed("", side):
        out.append("# Comments, text boxes, diagrams and page headers\n" + "\n".join(more))
    return "\n\n".join(out)


def _csv(text: str) -> str:
    """One line per row, also when a cell holds line breaks."""
    first = text.split("\n", 1)[0]
    try:
        return "\n".join(_line([_cell(c) for c in r]) for r in csv.reader(io.StringIO(text), strict=True, delimiter=max(",;\t|", key=first.count)))
    except csv.Error:
        return text


def to_markdown(name: str, data: bytes, notes: list[str] | None = None) -> str:
    """notes: gets one line for each part that could not be read, for the reviewer to see."""
    kind, notes = Path(name).suffix.lower(), notes if notes is not None else []
    reader = {".pdf": _pdf, ".docx": _docx, ".pptx": _pptx, ".xlsx": _xlsx}.get(kind)
    if reader:
        return reader(data, notes)
    text = data.decode("utf-8", "replace")
    return {".html": html_to_markdown, ".csv": _csv}.get(kind, str)(text)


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


def ingest(name: str, data: bytes, doc_id: str, version: str, by: str, origin: str, via: str = "") -> dict:
    if not (NAME.match(doc_id) and NAME.match(version)):
        raise gov.Refused("Use letters, digits, dots and dashes for the document ID and version.", 422)
    sha = hashlib.sha256(data).hexdigest()
    key = f"documents/{doc_id}/v{version}/{sha[:12]}{Path(name).suffix.lower()}"
    unread: list[str] = []
    text = to_markdown(name, data, unread)
    found = privacy.scan(text) or (privacy.scan(data.decode("utf-8", "replace")) if name.lower().endswith(".csv") else [])       # a stray quote can hide rows
    if found:
        raise PatientData(f"This document seems to hold patient or personal data ({', '.join(found)}). Remove it and upload again.", 422)
    shared().put(key, data)
    template = _template(name.lower(), data)
    if template:
        facts, model, prompt = tables.read(f"store:{key}", template, doc_id, version), "none (template)", template
        parts = [{"heading": f["section"], "text": f["row"]} for f in facts]
    else:
        if not gov.get_settings()["ingest_enabled"]:
            raise gov.Refused("Reading documents with Claude is switched off.", 403)
        parts = sections(text)
        facts, model, prompt = extract.facts(parts, doc_id, version), settings.extract_model, extract.load_prompt()["version"]
    saved = json.dumps(parts, ensure_ascii=False).encode()
    text_sha = hashlib.sha256(saved).hexdigest()
    shared().put(rules.text_key(doc_id, version, text_sha), saved)
    prov = graph.provenance_quads(doc_id, version, source=origin or f"store:{key}", sha256=sha, model=model, prompt=prompt)
    prov.append(graph.Quad(graph.graph_iri(doc_id, version), graph.ng("textSha"), graph.Literal(text_sha), graph.NamedNode(settings.registry)))
    change = gov.submit(kind="document", doc_id=doc_id, version=version, title=f"{doc_id} version {version}", by=by, via=via,
                        quads=graph.facts_to_quads(facts, doc_id, version),
                        prov=prov, payload={"file": name, "sha256": sha, "text_sha": text_sha, "store": key, "model": model, "prompt": prompt, "unread": unread})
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


def _page(c: Connector, page_id: str, by: str) -> dict:
    import requests

    r = requests.get(f"{c.config['url']}/wiki/api/v2/pages/{page_id}", params={"body-format": "view"},
                     auth=(c.config["user"], secret(c.secret)), timeout=30, allow_redirects=False)
    if r.status_code != 200:
        raise gov.Refused(f"Confluence answered {r.status_code}.", 502)
    page = r.json()
    doc, ver = f"WIKI-{page_id}", str(page["version"]["number"])
    with session() as s:
        if s.scalar(select(Change.id).where(Change.tenant == TENANT, Change.doc_id == doc, Change.version == ver).limit(1)):
            return {"version": ver, "skipped": "already read"}
    body = f"<h1>{page['title']}</h1>\n{page['body']['view']['value']}".encode()
    try:
        return {"version": ver, **ingest(f"{doc}.html", body, doc, ver, by, f"{c.config['url']}/wiki/pages/{page_id}", via="wiki")}
    except gov.NoRules:
        if gov.live_graph(release.load()[0], doc):          # it had rules before, so a person must look
            raise gov.Refused("This page has live rules, but its new version has none. Retire it, or correct the page.", 422)
        with session() as s:
            if old := s.scalar(select(Change).where(Change.tenant == TENANT, Change.doc_id == doc, Change.status.in_(("in_review", "failed", "publishing"))).limit(1)):
                raise gov.Refused(f"The new version of this page has no rules, but version {old.version} is still open. Reject that one, or correct the page.", 422)
        return {"version": ver, "skipped": "no rules on this page"}


def sync_confluence(c: Connector, by: str) -> dict:
    """One bad page never stops the others."""
    done, failed = [], []
    for page_id in c.config["pages"]:
        try:
            done.append({"page": page_id, **_page(c, page_id, by)})
        except gov.Refused as e:
            failed.append(f"Page {page_id}: {e}")
        except Exception as e:
            log.exception("wiki page %s", page_id)
            failed.append(f"Page {page_id}: {type(e).__name__}. The server log has the details.")
    return {"pages": done, **({"failed": failed} if failed else {})}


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
    home = f"sources/{c.id}/"                              # two databases of one kind must not overwrite each other
    old = [k for k in shared().keys(home + "snapshots/") if k < f"{home}snapshots/{day}.txt"]
    try:
        found = drift.changes(shared().get(old[-1])[0].decode() if old else None, text)
    except ValueError:
        raise gov.Refused("No columns found. Check the schema name and the login's rights.", 422)
    shared().put(f"{home}snapshots/{day}.txt", text.encode())
    shared().put(f"{home}columns.tsv", drift.column_list(engine, text).encode())
    touched = [x for x in drift.impact(release.load()[0], engine, found) if x["steps"] or x["code"]]
    if touched:
        with session() as s:
            s.add(Ticket(kind="drift", title=f"{len(touched)} database changes touch live rules or code ({c.name})",
                         detail={"source": c.name, "engine": engine, "changes": touched}, created_by=by))
    return {"columns": len(drift.columns(text)), "changed": len(found), "touches_rules": len(touched)}


def match_columns(engine: str, by: str) -> dict:
    with session() as s:
        cons = [c.id for c in s.scalars(select(Connector).where(Connector.tenant == TENANT, Connector.kind == "database")) if c.config["engine"] == engine]
    lists = [hit[0].decode() for k in (f"columns/{engine}.tsv", *(f"sources/{i}/columns.tsv" for i in cons)) if (hit := shared().get(k))]
    if not lists:
        raise gov.Refused(f"Scan a {engine} database first.", 404)
    triples = release.current_triples(release.load()[0])
    terms = {t.subject for t in triples if t.predicate == graph.RDF_TYPE and t.object == graph.sop("Term")}
    by_term = {t.subject: t.object.value for t in triples if t.subject in terms and t.predicate == graph.sop("label")}     # one spelling is enough
    labels = sorted(by_term.values())
    rows = align.align_terms(labels, {r["iri"]: r["label"] for text in lists for r in align.rows_of(text)})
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


def stuck(j: Job) -> bool:
    """Its server died, or its start was lost. A run ends after 30 minutes at the latest."""
    return (j.status == "running" and aware(j.started_at) < now() - timedelta(minutes=31)) or (
        j.status == "queued" and aware(j.at) < now() - timedelta(minutes=31))


def dispatch(job_id: int) -> None:
    try:
        _dispatch(job_id)
    except Exception as e:
        log.exception("job %s could not start", job_id)
        with session() as s:
            j = s.scalar(select(Job).where(Job.id == job_id).with_for_update())
            if j.status != "queued":
                return                                      # it did start: only the answer was lost
            j.status, j.error, j.finished_at = "failed", f"It could not start ({type(e).__name__}). Run it again.", now()
            gov.audit(s, "system", "job.failed", f"job:{job_id}", error=j.error)


def _dispatch(job_id: int) -> None:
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


def run_job(job_id: int) -> bool:
    """False: another server seems to be running it, so ask again later. That way a job whose server died is picked up."""
    with session() as s:
        j = s.scalar(select(Job).where(Job.tenant == TENANT, Job.id == job_id).with_for_update())
        if not j or j.status in ("done", "failed"):
            return True                                     # Cloud Tasks may deliver a job twice
        if j.status == "running" and not stuck(j):
            return False
        j.status, j.started_at, j.error = "running", now(), ""
    try:
        result = KINDS[j.kind](j.payload, j.created_by)
        error = " ".join(result.pop("failed", []))
    except gov.Refused as e:
        result, error = {}, str(e)
    except Exception as e:
        log.exception("job %s", job_id)
        result, error = {}, f"{type(e).__name__}. The server log has the details (job {job_id})."
    with session() as s:
        j = s.get(Job, job_id)
        j.status, j.result, j.error, j.finished_at = "failed" if error else "done", json.loads(json.dumps(result, default=str)), error, now()
        gov.audit(s, "system", f"job.{j.status}", f"job:{job_id}", error=error[:300])
    return True
