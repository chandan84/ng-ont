"""Fetch the approved version of a Confluence page as HTML, ready for Docling."""
import os
from pathlib import Path


def fetch(page_id: str, out_dir: str = "inbox") -> str:
    import requests

    r = requests.get(
        f"{os.environ['WIKI_URL']}/wiki/api/v2/pages/{page_id}",
        params={"body-format": "view"},
        auth=(os.environ["WIKI_USER"], os.environ["WIKI_TOKEN"]),
        timeout=30,
    )
    r.raise_for_status()
    page = r.json()
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    path = Path(out_dir) / f"{page_id}_v{page['version']['number']}.html"
    path.write_text(f"<h1>{page['title']}</h1>\n{page['body']['view']['value']}", encoding="utf-8")
    return str(path)
