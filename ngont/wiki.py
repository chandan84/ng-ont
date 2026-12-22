"""Fetch the approved version of a Confluence page as HTML, ready for Docling."""
import os


def fetch(page_id: str) -> str:
    """Save the page in the shared store and return the source name to pass to /run."""
    import requests

    from ngont.store import shared

    r = requests.get(
        f"{os.environ['WIKI_URL']}/wiki/api/v2/pages/{page_id}",
        params={"body-format": "view"},
        auth=(os.environ["WIKI_USER"], os.environ["WIKI_TOKEN"]),
        timeout=30,
    )
    r.raise_for_status()
    page = r.json()
    key = f"inbox/{page_id}_v{page['version']['number']}.html"
    shared().put(key, f"<h1>{page['title']}</h1>\n{page['body']['view']['value']}".encode())
    return f"store:{key}"
