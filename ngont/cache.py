"""Content-addressed cache for LLM calls.

The key covers everything that can change the answer: section text, prompt version,
model id and schema hash. Re-running an unchanged section costs nothing, and a prompt
or model change invalidates exactly the entries it affects.
"""
import hashlib
import json
from pathlib import Path
from typing import Any, Callable

from ngont.config import settings


def key(**parts: Any) -> str:
    blob = json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(blob).hexdigest()


def file_hash(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:12]


def cached(namespace: str, k: str, compute: Callable[[], Any], root: Path | None = None) -> Any:
    root = root or settings.cache_dir
    p = root / namespace / k[:2] / f"{k}.json"
    if p.exists():
        return json.loads(p.read_text())
    value = compute()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False))
    tmp.replace(p)                       # atomic: concurrent workers never read half a file
    return value
