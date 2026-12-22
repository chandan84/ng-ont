"""Build the sample release in release/: SOP-PA-003 v2 then v3, plus the sample code at one commit."""
import json
from datetime import datetime, timezone
from pathlib import Path

from ngont import code_links, code_tree, graph, release, service_codes, validate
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
        release.publish(store, "SOP-PA-003", v, graph.facts_to_quads(facts, "SOP-PA-003", v), prov,
                        approved_by="um-policy", when=datetime(2026, 12, day, 15, 0, tzinfo=timezone.utc))
    for v, when in (("6", datetime(2023, 12, 11, 9, 0, tzinfo=timezone.utc)), ("7", datetime(2026, 1, 9, 9, 0, tzinfo=timezone.utc))):
        facts = json.loads((FIX / f"filing_v{v}.json").read_text())
        prov = graph.provenance_quads("WIKI-884213", v, source=f"inbox/884213_v{v}.html", sha256=f"sample-wiki-v{v}",
                                      model="gemini-2.5-flash", prompt="v2-seed", when=when)
        release.publish(store, "WIKI-884213", v, graph.facts_to_quads(facts, "WIKI-884213", v), prov,
                        approved_by="claims-policy", when=when)
    release.set_mappings(store, read_sssom(ROOT / "mappings" / "claims.sssom.tsv"))
    code = code_tree.load(sorted((ROOT / "samples" / "code" / "trees").glob("*.cst.json")))
    release.publish(store, code["doc_id"], code["version"], code_tree.quads(code),
                    graph.provenance_quads(code["doc_id"], code["version"], source="https://git.example/um-edits",
                                           sha256="sample-code", model="none (deterministic)",
                                           prompt=f"code_profiles@{code['profile']}",
                                           when=datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc)),
                    approved_by="um-edits-maintainer", when=datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc))
    stale = code_links.apply(store, read_sssom(ROOT / "mappings" / "code_links.sssom.tsv"))
    stale += service_codes.apply(store, read_sssom(ROOT / "mappings" / "service_codes.tsv"))
    assert not stale, stale
    ok, report = validate.check_turtle(serialize(release.current_triples(store), format=RdfFormat.TURTLE))
    assert ok, report
    print(release.write(store, ROOT / "release"))


if __name__ == "__main__":
    main()
