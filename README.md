# ng-ont

Turns approved SOPs, database schemas and source code into a reviewed, versioned ontology in Turtle.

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

## Source code as a source

Input is a concrete syntax tree (CST) as JSON, from any parser. The tree stays outside the ontology;
each method or function becomes one `CodeUnit` with its denial codes, columns, calls, lines and logic hash.

```bash
python scripts/dump_cst.py --repo um-edits --commit "$(git rev-parse --short HEAD)" --out trees src/**/*.java
curl -X POST localhost:8000/run-code -H 'content-type: application/json' \
  -d '{"trees": ["trees/..."], "source": "https://git.example/um-edits", "sha256": "..."}'
```

- Pass every parsed file of the repo at that commit. A file left out reads as removed code.
- Set your own denial functions in `mappings/code_profiles.json` (`denial_calls`). Add a profile per language.
- "implemented" means a reviewer approved the link. It does not prove the code is correct.
- Codes held in constants or variables and dynamic SQL are not read yet; neither are stand-alone SQL files.

## Outputs

| File | What it is |
|---|---|
| `release/ontology.ttl` | Current view in Turtle: each SOP's current version plus approved mappings |
| `release/ontology.trig` | Full history: one named graph per SOP version, plus a PROV-O registry graph |
| `schema/sop.owl.ttl`, `schema/sop.shacl.ttl` | Generated from `schema/sop.yaml` |
| `mappings/claims.sssom.tsv` | Approved SOP-term ↔ database-column mappings |
| `mappings/code_links.sssom.tsv` | Approved links from code to the SOP step it implements |

## Flow

```
approval webhook -> n8n -> POST /run      parse (docling-serve) -> extract (LangExtract + cache)
                                          -> align (OntoAligner) -> SHACL -> diff vs current graph
reviewer decision -> n8n -> POST /publish new named graph + PROV-O -> SHACL -> TriG + Turtle
                                          -> OpenLineage event -> save_release.sh (Git commit + push) -> Fuseki reload
merge to main    -> n8n -> POST /run-code CST (JSON) -> CodeUnit facts (no LLM) -> SHACL -> diff + proposed SOP links
                                          -> same review and /publish as SOPs
nightly          -> n8n -> db_scan.sh -> POST /align
weekly (optional)-> make optimize (DSPy GEPA) -> PR -> CI eval gate
```

## Layout

```
schema/      LinkML source of truth; generated OWL + SHACL
ngont/       one module per stage (parse, code_tree, code_links, extract, cache, graph, align, validate, release, lineage, optimize, api)
prompts/     versioned extraction prompt (GEPA writes here)
scripts/     nightly database scan (SchemaCrawler + Ontop); dump_cst.py (tree-sitter -> JSON trees)
samples/     sample Java and Python code with their syntax trees
n8n/         dedupe node + flow description
agents/      MCP server (SDK 2.x) and rules export
queries/     saved SPARQL (auth steps, lineage, version history, policy vs code gaps, code impact, code search)
mappings/    approved SSSOM links; language profiles for code
release/     TriG + Turtle releases
tests/       pytest suite + fixtures
site/        architecture explorer (static, GitHub Pages)
tools/       sample release builder, file embedder for the explorer
```

Sample data uses placeholder table and column names. CARC codes are real.

## License

MIT. See [LICENSE](LICENSE). The tools it uses keep their own licenses.
