# MetricMind

> **Your AI analyst knows SQL. Does it know your business?**

Give AI data analysts a searchable memory of business definitions, warehouse schemas, and verified SQL queries using **Qdrant** hybrid retrieval.

MetricMind is an open-source technical prototype built to answer one central question:
**Can better retrieval make AI-generated SQL more trustworthy?**

---

## The Developer Problem

Modern LLMs write syntactically valid SQL. Yet enterprise data warehouses contain overlapping tables, legacy columns, internal QA accounts, and team-specific KPI rules.

Ask a generic schema-only AI analyst:
> *"How many active customers did we have in November 2026?"*

On the NovaMetrics synthetic warehouse (16 tables, 840,523 rows), **both queries execute cleanly with zero SQL errors**:

| Approach | Tables Queried | Returned Answer | Ground Truth (6,684) |
| :--- | :--- | :---: | :---: |
| **Standard AI Analyst (Schema-Only)** | `customer_activity` | **12,286** | Off by **5,602** customers |
| **MetricMind (Qdrant Hybrid RRF)** | `customer_snapshot` | **6,684** | **Exact match** (47.9ms retrieval) |

Both queries executed successfully. Only one answered Finance's approved business definition.

---

## System Architecture

```text
Git-versioned YAML & SQL knowledge (knowledge/)
        │
        ▼
Validation + Content Hashing + Stale-SQL Dependency Check
        │
        ▼
FastEmbed Local Embeddings
  ├── Dense:  sentence-transformers/all-MiniLM-L6-v2 (384-dim, Cosine)
  └── Sparse: Qdrant/bm25 (IDF applied server-side in Qdrant)
        │
        ▼
Qdrant Collection: metricmind_knowledge
  (Payload indexes: document_type, team, domain, verified, status)
        │
        ▼
Natural-Language Question
        │
        ├──► Standard Arm (Schema-Only) ─────────────────────────────┐
        │                                                            ▼
        └──► MetricMind Arm: Qdrant Native Hybrid RRF ──► Structured LLM Prompt
               (Prefetch Dense + Sparse + Metadata Filter)           │
                                                                     ▼
                                                          sqlglot AST Safety Check
                                                                     │
                                                                     ▼
                                                          Read-Only DuckDB Execution
```

---

## How Qdrant Is Used (Actual Production Code)

MetricMind uses the official `qdrant-client` Python SDK directly — no LangChain or LlamaIndex abstractions — so every retrieval decision is transparent and reusable:

```python
from qdrant_client import QdrantClient, models

# Identical metadata eligibility filter applied inside BOTH prefetch branches
eligibility_filter = models.Filter(
    must=[
        models.FieldCondition(key="verified", match=models.MatchValue(value=True)),
        models.FieldCondition(key="status", match=models.MatchValue(value="active")),
    ]
)

results = client.query_points(
    collection_name="metricmind_knowledge",
    prefetch=[
        models.Prefetch(
            query=dense_query_vector,   # all-MiniLM-L6-v2 (384-dim cosine)
            using="dense",
            filter=eligibility_filter,
            limit=20,
        ),
        models.Prefetch(
            query=bm25_sparse_vector,   # Qdrant/bm25 (Modifier.IDF server-side)
            using="sparse",
            filter=eligibility_filter,
            limit=20,
        ),
    ],
    query=models.FusionQuery(fusion=models.Fusion.RRF),
    limit=5,
    with_payload=True,
)
```

### Key Retrieval Design Choices
- **Dense retrieval (`all-MiniLM-L6-v2`)** captures business synonyms and paraphrases (e.g., *"customers who stopped paying"* → `metric_customer_churn`).
- **BM25 sparse retrieval (`Qdrant/bm25`)** captures exact warehouse identifiers (`subscription_status`, `recognized_amount`, `customer_snapshot`). Qdrant applies IDF server-side via `SparseVectorParams(modifier=models.Modifier.IDF)` so IDF is never double-applied.
- **Native Reciprocal Rank Fusion (`Fusion.RRF`)** merges dense and sparse rankings without brittle cross-scale score normalization.
- **Metadata filtering** excludes deprecated, draft, and stale records *before* fusion.
- **Git-backed sync & stale SQL invalidation**: Updating `active_customers.yml` from v1 → v2 updates its deterministic UUID5 point in place and automatically marks v1-dependent verified SQL as `status="stale"`, excluding it from Qdrant retrieval.

---

## V2.1 Evaluation & Refinements

Live deployment: https://metricmind-os0m.onrender.com/

