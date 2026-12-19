# MetricMind

### *Your AI analyst knows SQL. Does it know your business?*

**MetricMind** is an open-source, business-aware AI analytics prototype powered by **Qdrant hybrid retrieval (Dense + BM25 Sparse + Native RRF + Metadata Pre-Filtering)** and **DuckDB**. It shows side-by-side why schema-only Text-to-SQL silently returns wrong business numbers — and how grounding LLMs in Git-versioned metric definitions, schema guides, and verified SQL examples fixes it.

[![Live Demo](https://img.shields.io/badge/Live%20Demo-metricmind--os0m.onrender.com-dc244c?style=for-the-badge)](https://metricmind-os0m.onrender.com/)
[![Benchmarks](https://img.shields.io/badge/Research%20Report-BENCHMARKS.md-2563eb?style=for-the-badge)](./BENCHMARKS.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-22c55e?style=for-the-badge)](./LICENSE)

![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776ab?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)
![React 18](https://img.shields.io/badge/React-18-61dafb?logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-5.6-3178c6?logo=typescript&logoColor=white)
![Qdrant](https://img.shields.io/badge/Qdrant-Hybrid%20RRF-dc244c)
![FastEmbed](https://img.shields.io/badge/FastEmbed-MiniLM%20%2B%20BM25-ff6f00)
![DuckDB](https://img.shields.io/badge/DuckDB-1.1%2B-fff000?logo=duckdb&logoColor=black)
![OpenAI Compatible](https://img.shields.io/badge/LLM-OpenAI%20%2F%20Ollama-412991)
![pytest](https://img.shields.io/badge/Tests-107%20Passing-22c55e?logo=pytest&logoColor=white)

> **Try it live:** **[https://metricmind-os0m.onrender.com/](https://metricmind-os0m.onrender.com/)** *(public deployment runs in safe read-only mode with live AI Analyst comparisons, Retrieval Explorer, Knowledge Studio browser, Benchmark Lab, and instant Recorded Replays)*

![MetricMind side-by-side comparison for Active Customers in November 2026](docs/images/02_active_customers_comparison.png)

---

## The Business Problem

Modern LLMs can write syntactically valid SQL from a database schema. The problem is that **physical table schemas do not encode business semantics**:

- Which table is the official source of truth for **Net Revenue** — `payments`, `invoices`, or `finance_revenue`?
- Does **Active Customers** include Free tier users, active free trials, `past_due` accounts, or internal QA/employee accounts?
- What is the exact `trial_end_date` cutoff for **30-day Trial Conversion**?

Without organizational context, a schema-only AI analyst does not throw an error — it **executes clean SQL and silently returns the wrong number**. In our V2.1 benchmark, the schema-only baseline produced **14/18 silent wrong answers (11.1% accuracy)**.

---

## Real Example: Schema-Only SQL vs Qdrant-Powered SQL

**Question:** *"How many active customers did we have in November 2026?"*

| Analyst | Returned Answer | Official Ground Truth | What Happened |
| :--- | :---: | :---: | :--- |
| **Standard AI Analyst (Schema-Only)** | **9,931** | 6,684 | Missing `is_paid_plan = TRUE` — counted 3,247 Free-tier & trial accounts |
| **MetricMind (Qdrant Hybrid RRF)** | **6,684** | 6,684 | Retrieved `active_customers.yml` (v1) + verified SQL example; exact match |

```sql
-- Standard AI Analyst (Schema-Only) -> 9,931 (WRONG by +3,247 accounts)
SELECT COUNT(DISTINCT cs.customer_id) AS active_customers
FROM customer_snapshot cs
WHERE cs.snapshot_date = '2026-11-30'
  AND cs.subscription_status = 'active'
  AND cs.is_internal = FALSE;
```

```sql
-- MetricMind (Qdrant Hybrid RRF + Verified SQL) -> 6,684 (EXACT MATCH)
SELECT COUNT(DISTINCT customer_id) AS active_customers
FROM customer_snapshot
WHERE snapshot_date = DATE '2026-11-30'
  AND subscription_status = 'active'
  AND is_paid_plan = TRUE
  AND is_internal = FALSE;
```

MetricMind parses both SQL queries with `sqlglot` into ASTs and explains **exactly which business rules differed**:

![Why the Answers Differ — sqlglot AST business rule comparison](docs/images/03_business_logic_comparison.png)

---

## Key Features

- **Side-by-Side AI Analyst:** Runs the exact same LLM (`gpt-4o-mini`, `temperature=0.0`), physical schema, and deterministic DuckDB temporal validation (`temporal_context.py`) across both arms — isolating retrieval as the only variable.
- **`sqlglot` AST Business-Rule Diff:** Inspects operators, `AND`/`OR` context, `IS NULL` vs `IS NOT NULL`, date boundaries, and numerator/denominator placement to show why two valid SQL queries returned different numbers.
- **Retrieval Explorer & Query Normalization Lab:** Compare Dense, BM25 Sparse, and Qdrant Native RRF side-by-side, toggle metadata filters to observe deprecated-doc leakage, and inspect how stripping reporting dates shifts document ranks.
- **Git-Versioned Knowledge Studio:** Browse and edit YAML metric definitions, increment versions, automatically mark dependent verified SQL queries `stale` when a metric changes, and incrementally reindex Qdrant via SHA-256 content hashing.
- **Reproducible Benchmark Lab:** Explore 8-condition V2.1, V2, and V1 results, 260-query temporal robustness findings, token/latency trade-offs, and failure analysis directly in the UI.
- **Defense-in-Depth SQL Safety:** `sqlglot` read-only single-`SELECT` allowlist over the 16 warehouse tables + read-only DuckDB (`enable_external_access=false`, 500-row cap, timeout).

<details>
<summary><strong>View more application screenshots (Retrieval Explorer, Knowledge Studio, Benchmark Lab, Home)</strong></summary>

#### Query Normalization & Hybrid RRF Explorer
![Query Normalization in Retrieval Explorer](docs/images/05_query_normalization.png)

#### Retrieval Explorer (Dense vs BM25 vs Hybrid RRF)
![Retrieval Explorer](docs/images/04_retrieval_explorer.png)

#### Knowledge Studio (Git-Versioned YAML + Qdrant Sync)
![Knowledge Studio](docs/images/06_knowledge_studio.png)

#### Benchmark Lab (8-Condition V2.1 Results)
![Benchmark Lab](docs/images/07_benchmark_lab.png)

#### AI Analyst Home & Presets
![AI Analyst Home](docs/images/01_ai_analyst_home.png)

</details>

---

## How It Works

```mermaid
flowchart TB
    subgraph GIT["Git-Versioned Business Knowledge (knowledge/)"]
        M["Metric Definitions\n(38 YAML files)"]
        S["Schema & Glossary Guides\n(56 YAML files)"]
        V["Verified SQL Examples\n(23 SQL + metadata)"]
    end

    subgraph INGEST["Deterministic Ingestion (knowledge.py, sync.py)"]
        HASH["UUID5 IDs + SHA-256 Hash\n+ Version Staleness Check"]
        EMB["FastEmbed (Local)\nDense: all-MiniLM-L6-v2 (384d)\nSparse: Qdrant/bm25"]
    end

    subgraph QDRANT["Qdrant Collection: metricmind_knowledge"]
        IDX["Named Vectors (dense + sparse w/ Server IDF)\nPayload Indexes: document_type, status, verified, team, domain"]
        RRF["Metadata Pre-Filter (status=active, verified=true)\nPrefetch(dense=20) + Prefetch(sparse=20) -> FusionQuery(RRF)"]
    end

    Q["User Business Question"] --> TEMP["Deterministic Temporal Validation\n(temporal_context.py + DuckDB metadata)"]
    Q --> NORM["Query Normalization\n(query_normalizer.py, scope=metrics)"]
    NORM --> RRF

    M --> HASH
    S --> HASH
    V --> HASH
    HASH --> EMB --> IDX --> RRF

    subgraph COMPARE["Controlled Dual-Arm Execution"]
        BASE["Schema-Only Baseline\n(Physical Schema + Validated Temporal Context)"]
        MM["Qdrant-Powered Analyst\n(Schema + Temporal Context + Top-K Metrics, Schemas, Verified SQL)"]
    end

    TEMP --> BASE
    TEMP --> MM
    RRF --> MM

    BASE --> VAL["sqlglot Safety Validator\n(Single Read-Only SELECT, 16-Table Allowlist)"]
    MM --> VAL
    VAL --> DUCK["DuckDB Read-Only Execution\n(NovaMetrics: 16 tables, 840,523 rows)"]
    DUCK --> DIFF["sqlglot AST Business-Rule Diff\n(business_rules.py) + Strict Evaluation (outcomes.py)"]
```

See [`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md) for deeper implementation details.

---

## Why Qdrant?

MetricMind uses four Qdrant capabilities that directly solve enterprise Text-to-SQL failure modes:

1. **Named Dense + Sparse Vectors in One Collection:** Semantic paraphrases (*"customers who stopped paying"*) are captured by `all-MiniLM-L6-v2` dense vectors while exact identifiers (`subscription_status`, `is_internal`, `ARPPC`) are captured by `Qdrant/bm25` sparse vectors — stored and queried together without running two separate search engines.
2. **Server-Side IDF (`Modifier.IDF`):** Qdrant computes corpus-level inverse document frequency natively inside the engine so BM25 stays accurate as documents are added or deprecated, without double-applying IDF in client code.
3. **Native Server-Side Reciprocal Rank Fusion:** A single `query_points` call runs `Prefetch(using="dense")` and `Prefetch(using="sparse")` in parallel and fuses them with `FusionQuery(fusion=Fusion.RRF)` in **~20–30 ms** (<1% of total LLM latency).
4. **Strict Metadata Pre-Filtering:** Indexed payload filters (`status = "active"`, `verified = true`) guarantee **0.0% untrusted document leakage** — whereas unfiltered hybrid search leaked deprecated 2024 metrics or drafts into **33.3% of queries (6/18)**.

---

## Technology Stack

| Layer | Technology | Role |
| :--- | :--- | :--- |
| **Vector Search** | Qdrant (`qdrant-client`) | Named dense + sparse vectors, server-side IDF, native RRF, indexed payload pre-filtering |
| **Embeddings** | FastEmbed (`all-MiniLM-L6-v2`, `Qdrant/bm25`) | 100% local dense + BM25 sparse embeddings (zero embedding API cost) |
| **Warehouse** | DuckDB (16 tables, 840,523 rows) | Deterministic synthetic B2B SaaS warehouse (`NovaMetrics`, `seed=42`) |
| **SQL Parsing & Safety** | `sqlglot` | Read-only SQL AST validation + business-rule comparison between analysts |
| **Backend** | Python 3.11+, FastAPI, Pydantic | REST API, knowledge sync, temporal validation, evaluation suite |
| **Frontend** | React 18, TypeScript, Vite, Tailwind CSS | Interactive Analyst, Retrieval Explorer, Knowledge Studio, Benchmark Lab |
| **LLM** | OpenAI-compatible API (`gpt-4o-mini` default, or Ollama) | Structured JSON SQL generation (optional for non-LLM features) |
| **Testing** | `pytest` (107 tests) | Unit, retrieval, AST validation, temporal, sync, and deployment safeguard tests |

---

## Quick Start & Reproducibility

### Prerequisites
- **Python 3.11+**
- **[`uv`](https://docs.astral.sh/uv/)** (used by `make setup`) **or** standard-library `venv` + `pip` (see the pip alternative below)
- **Node.js 18+** & `npm`
- **Docker** (for local Qdrant — or a free [Qdrant Cloud](https://cloud.qdrant.io/) cluster)

> **What works WITHOUT a paid LLM API key?**  
> Everything except live SQL generation! Out of the box with no `LLM_API_KEY`, you can run **Retrieval Explorer** (Dense / BM25 / Hybrid RRF / Query Normalization), **Knowledge Studio** (YAML editing & Qdrant sync), **Benchmark Lab** (all saved V2.1/V2/V1 results + retrieval-only & 260-query temporal benchmarks), **Recorded Replays** (5 pre-recorded side-by-side comparisons), and the full **107-test `pytest` suite**.

### 1. Clone and Configure Environment

```bash
git clone https://github.com/SaiBysani/metricmind.git
cd metricmind
cp .env.example .env
# Optional: add LLM_API_KEY=sk-... (or Ollama settings) to .env for live SQL generation
```

### 2. Start Qdrant Locally

```bash
docker compose up -d
curl http://127.0.0.1:6333/readyz
```

### 3. Install Dependencies, Generate Data, and Index Knowledge

```bash
make setup    # Requires uv: creates backend/.venv + installs Python & frontend packages
make seed     # Deterministically generates data/novametrics.duckdb (seed=42, 840,523 rows)
make index    # Embeds and indexes all 117 Git knowledge docs into Qdrant
```

<details>
<summary><strong>pip alternative (no <code>uv</code> required)</strong></summary>

```bash
python3 -m venv backend/.venv
backend/.venv/bin/pip install -e "./backend[dev]"
cd frontend && npm install && cd ..
make seed
make index
```

The remaining `make` targets (`seed`, `index`, `dev`, `test`, `reset`) only call `backend/.venv/bin/python`, so they work the same after either install path.

</details>

### 4. Start Backend & Frontend

```bash
# Terminal 1 — FastAPI backend (http://127.0.0.1:8000)
make dev

# Terminal 2 — React + Vite frontend (http://127.0.0.1:5173)
cd frontend && npm run dev
```

### 5. Run Tests, Benchmarks, or Reset Demo

```bash
# Run all 107 automated tests (no LLM key required)
make test

# Retrieval-only benchmark & 260-query temporal experiment (no LLM key required)
backend/.venv/bin/python -m metricmind.run_v2 retrieval
backend/.venv/bin/python -m metricmind.run_v2 temporal

# Fresh full V2.1 8-condition end-to-end benchmark (requires LLM_API_KEY, ~$0.10 on gpt-4o-mini)
# Fresh by default; writes to a new evaluation/results/runs/full_<timestamp>/ directory and
# never reads or modifies the preserved v1_original/, v2_corrected/, or v2_1/ artifacts.
backend/.venv/bin/python -m metricmind.run_v2 full

# Restore default V1 knowledge, DuckDB seed=42, and clean Qdrant index
make reset
```

---

## Environment Variable Configuration

All supported variables live in [`.env.example`](./.env.example) and are loaded by `backend/metricmind/config.py`:

| Variable | Default | Description |
| :--- | :--- | :--- |
| `LLM_API_KEY` / `OPENAI_API_KEY` | *(unset)* | OpenAI-compatible API key (required only for live SQL generation) |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | OpenAI-compatible endpoint (works with Ollama, Groq, OpenRouter, etc.) |
| `LLM_MODEL` | `gpt-4o-mini` | Model used for both comparison arms (`temperature=0.0`) |
| `QDRANT_URL` | `http://127.0.0.1:6333` | Local Docker Qdrant or Qdrant Cloud cluster URL |
| `QDRANT_API_KEY` | *(unset)* | Required only for Qdrant Cloud |
| `QDRANT_COLLECTION` | `metricmind_knowledge` | Qdrant collection name |
| `DENSE_MODEL_NAME` | `sentence-transformers/all-MiniLM-L6-v2` | FastEmbed dense embedding model (384-dim) |
| `SPARSE_MODEL_NAME` | `Qdrant/bm25` | FastEmbed sparse BM25 model (paired with Qdrant server-side IDF) |
| `ENABLE_QUERY_NORMALIZATION` | `true` | Strip reporting periods before metric-definition retrieval |
| `QUERY_NORMALIZATION_SCOPE` | `metrics` | `metrics` (default, measured best trade-off) or `all` |
| `METRICMIND_AUTO_BOOTSTRAP` | `true` | Auto-generate DuckDB & index Qdrant on startup if missing |
| `DATASET_SEED` | `42` | Deterministic seed for NovaMetrics synthetic data |
| `METRICMIND_READ_ONLY_PUBLIC` | `false` *(auto `true` on Render)* | Blocks Knowledge Studio writes & benchmark triggers with `HTTP 403` |
| `METRICMIND_ADMIN_TOKEN` | *(unset)* | Optional header token (`X-Admin-Token`) to unlock write endpoints |
| `METRICMIND_COMPARE_RATE_LIMIT_PER_MIN` | `0` *(auto `20` on Render)* | Per-IP sliding-window rate limit for `/api/compare` |

---

## Retrieval Architecture & Temporal Research

### Dense, Sparse & Hybrid Retrieval
MetricMind embeds every knowledge document twice via FastEmbed: a 384-dim `all-MiniLM-L6-v2` dense vector for semantic intent and a `Qdrant/bm25` sparse vector over snake_case-preserved identifiers. In the AI Analyst, `retrieve_for_analyst` runs type-balanced filtered hybrid RRF per `document_type` (`metric`, `schema`, `verified_sql`) under a tight context budget so verified SQL examples never crowd out metric definitions or vice versa.

### Metadata Filtering & Verified SQL Examples
The catalog intentionally includes **15 deprecated/draft distractors** alongside **102 active verified docs**. Qdrant pre-filtering (`status = "active"`, `verified = true`) keeps untrusted leakage at **0.0%** (vs **33.3% of queries** unfiltered). In the V2.1 run, adding verified SQL examples (Condition E → F) coincided with end-to-end accuracy rising from **44.4% → 100.0%** and all 10 silent wrong answers disappearing.

### Query Normalization & 260-Query Temporal Robustness
Stripping reporting periods (e.g., *"in November 2026"*) while preserving definitional terms (*"30-day"*, *"monthly"*, *"annual"*) revealed an instructive retrieval trade-off across 260 queries:
- **BM25 Top-1 jumped +15.0 pts** on business intents (`66.2% → 81.2%`) and **+18.4 pts** overall (`66.2% → 84.6%`), raising cross-period rank consistency from **25.0% → 100.0%**.
- **Dense Top-1 dipped -10.0 pts** on intents (`72.5% → 62.5%`), possibly because month names implicitly helped `all-MiniLM-L6-v2` disambiguate **MRR vs ARR** (a hypothesis consistent with the per-metric MRR results, not separately ablated).
- **Hybrid RRF stayed resilient:** overall Top-1 rose `80.0% → 82.3%` and cross-period rank consistency jumped from **62.5% → 93.8%**. That is why MetricMind defaults to `QUERY_NORMALIZATION_SCOPE=metrics`.

---

## Benchmark Results & Key Findings (V2.1)

Full methodology, historical V1/V2 comparisons, trial-conversion root cause analysis, and reproduction steps are in **[BENCHMARKS.md](./BENCHMARKS.md)**.

| Condition (V2.1, `gpt-4o-mini`, 18 Questions) | Accuracy | Strictly Exact | Silent Wrong | Avg Input Tokens | Avg Latency (Total) | Est. Cost |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| A. Physical Schema Only | **2/18 (11.1%)** | 2 | 14/18 | 1,860 | 3.20 s | $0.0071 |
| B. Full Curated Catalog (all 102 docs) | **16/18 (88.9%)** | 15 | 2/18 | 10,695 | 3.74 s | $0.0314 |
| C. BM25 Sparse Retrieval | **8/18 (44.4%)** | 6 | 10/18 | 2,479 | 3.24 s | $0.0091 |
| D. Dense Retrieval (MiniLM) | **7/18 (38.9%)** | 5 | 10/18 | 2,492 | 3.23 s | $0.0091 |
| E. Raw Hybrid RRF (Metrics + Schemas) | **8/18 (44.4%)** | 6 | 10/18 | 2,490 | 3.19 s | $0.0091 |
| **F. Raw Hybrid RRF + Verified SQL** | **18/18 (100.0%)** | **18** | **0/18** | **2,826** | **3.48 s** | **$0.0102** |
| G. Normalized Hybrid RRF (Metrics + Schemas) | **8/18 (44.4%)** | 6 | 10/18 | 2,490 | 3.04 s | $0.0090 |
| **H. Normalized Hybrid RRF + Verified SQL** | **18/18 (100.0%)** | **18** | **0/18** | **2,828** | **3.53 s** | **$0.0102** |

> **Honest Scope Note:** **17 of the 18** evaluation questions have a verified SQL example in `knowledge/queries/` for the same metric in an earlier reporting period (September 2026 or Q3 2026). This suite is therefore a **regression & temporal-transfer benchmark**, not an unseen-metric generalization benchmark. Conditions F and H demonstrate reliable pattern transfer across reporting periods using **73.6% fewer tokens** than Full Catalog — not 100% accuracy on arbitrary unseen business questions.

---

## Adding Custom Business Definitions & Verified SQL

### Add a Metric Definition (`knowledge/metrics/<metric_id>.yml`)

```yaml
metric_id: active_customers
name: Active Customers
owner: Finance
team: finance
domain: subscriptions
description: >
  Distinct external customers with an active paid subscription on the final day
  of the reporting month. Excludes free plan users, active free trials, past_due
  subscriptions, and internal NovaMetrics QA/employee accounts.
business_rules:
  - Query customer_snapshot at the month-end snapshot_date (e.g. DATE '2026-11-30').
  - Filter subscription_status = 'active'.
  - Filter is_paid_plan = TRUE to exclude Free tier and free trials.
  - Filter is_internal = FALSE to exclude internal QA/employee accounts.
source_table: customer_snapshot
referenced_tables: [customer_snapshot]
date_column: snapshot_date
verified: true
version: 1
status: active
aliases: [active paying customers, subscribed customers, active paid accounts]
```

### Add a Verified SQL Example (`knowledge/queries/` + `knowledge/metadata/verified_queries.yml`)

```yaml
- query_id: vq_active_customers_sep_2026
  title: Active Customers for September 2026
  question: How many active customers did NovaMetrics have at the end of September 2026?
  owner: Finance
  team: finance
  domain: subscriptions
  referenced_metrics: [active_customers]
  metric_versions:
    active_customers: 1
  referenced_tables: [customer_snapshot]
  verified: true
  status: active
  sql_file: knowledge/queries/active_customers_sep_2026.sql
```

Run `make index` to incrementally upsert new or modified files into Qdrant. If you later bump `active_customers` to `version: 2`, MetricMind automatically marks dependent SQL examples `status: stale` and `verified: false` so outdated SQL is immediately excluded by Qdrant pre-filtering.

---

## Adapting MetricMind to Your Own Data Warehouse

MetricMind's Qdrant retrieval layer is warehouse-agnostic. To point it at **Snowflake, BigQuery, Postgres, or Databricks**:

1. **Replace `knowledge/`** with your own dbt metric YAMLs, schema docs, and verified BI queries, then run `make index`.
2. **Swap `backend/metricmind/database.py` & `sql_executor.py`** to execute validated read-only SQL against your warehouse connector (using a read-only service role and warehouse-level query timeout/cost cap).
3. **Update `sql_validator.py` dialect** from `duckdb` to `snowflake`, `bigquery`, `postgres`, or `databricks` (all natively supported by `sqlglot`).
4. **Update `temporal_context.py`** to query your warehouse's table date bounds for deterministic reporting-period validation.

---

## Limitations & Future Improvements

- **Synthetic dataset:** NovaMetrics is deterministically generated and cleaner than multi-decade production warehouses.
- **Ambiguous questions:** In our 7-question abstention check, all arms clarified 6/7 unsupported questions, but answered *"What was our revenue?"* rather than asking whether the user meant Gross Revenue, Net Revenue, or MRR.
- **Unseen-metric generalization:** Future work should add a dedicated zero-example unseen-metric evaluation split alongside the temporal-transfer regression suite.
- **Production hardening:** Multi-tenant deployments should pair `sqlglot` validation with warehouse RBAC, row-level security, and Qdrant tenant payload filtering (`team` / `domain`).

---

## Contributing

Contributions are welcome! See **[CONTRIBUTING.md](./CONTRIBUTING.md)** for local setup, adding metrics/queries, and pull request guidelines.

---

## Author & Acknowledgments

Built by **Sai Kumar Bysani** ([@SaiBysani](https://github.com/SaiBysani)).

Powered by open-source tools from **[Qdrant](https://qdrant.tech/)**, **[FastEmbed](https://github.com/qdrant/fastembed)**, **[DuckDB](https://duckdb.org/)**, and **[sqlglot](https://github.com/tobymao/sqlglot)**. Licensed under the [MIT License](./LICENSE).
