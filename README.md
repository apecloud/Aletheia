# Aletheia

> A review-gated ontology, graph, and reasoning workspace for legacy data.

Aletheia turns relational datasets into tenant-scoped ontology artifacts, proposed
graph facts, and reviewable reasoning findings. The product loop is:

1. import or connect data
2. extract ontology candidates and graph facts
3. enrich with controlled web/search evidence
4. reason over approved/proposed graph context
5. route ontology, graph, and finding proposals through human review gates

The current demo has three main tenants:

- `default`: Northwind example data
- `creditcardfraud`: fraud discovery and finding approval workflow
- `maritime-risk`: chokepoint, country dependency, enrichment, and multi-hop graph reasoning

Northwind is example/import/bootstrap data only. It is not a runtime fallback:
if a tenant has no imported data and no reviewed `SchemaGraphModelingAgent`
projection, the server and UI should show an empty/degraded state instead of
injecting Employee/Order demo objects.

## What Is In This Repo

| Path | Purpose |
| --- | --- |
| `config/` | Tenant configuration examples |
| `datasets/` | Local sample datasets used by demos and smoke tests |
| `domain_packs/` | Declarative domain schemas, actions, competency questions, pinned snapshots, and review notes |
| `docker/` | Local MySQL, PostGIS, and Nebula Graph compose stack |
| `docs/` | Business context documents consumed by agents |
| `evals/` | Ontology evaluation helpers |
| `reports/` | Generated implementation and validation reports, bucketed under `tasks/task-<NNN>-<NNN>/` by task number, with non-task-numbered artifacts under `misc/` |
| `scripts/` | Dataset import, bootstrap, and pipeline runner scripts |
| `tests/` | Unit and integration-style regression tests |
| `web/app/` | Frontend app for Workspace, Ontology, Graph, Reasoning, and Settings |
| `aletheia/` | Package: core, ontology, graph_store, llms, enrichment, modeling, ingest, reasoning, interfaces (api/cli) |
| `aletheia/interfaces/api/server.py` | Local API server and metadata/review backend |
| `aletheia/interfaces/cli/` | CLI inspection tools: `query_artifacts.py`, `query_graph.py`, `query_metadata.py`, `review_workbench.py` |

## Core Concepts

| Concept | Meaning |
| --- | --- |
| Tenant | Isolated namespace, metadata DB routing, source DB routing, and graph space |
| Ontology artifact | Object/link/action/property candidate or approved ontology element |
| Proposed graph element | Draft graph node, edge, or graph-level finding with provenance |
| Finding | Reviewable reasoning conclusion with evidence and action context |
| Work Queue | Workspace tab for human review of ontology, graph, and finding proposals |
| Agent | Workspace tab for automatic enrichment and reasoning agent settings/history |
| Review gate | The owning approval API for ontology, graph proposals, or findings |

Important boundary: automatic agents may create draft/proposed objects, but they
do not bypass review gates. Canonical ontology writes, formal graph writes, and
finding approvals remain separately controlled.

## Zero-To-Local Workspace

Use this path first on a new machine. It starts with a clean Python
environment, installs dependencies, starts local databases, bootstraps metadata,
runs the server, opens the browser UI, and then runs the deterministic test
suite.

