"""SHACL gate. Shapes are generated from the LinkML schema (make schema)."""
from functools import lru_cache
from pathlib import Path

from ngont.config import ROOT


@lru_cache(maxsize=1)
def _shapes():
    from rdflib import Graph

    shacl = ROOT / "schema" / "sop.shacl.ttl"
    if not shacl.exists():                               # generate on the fly in dev/tests
        from linkml.generators.shaclgen import ShaclGenerator
        shacl.write_text(ShaclGenerator(str(ROOT / "schema" / "sop.yaml")).serialize())
    return Graph().parse(shacl)


def check_turtle(turtle: str | bytes) -> tuple[bool, str]:
    from pyshacl import validate
    from rdflib import Graph

    data = Graph().parse(data=turtle, format="turtle")
    conforms, _graph, text = validate(data, shacl_graph=_shapes(), inference="none")
    return conforms, text


def check_quads(quads) -> tuple[bool, str]:
    """Validate the triples of a named graph (graph name is ignored for SHACL)."""
    from pyoxigraph import RdfFormat, Triple, serialize

    ttl = serialize([Triple(q.subject, q.predicate, q.object) for q in quads], format=RdfFormat.TURTLE)
    return check_turtle(ttl)


def check_file(path: str | Path) -> tuple[bool, str]:
    return check_turtle(Path(path).read_bytes())
