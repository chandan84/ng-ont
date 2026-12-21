# ng-ont

Turns approved SOPs and database schemas into a reviewed, versioned ontology in Turtle.

- **Explorer:** `site/`, an interactive architecture map with walkthroughs, code and a glossary. Live at https://chandan84.github.io/ng-ont/ (GitHub Pages, deploy from branch `main`, root). After changing code, run `make site` and commit `site/files.js`; CI fails if you forget.
- **Architecture and design choices:** [docs/architecture.md](docs/architecture.md)

## Quick start

```bash
cp .env.example .env                 # DB, wiki, LLM gateway, service URLs
pip install -e ".[all]"
make test                            # LinkML -> OWL + SHACL, then pytest
make sample                          # builds release/ from the test fixtures
podman compose up -d                 # pipeline API, docling-serve + workers, Redis, Fuseki, n8n
```

## Outputs

| File | What it is |
|---|---|
| `release/ontology.ttl` | Current view in Turtle: each SOP's current version plus approved mappings |
| `release/ontology.trig` | Full history: one named graph per SOP version, plus a PROV-O registry graph |
| `schema/sop.owl.ttl`, `schema/sop.shacl.ttl` | Generated from `schema/sop.yaml` |
| `mappings/claims.sssom.tsv` | Approved SOP-term ↔ database-column mappings |

## Flow

```
approval webhook -> n8n -> POST /run      parse (docling-serve) -> extract (LangExtract + cache)
                                          -> align (OntoAligner) -> SHACL -> diff vs current graph
reviewer decision -> n8n -> POST /publish new named graph + PROV-O -> SHACL -> TriG + Turtle
                                          -> OpenLineage event -> Git tag -> Fuseki reload
nightly          -> n8n -> db_scan.sh -> POST /align
weekly (optional)-> make optimize (DSPy GEPA) -> PR -> CI eval gate
```

## Layout

```
schema/      LinkML source of truth; generated OWL + SHACL
ngont/       one module per stage (parse, extract, cache, graph, align, validate, release, lineage, optimize, api)
prompts/     versioned extraction prompt (GEPA writes here)
scripts/     nightly database scan (SchemaCrawler + Ontop)
n8n/         dedupe node + flow description
agents/      MCP server (SDK 2.x) and rules export
queries/     saved SPARQL (auth steps, lineage, version history)
mappings/    approved SSSOM
release/     TriG + Turtle releases
tests/       pytest suite + fixtures
site/        architecture explorer (static, GitHub Pages)
tools/       sample release builder, file embedder for the explorer
```

Sample data uses placeholder table and column names. CARC codes are real.