V2.1 builds on V2 with deterministic DuckDB reporting-period validation across every arm, transparent metric-specific evaluation tolerances (exact integer counts, `$0.01` currency precision, `0.005 pp` percentage precision, and semantic-mismatch rejection), unified 10-case comparison insights, strict `sqlglot` AST business-rule verification (operator, `AND`/`OR`, negation, `IS NULL`/`IS NOT NULL`, and numerator vs denominator context), and safe-by-default public demo read-only & rate-limiting safeguards.

| Condition (V2.1, gpt-4o-mini, 18 questions) | Accuracy | Exact Matches | Tolerance (IEEE-754) | Avg Input Tokens |
| :--- | :---: | :---: | :---: | :---: |
| A. Physical Schema Only | 2/18 (11.1%) | 2 | 0 | 1,860 |
| B. Full Curated Catalog | 16/18 (88.9%) | 15 | 1 | 10,695 |
| C. BM25 Sparse Retrieval | 8/18 (44.4%) | 6 | 2 | 2,479 |
| D. Dense Retrieval | 7/18 (38.9%) | 5 | 2 | 2,492 |
| E. Raw Hybrid RRF (Metrics + Schemas) | 8/18 (44.4%) | 6 | 2 | 2,490 |
| **F. Raw Hybrid RRF + Verified SQL** | **18/18 (100.0%)** | **18** | **0** | **2,826** |
| G. Normalized Hybrid RRF (Metrics + Schemas) | 8/18 (44.4%) | 6 | 2 | 2,490 |
| **H. Normalized Hybrid RRF + Verified SQL** | **18/18 (100.0%)** | **18** | **0** | **2,828** |

- **Exact vs tolerance transparency:** All 9 tolerance matches across the 144 V2.1 runs are pure IEEE-754 floating-point noise (`<= 4.66e-10`). Tightening tolerances from V2's loose `0.5%`/`0.05` rules removed 6 semantic mismatches that previously slipped through (4 ARPPC internal-account omissions and 2 trial-conversion `2026-12-14` cutoff mismatches).
- **Temporal normalization trade-off (preserved V2 finding):** Across 260 queries, reporting-period normalization boosted BM25 Top-1 (`66.2% → 81.2%`) and Hybrid cross-period rank consistency (`62.5% → 93.8%`), while reducing Dense Top-1 (`72.5% → 62.5%`) and Hybrid Top-1 (`80.0% → 76.9%`). Normalization is therefore scoped to metric-definition retrieval (`QUERY_NORMALIZATION_SCOPE=metrics`) and kept toggleable in Retrieval Explorer.
- **Benchmark integrity note:** 17 of the 18 evaluation questions have a verified SQL example in `knowledge/queries/` for the same metric in an earlier reporting period (16 in Sep 2026, 1 in Q3 2026). This suite is a **regression and temporal-transfer benchmark**, not an unseen-metric generalization benchmark; 18/18 on F/H does not prove 100% accuracy on arbitrary unseen business questions.
- Full details: [docs/benchmark-report-v2.1.md](docs/benchmark-report-v2.1.md) and archived [docs/benchmark-report-v2.md](docs/benchmark-report-v2.md).

V2 evaluation commands (results in `evaluation/results/v2_corrected/`):
```bash
cd backend
python -m metricmind.run_v2 retrieval
python -m metricmind.run_v2 temporal
python -m metricmind.run_v2 smoke
python -m metricmind.run_v2 full
python -m metricmind.run_v2 unsupported
```

---

## Measured Exploratory Benchmark Results

> *Disclaimer: Small, synthetic exploratory evaluation on 18 held-out business questions over the NovaMetrics warehouse (`seed=42`, `gpt-4o-mini`, 117 knowledge records). Results illustrate retrieval trade-offs and are not general claims across all enterprise warehouses.*

### 1. Retrieval-Only Evaluation (18 Held-Out Questions, Top-5)

| Strategy | Recall@5 | MRR | Avg Latency | Untrusted Leakage |
| :--- | :---: | :---: | :---: | :---: |
| Dense (MiniLM) + Metadata Filter | 57.4% | 0.863 | 21.9 ms | 0.0% |
| BM25 Sparse + Metadata Filter | 76.8% | 0.917 | 2.4 ms | 0.0% |
| **Hybrid RRF + Metadata Filter** | **76.8%** | **0.875** | **14.0 ms** | **0.0%** |
| Hybrid RRF (No Metadata Filter) | 73.6% | 0.875 | 11.8 ms | **7.8%** |

### 2. End-to-End SQL Accuracy (Conditions A–F, `gpt-4o-mini`)

