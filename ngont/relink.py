"""After any change: load the reviewed links again, drop those that no longer fit, check the whole view."""
from pyoxigraph import RdfFormat, serialize

from ngont import code_links, release, service_codes, validate
from ngont.align import rows_of
from ngont.store import mapping


class Invalid(ValueError):
    """The new view breaks the schema, so it is not published."""


def apply(store, trial: dict | None = None) -> list[dict]:
    """Returns the links that need review again. trial: file -> rows to use instead of the saved ones."""
    rows = lambda file: (trial or {}).get(file) or rows_of(mapping(file))
    release.set_mappings(store, rows("claims.sssom.tsv"))
    stale = code_links.apply(store, rows("code_links.sssom.tsv"))
    stale += service_codes.apply(store, rows("service_codes.tsv"))
    ok, report = validate.check_turtle(serialize(release.current_triples(store), format=RdfFormat.TURTLE))
    if not ok:
        raise Invalid(report)
    return stale