### 1. Create a clean Python environment

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
```

If `python3.11` is not available, use any Python 3.11+ interpreter:

```bash
python3 --version
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
```

Python 3.9 is not supported because the codebase uses modern type syntax such as
`A | B`.

### 2. Install Python dependencies

```bash
python -m pip install -r requirements.txt
```

`requirements.txt` is the default install set. The legacy split files remain
only for old agent-specific runners:

| File | Current use |
| --- | --- |
| `requirements.txt` | Default local workspace, server, agents, tests, and demos |
| `requirements_metadata.txt` | Legacy metadata scraper subset |
| `requirements_profiler.txt` | Legacy data profiler/object modeling subset |
| `requirements_scraper.txt` | Legacy source scraper subset |
| `requirements_hf_scraper.txt` | Hugging Face dataset scraper experiment |

Prefer `requirements.txt` unless you are deliberately running one of the old
standalone scripts.

### 3. Start local databases

```bash
docker compose -f docker/docker-compose.yml up -d
```

This starts:

- MySQL 8.0 on `127.0.0.1:3306`
- PostGIS 15 on `127.0.0.1:5432`
- Nebula Graph 3.6 on `127.0.0.1:9669`

If Docker is not available, you can still run the fast unit tests below, but the
browser workspace and bootstrap scripts need a reachable metadata/source
database.

### 4. Configure optional LLM access

LLM-backed modeling and reasoning scripts use LiteLLM. Set one API key before
running those scripts:

```bash
export GEMINI_API_KEY="your-key"
# or
export OPENAI_API_KEY="your-key"
```

The deterministic tests, server startup, and most review UI smoke tests do not
require an API key.

### 5. Bootstrap demo metadata

```bash
python scripts/bootstrap_demo_environment.py
```

The bootstrap creates metadata/review tables, registers demo tenants, and seeds
repeatable ontology artifacts for the local review server.

### 6. Start the server

Run this in a separate terminal and keep it running while you use the browser UI:

```bash
python -m aletheia.interfaces.api.server --host 127.0.0.1 --port 8772 --ensure-schema
```

Open <http://127.0.0.1:8772>.

The legacy launcher still works for old scripts:

```bash
python -m aletheia.interfaces.cli.review_workbench --host 127.0.0.1 --port 8772 --ensure-schema
```

Useful direct links:

- Workspace: <http://127.0.0.1:8772/?screen=workbench&tenant=maritime-risk>
- Workspace Work Queue: <http://127.0.0.1:8772/?screen=workbench&tenant=maritime-risk&workspace_tab=workqueue>
- Workspace Agent settings/history: <http://127.0.0.1:8772/?screen=workbench&tenant=maritime-risk&workspace_tab=agents>
- Ontology: <http://127.0.0.1:8772/?screen=ontology&tenant=maritime-risk>
- Graph: <http://127.0.0.1:8772/?screen=graph&tenant=maritime-risk>
- Proposed graph review: <http://127.0.0.1:8772/?screen=graph&tenant=maritime-risk&graph_tab=proposed>
- Reasoning: <http://127.0.0.1:8772/?screen=reasoning&tenant=maritime-risk>
- Settings: <http://127.0.0.1:8772/?screen=settings&tenant=maritime-risk>

### 7. Run backend validation

```bash
python -m py_compile aletheia/interfaces/cli/review_workbench.py aletheia/interfaces/api/server.py aletheia/enrichment/iterative_enrichment.py aletheia/core/text_cleaning.py
python -m unittest \
  tests/test_ontology_eval.py \
  tests/test_web_enrichment.py \
  tests/test_iterative_graph_enrichment.py \
  tests/test_continuous_enrichment_frontier.py \
  tests/test_reasoning_deep_graph.py \
  tests/test_schema_graph_modeling_agent.py \
  tests/test_us_iran_war_import.py
```

### Domain packs and GitHub action competency questions

Domain-specific sources, schemas, actions, business questions, and pinned snapshots are declared in `domain_packs/`. Each pack has a `pack.json` manifest and is validated as one unit. KubeBlocks GitHub is the first migrated pack; fraud-ecommerce is the first generic table-snapshot pack.

```bash
python -m aletheia.domain_pack list
python -m aletheia.domain_pack validate kubeblocks-github
```

The API exposes the tenant-scoped catalog at `/api/domain-packs`, details at `/api/domain-packs/{pack_id}`, and read-only action trials at `/api/domain-packs/{pack_id}/actions/{action_name}/trial`. Pack details include declared actions and pinned competency questions. GitHub trials still require an approved canonical edge artifact; table trials require a validated runtime edge mapping. The ontology page renders a read-only business-question trial when the tenant has a table-snapshot pack.

Run the read-only baseline from the repository root using the project Python environment.

```bash
python -m evals.github_action_replay
python -m evals.github_action_replay --json
python -m evals.github_action_replay --candidate domain_packs/kubeblocks-github/proposals/require_closing_issue.json --json
python -m evals.github_action_replay --schema-candidate domain_packs/kubeblocks-github/proposals/rename_closes_to_resolves.json --json
python -m evals.github_action_replay --schema-candidate domain_packs/kubeblocks-github/proposals/change_closes_signature.json --json
python -m evals.fraud_action_replay
```

The GitHub cases compare the action declared by the pack, the neighbors produced by the importer in memory, and the snapshot verdict and evidence used by the review API. A mismatch prints the expected and observed values and returns a nonzero exit code. `--candidate` previews an action condition change; `--schema-candidate` previews a relation rename or endpoint change, reports affected actions and cases, and blocks when no evaluator validates the new edge signature. The API exposes condition replay at `/api/ontology/github-action-replay` and schema impact at `/api/ontology/github-schema-impact`. The ontology review page can run, review, export, and share both comparisons without the CLI. The [GitHub pack notes](domain_packs/kubeblocks-github/README.md) describe the query scope and fault-injection cases.

The fraud replay validates the shared three-state action model against a table snapshot: outgoing evidence, incoming reverse lookup, confirmed absence, and an omitted source field that must remain `unknown`. The ontology page can also replay candidate relation renames and action-direction changes against all pinned cases before approval, persist confirm/overturn decisions by reviewer in tenant metadata storage, and return server-aggregated verdict and follow-up disagreements directly in impact responses. Table API routes expose this as `/api/domain-packs/{pack_id}/actions/{relation}/schema-impact` and `/api/domain-packs/{pack_id}/actions/{action_name}/condition-impact`; endpoint signature changes are shown as blocked unless a validated field mapping covers them.

### 8. Check frontend bundles

The repo does not require a checked-in `node_modules` directory. Use `npx` for
one-off bundle checks:

```bash
node --check web/app/api.js
npx --yes esbuild web/app/workbench.jsx --bundle --outfile=/tmp/aletheia-workbench.js --format=iife --global-name=AletheiaWorkbench --log-level=warning
npx --yes esbuild web/app/graph.jsx --bundle --outfile=/tmp/aletheia-graph.js --format=iife --global-name=AletheiaGraph --log-level=warning
npx --yes esbuild web/app/reasoning.jsx --bundle --outfile=/tmp/aletheia-reasoning.js --format=iife --global-name=AletheiaReasoning --log-level=warning
```

## Data Import And Enrichment

### Relational pipeline

```bash
./scripts/load_complex_ecommerce_dataset.sh
./scripts/run_metadata_scraper.sh
./scripts/run_data_profiler.sh
./scripts/run_business_context.sh
./scripts/run_design_modeling.sh
./scripts/run_action_synthesizer.sh
./scripts/run_graph_ingestion.sh all
./scripts/run_semantic_consistency.sh
python scripts/run_reasoning_loop.py --tenant default
```

### Maritime-risk dataset

```bash
python scripts/import_maritime_risk_dataset.py --tenant maritime-risk
```

### Enrichment

Enrichment uses GPT Researcher as the only retrieval provider. Legacy fixture,
seed URL, DuckDuckGo, and standalone crawler paths are removed from the active
enrichment flow.

```bash
python -m aletheia.enrichment.iterative_enrichment \
  --tenant maritime-risk \
  --objective "Deep research maritime chokepoint risk and extract evidence-backed findings, metrics, situations, claims, and reviewable graph proposals" \
  --max-iterations 1 \
  --max-frontier 2 \
  --max-results-per-query 2 \
  --json
