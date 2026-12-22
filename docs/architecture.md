# ng-ont architecture

Approved SOPs (PDF, DOCX, PPTX, XLSX/CSV, wiki) and database schemas (Oracle, DB2, Postgres,
SQL Server, MySQL) and source code (syntax trees) go in. A reviewed, versioned ontology comes out:

- `release/ontology.trig` is the full history: one named graph per SOP version, plus a registry graph of PROV-O provenance.
- `release/ontology.ttl` is the current view in Turtle: the union of each SOP's current version and the approved mappings.

## Is this the best it can be for now?

The core from v1 stays: schema first (LinkML), grounded extraction (LangExtract), a SHACL gate,
human review in your workflow, and Git releases. That is still the right shape. Around it sit four layers:

1. **Versioning and provenance.** Each SOP version is its own named graph. A registry graph records the source hash, time, model and prompt version.
2. **Speed.** pyoxigraph (Rust) does merges and serialization. docling-serve runs with queue workers. A content-addressed cache skips unchanged sections, and provider batch mode handles backfills.
3. **Self-improvement.** DSPy GEPA tunes the extraction prompt against the gold set. OntoAligner matches SOP terms to database columns.
4. **Interop.** OpenLineage column-lineage events, an optional Unity Ontology export bundle, and the MCP Python SDK 2.x.

The watch list waits on standards that are not final yet.

## Flow

```mermaid
flowchart LR
  subgraph Build
    A[Approval workflow] --> N[n8n]
    N --> D[docling-serve + RQ workers]
    N --> T[Template table reader]
    CR[Code repos] --> N
    N --> CT[Syntax trees, CST] --> CL[Code lifter]
    N --> S[SchemaCrawler] --> O[Ontop]
    D --> X[LangExtract]
    L[LinkML schema] --> X
    C[(Extraction cache)] --> X
    G[GEPA optimizer] --> X
    X --> AL[OntoAligner]
    O --> AL
  end
  subgraph Govern
    X --> SH[SHACL]
    AL --> SH
    T --> SH
    CL --> SH
    SH --> E[Eval gate] --> DR[Named-graph diff] --> R[Reviewers]
    R --> REL[(Release store: named graphs + PROV-O)]
    R -. rejections .-> G
    REL --> GIT[Git + CI] --> F[Fuseki]
    REL --> OL[OpenLineage]
    GIT --> U[Unity Ontology bundle]
    GIT --> PC[Policy vs code] --> AG
    F --> AG[Claims agents via MCP]
  end
```

## Design choices

Order is the suggested implementation order. All "adopted" items are implemented in this repo.

