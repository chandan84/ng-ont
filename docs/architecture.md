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

## Control plane

`ngont/control/` adds people and rules around the same core. Every source becomes a **change**: a draft with a hash. Reviewers approve that hash, so an edit
cancels earlier approvals. Publishing still goes through `ngont/release.py`, with its schema gate and compare-and-swap pointer. The app database holds users, changes,
reviews and the audit chain. The bucket holds what is live, so the rules survive the loss of the database, and a copy of each audit hash lies outside it.
Chat reads the live release only. The server checks that each cited rule was really looked up, and drops the answer otherwise.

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
| 15 | One shared bucket, servers that keep nothing | Storage | Any number of servers run at once. S3 conditional writes stop parallel publishes from losing work. | High | Medium | Adopted | [S3 conditional writes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html) |
| 16 | Procedure codes linked to SOP steps | Quality | A claim's CPT code finds the rule through reviewed links; no link goes to a person. | High | Low | Adopted | — |
| 17 | Approver stored with every version | Provenance | Publishing without a named approver is refused. | High | Low | Adopted | — |
| 18 | RDF 1.2 triple terms for per-fact confidence | Watch | Statements about statements without reification. Adopt when RDF 1.2 is final. | Medium | Medium | Watch | [W3C CR call](https://www.w3.org/news/2026/w3c-invites-implementations-of-rdf-1-2-concepts-and-abstract-data-model-and-rdf-1-2-semantics) |
| 19 | SHACL 1.2 Rules for derived facts | Watch | Declarative inference. Still a Working Draft. | Medium | Medium | Watch | [SHACL 1.2 Rules](https://www.w3.org/TR/shacl12-rules/) |
| 20 | QLever if the graph reaches billions of triples | Watch | Fastest open engine on Wikidata-scale benchmarks; not needed at 10,000 SOPs. | Low | Medium | Watch | [Wikidata engine benchmark](https://ceur-ws.org/Vol-4108/paper3.pdf) |

## Where the files are stored

Every working file sits in one shared store, set by `NGONT_STORE`: a bucket (`s3://bucket/prefix`) or, for a
single server, a local folder. Servers keep nothing of their own, so two or more can run at the same time.

| What | Kept in | Where | Written by | If lost |
|---|---|---|---|---|
| Approved facts | Shared bucket | `release/current.json and release/<id>/` | /publish, after a named person approves | Turn on bucket versioning. There is also a copy in Git |
| Waiting for review | Shared bucket | `drafts/SOP-PA-003-v3.trig` | /run, /run-code and /align | Run the step again |
| Reviewer decisions | Shared bucket | `decisions/SOP-PA-003-v3.json` | /publish | Turn on bucket versioning. These cannot be rebuilt |
| Approved links | Shared bucket | `mappings/` | People, through a pull request in Git, then copied up with one command | Copy them up from Git again |
| Saved LLM answers | Shared bucket | `cache/extract/3f/3f9a….json` | The extract step | Nothing is lost, but the LLM is paid again |
| Incoming material | Shared bucket | `inbox/, trees/, snapshots/` | wiki.py, dump_cst.py and db_scan.sh | Fetch, parse or scan again |
| Code and design files | Git | `github.com/chandan84/ng-ont` | You | It is Git: every clone is a full copy |
| Copy of the approved facts | Git | `RELEASES_GIT_URL` | The saver service, on one server | The saver writes it again |
| Secrets | Secrets manager | `AWS Secrets Manager, Vault or similar; .env in development only` | You | Your secrets manager's own backup |
| Your documents | Its own system | `For example s3://sops/approved/SOP-PA-003_v3.pdf` | Your document system | Your document system's own backup |
| Workflows | Its own system | `n8n's own database` | n8n | Gone unless backed up |
| Throwaway copies | Throwaway | `Inside each server` | Each server, for itself | Nothing to do. It refills when the server starts |

**How two servers publish at once.** A publish writes a new, complete release folder. It then switches
`release/current.json`, but only if that file is unchanged since it was read (S3 `If-Match`). If another server
switched it first, the publish is redone on top of the new release. An older version never replaces a newer one.

| When | What happens |
|---|---|
| A server dies | The load balancer uses the others. Work already saved continues on any server. n8n sends an unfinished job again. |
| Two people publish at the same moment | One goes first. The other is redone on top of it. Tested with ten at once: none lost. |
| Someone publishes an old version late | It is refused. A newer version is never replaced by an older one. |
| The bucket cannot be reached | Servers report unhealthy and stop. Agents give an error, never an old or sample rule. |
| n8n stops | Agents keep answering. New SOPs wait until n8n is back. |
| The whole region is lost | Not covered by default. Copy the bucket to a second region and switch over by hand. |

### Which product to use for the bucket

| Product | When | Status here |
|---|---|---|
| Amazon S3 | You are on AWS | Recommended. [Conditional writes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html) are documented; not yet run from this repo |
| [SeaweedFS](https://github.com/seaweedfs/seaweedfs) (Apache-2.0) | Your own data center; run it on several machines | Store tests pass, versioning on and off |
| [RustFS](https://github.com/rustfs/rustfs) (Apache-2.0) | Your own data center; a younger project | Store tests pass, versioning on and off |
| MinIO community edition | Avoid | [Public repo archived in April 2026](https://itsfoss.com/news/minio-moves-away-from-open-source/) |
| Azure Blob, Google Cloud Storage | Not yet | Needs a small adapter in `ngont/store.py` |

For any other S3-compatible product, run `tests/test_store.py` against it first.

### Running several servers

1. Create one private bucket with encryption, versioning and public access blocked. Expire old `release/<id>/`
   folders after 90 days if you like: the full history is inside every `ontology.trig`.
2. Give the servers an IAM role that can read, write and list that bucket only.
3. On each server: `NGONT_STORE=s3://your-bucket/ng-ont` in `.env`, then `podman compose up -d`.
4. Put a load balancer in front, with `/healthz` as the health check.
5. On one server only: `podman compose --profile saver up -d`, and schedule `scripts/db_scan.sh`.
6. n8n can stay on one server. If it stops, agents keep answering and new SOPs wait. To remove that limit,
   move n8n to Postgres and queue mode; two main n8n servers need its Enterprise plan.

The store must support S3 conditional writes. See the table above.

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
