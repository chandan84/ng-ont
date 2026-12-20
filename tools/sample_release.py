"""Build the sample release in release/ from the test fixtures (v2 then v3 of SOP-PA-003)."""
import json
from datetime import datetime, timezone
from pathlib import Path

from ngont import graph, release, validate
from ngont.align import read_sssom
from pyoxigraph import RdfFormat, serialize

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures"


def main() -> None:
    store = release.open_store(Path("/nonexistent"))           # start empty
    for v, day in (("2", 3), ("3", 20)):
        facts = json.loads((FIX / f"facts_v{v}.json").read_text())
        prov = graph.provenance_quads("SOP-PA-003", v, source=f"s3://sops/approved/SOP-PA-003_v{v}.pdf",
                                      sha256=f"sample-v{v}", model="gemini-2.5-flash", prompt="v1-seed",
                                      when=datetime(2026, 12, day, 9, 0, tzinfo=timezone.utc))
        release.publish(store, "SOP-PA-003", v, graph.facts_to_quads(facts, "SOP-PA-003", v), prov)
    release.set_mappings(store, read_sssom(ROOT / "mappings" / "claims.sssom.tsv"))
    ok, report = validate.check_turtle(serialize(release.current_triples(store), format=RdfFormat.TURTLE))
    assert ok, report
    print(release.write(store, ROOT / "release"))


if __name__ == "__main__":
    main()
