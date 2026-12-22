"""Docs -> sections.

Production: docling-serve with RQ workers (API and conversion workers scale separately).
Dev: in-process Docling. Template spreadsheets go to tables.py instead.
"""
import base64
import tempfile
import time
from pathlib import Path

from ngont.config import settings
from ngont.store import read_source


def convert_to_markdown(source: str, timeout_s: int = 900) -> str:
    """Convert one approved SOP (PDF, DOCX, PPTX, XLSX, HTML) to Markdown."""
    if settings.docling_serve_url:
        return _convert_remote(source, timeout_s)
    from docling.document_converter import DocumentConverter   # heavy import, dev only
    if source.startswith(("http://", "https://")):
        return DocumentConverter().convert(source).document.export_to_markdown()
    with tempfile.NamedTemporaryFile(suffix=Path(source).suffix) as f:
        f.write(read_source(source))
        f.flush()
        return DocumentConverter().convert(f.name).document.export_to_markdown()


def _convert_remote(source: str, timeout_s: int) -> str:
    import requests

    url = settings.docling_serve_url.rstrip("/")
    headers = {"X-Api-Key": settings.docling_serve_key} if settings.docling_serve_key else {}
    options = {"to_formats": ["md"]}
    if source.startswith(("http://", "https://")):
        body = {"http_sources": [{"url": source}], "options": options}
    else:
        data = base64.b64encode(read_source(source)).decode()
        body = {"file_sources": [{"base64_string": data, "filename": Path(source).name}], "options": options}

    task = requests.post(f"{url}/v1/convert/source/async", json=body, headers=headers, timeout=60).json()
    deadline = time.monotonic() + timeout_s
    while True:
        status = requests.get(f"{url}/v1/status/poll/{task['task_id']}", headers=headers, timeout=60).json()
        if status["task_status"] in ("success", "failure"):
            break
        if time.monotonic() > deadline:
            raise TimeoutError(f"docling-serve task {task['task_id']} still {status['task_status']}")
        time.sleep(3)
    if status["task_status"] == "failure":
        raise RuntimeError(f"docling-serve failed for {source}")
    result = requests.get(f"{url}/v1/result/{task['task_id']}", headers=headers, timeout=120).json()
    return result["document"]["md_content"]


def split_sections(markdown: str) -> list[dict]:
    """Split Markdown by heading. Character offsets from extraction are relative to each section."""
    sections, head, buf = [], "Preamble", []
    for line in markdown.splitlines():
        if line.startswith("#"):
            if buf:
                sections.append({"heading": head, "text": "\n".join(buf).strip()})
            head, buf = line.lstrip("# ").strip(), []
        else:
            buf.append(line)
    if buf:
        sections.append({"heading": head, "text": "\n".join(buf).strip()})
    return [s for s in sections if s["text"]]


def to_sections(source: str) -> list[dict]:
    return split_sections(convert_to_markdown(source))
