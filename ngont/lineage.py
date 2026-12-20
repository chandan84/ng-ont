"""Emit approved SOP-term <-> column mappings as OpenLineage column-lineage events.

Any OpenLineage backend (Marquez, DataHub, cloud catalogs) can then show which database
columns each SOP term depends on, next to your existing pipeline lineage.
"""
import uuid
from datetime import datetime, timezone

from openlineage.client.event_v2 import InputDataset, Job, OutputDataset, Run, RunEvent, RunState
from openlineage.client.facet_v2 import column_lineage_dataset as cl

from ngont.config import settings

PRODUCER = "https://github.com/chandan84/ng-ont"


def _split(column_iri: str) -> tuple[str, str, str]:
    """db:UM_AUTH.AUTH_ID or https://payer.example/db/oracle/UM_AUTH.AUTH_ID -> (namespace, table, column)."""
    local = column_iri.split("/db/", 1)[-1].replace("db:", "")
    engine, _, rest = local.rpartition("/")
    table, _, column = rest.rpartition(".")
    return f"{engine or 'db'}://claims", table, column


def mapping_event(rows: list[dict], release_tag: str) -> RunEvent:
    fields: dict[str, cl.Fields] = {}
    inputs: dict[tuple[str, str], InputDataset] = {}
    for r in rows:
        ns, table, column = _split(r["object_id"])
        term = r["subject_id"].replace("sop:", "")
        fields.setdefault(term, cl.Fields(inputFields=[], transformationDescription="SKOS mapping, human-approved",
                                          transformationType="IDENTITY"))
        fields[term].inputFields.append(cl.InputField(namespace=ns, name=table, field=column))
        inputs.setdefault((ns, table), InputDataset(namespace=ns, name=table))

    output = OutputDataset(
        namespace="ontology://ng-ont", name="sop",
        facets={"columnLineage": cl.ColumnLineageDatasetFacet(fields=fields)},
    )
    return RunEvent(
        eventType=RunState.COMPLETE,
        eventTime=datetime.now(timezone.utc).isoformat(),
        run=Run(runId=str(uuid.uuid4())),
        job=Job(namespace="ng-ont", name=f"publish-mappings/{release_tag}"),
        producer=PRODUCER,
        inputs=list(inputs.values()),
        outputs=[output],
    )


def emit(event: RunEvent) -> None:
    from openlineage.client import OpenLineageClient

    if not settings.openlineage_url:
        return                                         # lineage backend optional
    OpenLineageClient(url=settings.openlineage_url).emit(event)
