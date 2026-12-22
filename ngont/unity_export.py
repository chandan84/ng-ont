"""Optional: package the release for Unity Ontology (Unity Catalog OSS).

Unity Ontology imports RDF and OWL, so no conversion is needed: the bundle is the OWL
schema plus the current Turtle view. Import it with the Unity Ontology management API or
its bulk-ingestion API; the exact endpoints are on the Unity Catalog OSS branch and still
evolving, so this module stops at the bundle on purpose. Your .ttl stays the source of truth.
"""
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from ngont.config import ROOT
from ngont.release import file_or_sample


def bundle(out_dir: str | Path = ROOT / "out" / "unity-ontology", domain: str = "claims-operations") -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "schema" / "sop.owl.ttl", out / "schema.owl.ttl")
    (out / "facts.ttl").write_bytes(file_or_sample("ontology.ttl"))
    (out / "manifest.json").write_text(json.dumps({
        "domain": domain,
        "files": [{"path": "schema.owl.ttl", "format": "text/turtle", "role": "schema"},
                  {"path": "facts.ttl", "format": "text/turtle", "role": "instances"}],
        "created": datetime.now(timezone.utc).isoformat(),
        "source": "https://github.com/chandan84/ng-ont",
    }, indent=2))
    return out