| Experimental Condition | Answer Accuracy | SQL Exec Success | Silent Wrong | Avg Input Tokens | Avg Latency |
| :--- | :---: | :---: | :---: | :---: | :---: |
| A. Schema Only (No Retrieval) | 11.1% (2/18) | 61.1% | 9 | 1,067 | 3,036 ms |
| D. Dense Retrieval (MiniLM) | 44.4% (8/18) | 88.9% | 8 | 1,699 | 3,464 ms |
| E. Hybrid RRF (Metrics + Schemas) | 55.6% (10/18) | 94.4% | 7 | 1,700 | 3,496 ms |
| C. BM25 Sparse Retrieval | 61.1% (11/18) | 94.4% | 6 | 1,686 | 3,396 ms |
| **F. Hybrid RRF + Verified SQL** | **88.9% (16/18)** | **94.4%** | **1** | **2,034** | **3,440 ms** |
| B. Full Curated Catalog (No Retrieval) | 94.4% (17/18) | 100.0% | 1 | 9,902 | 3,924 ms |

**Key Takeaways:**
1. **Verified SQL examples are a massive lever** (+33.3 pts accuracy from E → F, dropping silent wrong answers from 7 → 1).
2. **Honest small-catalog trade-off**: On 117 docs, stuffing the entire catalog into the prompt (Condition B) gets 94.4% accuracy at **9,902 input tokens/query**. Qdrant Hybrid RRF + Verified SQL (Condition F) achieves **88.9%** at **2,034 tokens/query (~79% fewer tokens)** — and continues scaling when enterprise catalogs reach thousands of metrics, tables, and SQL queries.
3. **Metadata filtering matters**: Disabling filters leaked deprecated/draft definitions in 7.8% of top-5 hits and lowered Recall@5.

---

## When You Do NOT Need a Vector Database

Honest engineering means knowing when simpler tools suffice:
- **Small static catalogs (<20 metrics)**: Stuffing curated YAML directly into the prompt (like Condition B above) is simpler and avoids retrieval misses.
- **Known metric ID lookups**: If the user picks `active_customers` from a UI dropdown, a direct key-value or SQL lookup beats semantic search.
- **Pure exact-token search**: Traditional BM25/Postgres full-text search works well when users always type exact column names.
- **Qdrant becomes essential** when business knowledge grows across teams, synonyms, schemas, and hundreds/thousands of verified SQL examples requiring sub-20ms hybrid search + strict metadata governance filters.

---

## Quick Start

### Prerequisites
- Python 3.11+ and `uv`
- Node.js 20+ and `npm`
- Docker (for Qdrant via `docker compose up -d`) — or the official Qdrant Linux/macOS binary

### 1. Clone & Configure
```bash
cp .env.example .env
# Optional: set OPENAI_API_KEY (or LLM_API_KEY) in .env for live SQL generation.
# Retrieval Explorer, Knowledge Studio, DuckDB, and Retrieval Benchmarks work without an LLM key.
```

### 2. Start Qdrant
```bash
docker compose up -d
# Verify Qdrant health:
curl http://localhost:6333/readyz
```

### 3. Install, Seed DuckDB & Index Qdrant
```bash
make setup
make seed    # Generates deterministic NovaMetrics DuckDB (16 tables, 840,523 rows)
make index   # Embeds & indexes 117 Git knowledge records into Qdrant
```
*Note: First run downloads local FastEmbed ONNX models (~90MB for `all-MiniLM-L6-v2` + `Qdrant/bm25`). Works natively on macOS Apple Silicon (arm64) and Linux x86_64.*

### 4. Run MetricMind
```bash
# Terminal 1 (Backend API + built UI on http://localhost:8000):
make dev

# Terminal 2 (Optional Vite HMR frontend dev server on http://localhost:5173):
cd frontend && npm run dev
```

### 5. Run Tests & Benchmarks
```bash
make test       # 36 pytest tests (DuckDB, sqlglot safety, Qdrant hybrid, sync, API)
make smoke      # 3-question LLM smoke benchmark
make benchmark  # Full 18-question retrieval + Conditions A-F LLM benchmark
make reset      # Restore v1 active_customers, re-seed DuckDB, recreate Qdrant index
```

---

## Cloud Deployment (Qdrant Cloud + Railway / Render)

The included multi-stage `Dockerfile` builds the React frontend, installs the Python backend, pre-downloads the FastEmbed models, and serves the API + UI from one container. On startup, the FastAPI lifespan **auto-bootstraps in the background**: it generates `data/novametrics.duckdb` if missing and creates + indexes the `metricmind_knowledge` Qdrant collection if it does not exist or is empty. If Qdrant is temporarily unreachable, startup still succeeds, `/api/health` keeps responding, the failure is logged, and indexing is retried (then `POST /api/knowledge/sync` can re-run it). Bootstrap progress is reported under `bootstrap` in `/api/health`.