```

### Reasoning

Reasoning now runs through the approved graph workbench and reasoning loop. The
active path is tenant-scoped, approved-only, draft-only, and review-gated:
reasoning may create draft findings, but it must not write canonical ontology or
formal graph data.

```bash
python scripts/run_reasoning_loop.py \
  --tenant maritime-risk
```

## Test Case Map

| Test file | What it protects |
| --- | --- |
| `tests/test_ontology_eval.py` | Required/optional ontology evaluation behavior |
| `tests/test_web_enrichment.py` | Web enrichment safety, provenance, and draft-only boundaries |
| `tests/test_iterative_graph_enrichment.py` | Proposed graph expansion, evidence refs, and no canonical writes |
| `tests/test_continuous_enrichment_frontier.py` | Enrich agent frontier priority, cooldown, and graph coverage fallback |
| `tests/test_reasoning_deep_graph.py` | Multi-hop reasoning finding shape and evidence path requirements |
| `tests/test_us_iran_war_import.py` | US-Iran impact dataset import fixtures and graph-reasoning inputs |
| `tests/test_domain_pack.py` | Domain pack schema, action/question consistency, snapshot paths, and tenant-safe catalog contract |

Run all current tests:

```bash
python -m unittest discover -s tests -p 'test_*.py'
```

## CLI Inspection

```bash
python -m aletheia.interfaces.cli.query_metadata --all
python -m aletheia.interfaces.cli.query_artifacts
python -m aletheia.interfaces.cli.query_graph
```

## Multi-Tenant Configuration

Tenants are loaded from metadata and can be initialized from
`config/tenants.example.json`. The local demo primarily uses:

- `default`
- `creditcardfraud`
- `maritime-risk`

Common override environment variables:

```bash
export ALETHEIA_MYSQL_DB="tenant_raw_data"
export ALETHEIA_PG_DB="aletheia_ontology"
export ALETHEIA_GRAPH_SPACE="tenant_graph_space"
```

## Troubleshooting

- Missing `requirements.txt`: use the top-level `requirements.txt`, not the old
  split files. The split `requirements_*.txt` files are retained only for legacy
  agent-specific installs.
- `ERR_CONNECTION_REFUSED`: ensure `aletheia.interfaces.api.server` or the
  compatibility launcher `aletheia.interfaces.cli.review_workbench` is running on the port you
  opened, usually `8772`.
- Empty demo pages on a fresh DB: run `python scripts/bootstrap_demo_environment.py`
  and restart the server with `--ensure-schema`.
- Docker ports already in use: either stop the conflicting local service or set
  explicit `ALETHEIA_MYSQL_URL` / `ALETHEIA_PG_URL` values.

## License

Apache 2.0. See `LICENSE`.
