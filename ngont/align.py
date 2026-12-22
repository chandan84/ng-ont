"""SOP term <-> database column alignment, written as SSSOM for review.

Default: OntoAligner (retrieval + LLM ontology matching) between the SOP ontology and the
Ontop-generated database ontology. Fallback (no GPU / not installed): rapidfuzz shortlist +
one LLM judgement per term through the aggregator. Both produce the same SSSOM rows.
"""
import csv
import io
import json
import logging
from pathlib import Path

from ngont.claude import NoAnswer

log = logging.getLogger("ngont")

SSSOM_HEADER = """# curie_map:
#   sop: https://payer.example/sop/
#   db: https://payer.example/db/
#   skos: http://www.w3.org/2004/02/skos/core#
#   semapv: https://w3id.org/semapv/vocab/
# mapping_set_id: https://payer.example/mappings/claims.sssom.tsv
# license: https://payer.example/internal-use
"""
COLUMNS = ["subject_id", "predicate_id", "object_id", "mapping_justification", "confidence", "reviewer_label"]


def align_ontologies(sop_owl: str, db_owl: str, out_tsv: str) -> str:
    """OntoAligner path. Class names follow the OntoAligner 1.9 docs; check them against your installed version."""
    import ontoaligner
    from ontoaligner.ontology import GenericOMDataset
    from ontoaligner.utils import sssom_pydantic

    task = GenericOMDataset()
    dataset = task.collect(source_ontology_path=sop_owl, target_ontology_path=db_owl,
                           reference_matching_path=None)
    encoder = ontoaligner.encoder.ConceptParentLightweightEncoder()
    aligner = ontoaligner.aligner.SimpleFuzzySMLightweight(fuzzy_sm_threshold=0.5)
    matchings = aligner.generate(input_data=encoder(source=dataset["source"], target=dataset["target"]))
    sssom_pydantic.sssom_alignment_generator(matchings, out_tsv)
    return out_tsv


def shortlist(term: str, columns: dict[str, str], k: int = 8) -> list[tuple[str, str, float]]:
    """columns: IRI -> 'TABLE.COLUMN: comment'. Returns (iri, label, score 0..1)."""
    from rapidfuzz import fuzz, process

    hits = process.extract(term, columns, scorer=fuzz.token_set_ratio, limit=k)
    return [(iri, label, score / 100) for label, score, iri in hits]


def judge(term: str, candidates: list[tuple[str, str, float]]) -> dict:
    from ngont import claude
    from ngont.config import settings
    from ngont.llm import ask

    options = "\n".join(f"- {iri}: {label}" for iri, label, _ in candidates)
    question = f"SOP term: {term}\nCandidate columns:\n{options}\n"
    if settings.link_model.startswith("claude-"):          # the schema allows only the listed columns
        S = {"type": "string"}
        return claude.structured(question + "Which column holds this term? Use null and none when no column fits.", claude.obj(
            column={"anyOf": [{**S, "enum": [iri for iri, _, _ in candidates]}, {"type": "null"}]},
            predicate={**S, "enum": ["exactMatch", "closeMatch", "none"]}, confidence={"type": "number"}),
            model=settings.link_model, purpose="align", max_tokens=4000)
    reply = ask(
        question +
        'Answer as JSON: {"column": "<iri or null>", "predicate": "exactMatch|closeMatch|none", "confidence": 0.0}',
        json_mode=True,
    )
    return json.loads(reply)


def align_terms(terms: list[str], columns: dict[str, str], use_llm: bool = True, min_conf: float = 0.7) -> list[dict]:
    rows = []
    for term in sorted({" ".join(t.lower().split()): t for t in sorted(terms)}.values()):      # one spelling of each term
        cands = shortlist(term, columns)
        if not cands:
            continue
        if use_llm:
            try:
                m = judge(term, cands)
                fits = (m["predicate"] in ("exactMatch", "closeMatch") and float(m["confidence"]) >= min_conf
                        and m["column"] in {iri for iri, _, _ in cands})
            except (ValueError, KeyError, TypeError, NoAnswer) as e:      # one unusable reply must not lose the other terms
                log.warning("no usable answer for the term %r: %s", term, type(e).__name__)
                continue
            if not fits:
                continue
            obj, pred, conf, how = m["column"], m["predicate"], m["confidence"], "semapv:LexicalMatching"
        else:
            obj, _label, conf = cands[0]
            if conf < min_conf:
                continue
            pred, how = "closeMatch", "semapv:LexicalMatching"
        rows.append({
            "subject_id": "sop:" + "".join(w.capitalize() for w in term.split()),
            "predicate_id": f"skos:{pred}", "object_id": obj,
            "mapping_justification": how, "confidence": round(float(conf), 2), "reviewer_label": "",
        })
    return rows


def to_tsv(rows: list[dict], fields: list[str], header: str = "") -> str:
    f = io.StringIO()
    f.write(header)
    w = csv.DictWriter(f, fieldnames=fields, delimiter="\t", lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return f.getvalue()


def write_sssom(rows: list[dict], path: str | Path) -> None:
    Path(path).write_text(to_tsv(rows, COLUMNS, SSSOM_HEADER))


def rows_of(text: str) -> list[dict]:
    """Rows of a TSV file with # comment lines."""
    return list(csv.DictReader([l for l in text.splitlines() if l and not l.startswith("#")], delimiter="\t"))


def read_sssom(path: str | Path) -> list[dict]:
    return rows_of(Path(path).read_text())