### 1. Create a Qdrant Cloud cluster
1. Create a free cluster at [cloud.qdrant.io](https://cloud.qdrant.io).
2. Copy the cluster URL (for example `https://<cluster-id>.<region>.aws.cloud.qdrant.io:6333`) and create a **Database API key**.

### 2. Deploy the container

**Railway**
1. New Project → Deploy from GitHub repo → select this repository. `railway.json` selects the Dockerfile builder and sets the health check to `/api/health`.
2. Add the environment variables below under Variables.

**Render**
1. New → Blueprint → select this repository. `render.yaml` defines a Docker web service with `healthCheckPath: /api/health`.
2. Fill in the `sync: false` variables when prompted (`OPENAI_API_KEY`, `QDRANT_URL`, `QDRANT_API_KEY`).

### Environment variables

| Variable | Required | Purpose |
| :--- | :---: | :--- |
| `QDRANT_URL` | Yes (cloud) | Qdrant Cloud cluster URL including `:6333` |
| `QDRANT_API_KEY` | Yes (cloud) | Qdrant Cloud Database API key (omit for local Qdrant) |
| `OPENAI_API_KEY` | Optional | Enables live SQL generation; without it the app runs in retrieval-only mode and the Replay dropdown serves the recorded demo runs |
| `LLM_MODEL` | Optional | Defaults to `gpt-4o-mini` |
| `LLM_BASE_URL` | Optional | Defaults to `https://api.openai.com/v1` (any OpenAI-compatible endpoint) |
| `QDRANT_COLLECTION` | Optional | Defaults to `metricmind_knowledge` |
| `METRICMIND_AUTO_BOOTSTRAP` | Optional | Defaults to `true`; set `false` to skip startup generation/indexing |
| `ENABLE_QUERY_NORMALIZATION` | Optional | Defaults to `true`; separates reporting periods for metric-definition retrieval |
| `QUERY_NORMALIZATION_SCOPE` | Optional | `metrics` (default) or `all` |
| `METRICMIND_ADMIN_TOKEN` | Optional | When set, Knowledge Studio writes and paid smoke/full benchmark runs require the `X-Admin-Token` header |
| `METRICMIND_READ_ONLY_PUBLIC` | Optional | `true` disables writes when no admin token is configured (defaults to `true` on Render) |
| `METRICMIND_COMPARE_RATE_LIMIT_PER_MIN` | Optional | Per-IP `/api/compare` sliding-window limit per minute (defaults to `20` on public/Render, `0` locally) |

`PORT` is injected by Railway / Render; the container binds `0.0.0.0:${PORT:-8000}`.

Notes: container filesystems are ephemeral, so Knowledge Studio edits and newly saved replays reset on redeploy (the 5 recorded demo replays in `data/replays/` ship with the repo and image). Knowledge Studio edits apply inside the running container only.

### Build and run the image locally
```bash
docker build -t metricmind .
docker run --rm -p 8000:8000 -e QDRANT_URL=http://host.docker.internal:6333 -e OPENAI_API_KEY metricmind
```

---

## Project Structure

```text
metricmind/
├── backend/metricmind/     # FastAPI app, Qdrant store, hybrid retrieval, sqlglot safety, DuckDB, eval
├── frontend/               # React + TypeScript + Vite + Tailwind + Lucide UI (5 views)
├── knowledge/              # Git-versioned YAML metrics, schemas/guides, and verified SQL
├── evaluation/             # Held-out 18-question benchmark suite & timestamped JSON/CSV results
├── tests/                  # 107 automated pytest verification tests
├── docs/                   # Architecture, V2 & V2.1 benchmark reports, distribution, reset
├── docker-compose.yml      # Local Qdrant container with persistent volume
└── Makefile                # setup, seed, index, dev, test, smoke, benchmark, reset
```

## Adding Custom Metrics or Verified SQL
1. Add a YAML file under `knowledge/metrics/<metric_id>.yml` (or SQL file under `knowledge/queries/` + entry in `knowledge/metadata/verified_queries.yml`).
2. Run `python -m metricmind.sync`. Only changed documents are re-embedded and upserted via deterministic UUID5 point IDs.

## Limitations
See [`docs/RESET.md`](docs/RESET.md) for honest limitations (synthetic dataset, 18-question exploratory sample, prototype SQL safety boundaries, LLM non-determinism, and no multi-tenant RBAC).

## License
MIT
