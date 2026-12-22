"""Content-addressed cache for LLM calls.

The key covers everything that can change the answer: section text, prompt version,
model id and schema hash. Re-running an unchanged section costs nothing, and a prompt
or model change invalidates exactly the entries it affects.
"""
import hashlib
import json
from pathlib import Path
from typing import Any, Callable


def key(**parts: Any) -> str:
    blob = json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(blob).hexdigest()


def file_hash(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:12]


def cached(namespace: str, k: str, compute: Callable[[], Any], store=None) -> Any:
    from ngont.store import shared

    store, name = store or shared(), f"cache/{namespace}/{k[:2]}/{k}.json"
    hit = store.get(name)
    if hit:
        return json.loads(hit[0])
    value = compute()
    store.put(name, json.dumps(value, ensure_ascii=False).encode())       # same key, same answer: last write is harmless
    return value
