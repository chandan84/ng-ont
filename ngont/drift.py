"""What changed since the last run? Only changed parts get re-extracted and re-reviewed."""
import difflib
import hashlib
import json
from pathlib import Path

from ngont.config import ROOT

STATE = ROOT / "snapshots" / "sections.json"


def changed_sections(doc_id: str, sections: list[dict], state: Path = STATE) -> list[dict]:
    seen = json.loads(state.read_text()) if state.exists() else {}
    old = seen.get(doc_id, {})
    new = {s["heading"]: hashlib.sha256(s["text"].encode()).hexdigest() for s in sections}
    seen[doc_id] = new
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps(seen, indent=1))
    return [s for s in sections if old.get(s["heading"]) != new[s["heading"]]]


def schema_drift(prev: str | Path, now: str | Path) -> list[str]:
    a = Path(prev).read_text().splitlines() if Path(prev).exists() else []
    b = Path(now).read_text().splitlines()
    diff = difflib.unified_diff(a, b, lineterm="", n=0)
    return [l for l in diff if l[:1] in "+-" and not l.startswith(("+++", "---"))]