| # | Upgrade | Area | What changed | Impact | Effort | Status | Sources |
|---|---|---|---|---|---|---|---|
| 1 | Named graph per SOP version + PROV-O | Provenance | Each version is its own graph; a registry graph records source hash, time, model, prompt and status. TriG holds the history; Turtle is the current view. | High | Low | Adopted | [RDF 1.2 TriG](https://www.w3.org/TR/rdf12-trig/) |
| 2 | Content-addressed fact IRIs | Provenance | The same fact keeps the same IRI across versions, so diffs are exact and links survive re-extraction. | High | Low | Adopted | — |
| 3 | pyoxigraph for merge, diff, serialization | Performance | A Rust store runs in-process instead of pure-Python rdflib in the hot path. rdflib remains only for pySHACL. | Medium | Low | Adopted | [Oxigraph](https://github.com/oxigraph/oxigraph) |
| 4 | Content-addressed LLM cache | Performance | Key = section + prompt version + model + schema hash. Re-runs cost nothing, and a change invalidates exactly what it affects. | High | Low | Adopted | — |
| 5 | docling-serve with RQ workers + Granite Docling V2 | Performance | The API and the conversion workers scale independently; compact VLMs handle scans. | High | Medium | Adopted | [docling-serve deployment](https://docling-project.github.io/docling/usage/api_server/deployment/), [Granite Docling V2](https://www.marktechpost.com/2026/12/02/ibm-granite-docling-v2-doclang-document-conversion/) |
| 6 | Provider batch mode for backfills | Performance | Batch settings pass through `LX_MODEL_PARAMS`. | Medium | Low | Adopted | [LangExtract](https://github.com/google/langextract) |
| 7 | DSPy GEPA prompt optimization | Quality | Evolves the extraction instructions from gold-set feedback; ships through a pull request and the eval gate. | High | Medium | Adopted | [GEPA paper](https://arxiv.org/abs/2507.19457), [dspy.GEPA](https://dspy.ai/tutorials/gepa_ai_program/) |
| 8 | OntoAligner for term ↔ column matching | Quality | A maintained alignment toolkit with SSSOM output; rapidfuzz + LLM fallback. | Medium | Medium | Adopted | [OntoAligner](https://pypi.org/project/ontoaligner/) |
| 9 | OpenLineage column-lineage events | Interop | Mappings appear as column lineage in any OpenLineage backend. | Medium | Low | Adopted | [OpenLineage](https://github.com/OpenLineage/OpenLineage) |
| 10 | Unity Ontology export bundle | Interop | Unity Ontology (Unity Catalog OSS) imports RDF/OWL; the bundle keeps that option open without lock-in. | Medium | Low | Adopted | [Databricks announcement](https://databricks.com/blog/introducing-unity-ontology-open-governed-context-layer-enterprise-ai) |
| 11 | MCP Python SDK 2.x | Interop | `FastMCP` was renamed `MCPServer` in SDK 2.x; the agent server uses the new API. | Low | Low | Adopted | — |
| 12 | CST as input, small facts in the ontology | Code | The CST keeps comments and positions for evidence. One `CodeUnit` per method enters the graph; the tree does not. | High | Medium | Adopted | [tree-sitter](https://github.com/tree-sitter/tree-sitter) |
| 13 | SQLGlot for SQL inside code | Code | Embedded SQL is parsed to an AST to find the columns each method uses. | High | Low | Adopted | [SQLGlot](https://github.com/tobymao/sqlglot) |
| 14 | Reviewed SOP-to-code links with a logic hash | Code | A comment or layout edit keeps the link; a logic or SOP change sends it back to review. | High | Low | Adopted | — |
| 15 | One publisher at a time, whole-file swaps | Performance | A file lock stops parallel approvals from overwriting each other on one host. | Medium | Low | Adopted | — |
| 16 | RDF 1.2 triple terms for per-fact confidence | Watch | Statements about statements without reification. Adopt when RDF 1.2 is final. | Medium | Medium | Watch | [W3C CR call](https://www.w3.org/news/2026/w3c-invites-implementations-of-rdf-1-2-concepts-and-abstract-data-model-and-rdf-1-2-semantics) |
| 17 | SHACL 1.2 Rules for derived facts | Watch | Declarative inference. Still a Working Draft. | Medium | Medium | Watch | [SHACL 1.2 Rules](https://www.w3.org/TR/shacl12-rules/) |
| 18 | QLever if the graph reaches billions of triples | Watch | Fastest open engine on Wikidata-scale benchmarks; not needed at 10,000 SOPs. | Low | Medium | Watch | [Wikidata engine benchmark](https://ceur-ws.org/Vol-4108/paper3.pdf) |

## Where the data lives

| Data | Stored in | If lost |
|---|---|---|
| Approved facts, all versions | Git: `release/ontology.trig`, `.ttl` | Restore from Git |
| Column and code links | Git: `mappings/*.tsv` | Restore from Git |
| Query copy | Fuseki, or pyoxigraph in memory | Reload the Turtle file |
| Drafts | `drafts/` | Run the stage again |
| Reviewer rejections | `drafts/*.rejected.json` | Gone: back up |
| n8n workflows and history | n8n volume (SQLite by default) | Gone: back up |
| LLM results | `.cache/` | Pay to extract again |
| Syntax trees | files or object storage, per commit | Parse the commit again |
| Conversion jobs | Valkey queue | Send again |

| Database | Verdict | Add it when |
|---|---|---|
| Valkey | In use, as the job queue | Already in `docker-compose.yml` |
| Postgres | Next | A second API host, or n8n queue mode |
| DuckDB | Optional | Analysis over thousands of tree files |
| Neo4j | No | Heavy graph algorithms; export to it, never write to it |

## How quality is checked

| Check | Where | Pass condition |
|---|---|---|
| Unit tests (graphs, versions, diff, SHACL, cache, drift, SSSOM, OpenLineage, code trees, code links, parallel publish) | `tests/`, CI on every push | all pass |
| SHACL on drafts and on the merged current view | `/run`, `/publish`, `make validate` | conforms |
| Gold-set precision | `make eval`, CI on PRs touching prompts, schema or extraction | ≥ 0.90 |
| Reviewer accept rate, edits per item | your workflow | rising, falling |
| Grounding | `extract.py` drops facts without a character range | 100% of facts carry `source_span` |

## Decisions

- **Turtle stays the deliverable.** TriG is added for history; `ontology.ttl` is unchanged in shape.
- **Fuseki stays the query server.** Oxigraph documents that its SPARQL evaluation is not yet optimized, so it is used here for in-process work and Fuseki serves queries.
- **n8n stays the trigger.** Heavy work runs in the pipeline API and docling-serve workers, so n8n only orchestrates.
- **No Databricks dependency.** The Unity Ontology bundle is optional output.
