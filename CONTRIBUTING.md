# Contributing to MetricMind

Thank you for your interest in contributing to MetricMind! Whether you want to add new business metric definitions, expand the evaluation suite, add a new data warehouse adapter, or improve retrieval quality, contributions are welcome.

## Development Setup

1. **Fork and clone** the repository:
   ```bash
   git clone https://github.com/SaiBysani/metricmind.git
   cd metricmind
   ```
2. **Start Qdrant** locally via Docker:
   ```bash
   docker compose up -d
   ```
3. **Install backend & frontend dependencies**:
   ```bash
   make setup
   ```
   `make setup` requires [`uv`](https://docs.astral.sh/uv/). Without `uv`, use the pip alternative:
   ```bash
   python3 -m venv backend/.venv
   backend/.venv/bin/pip install -e "./backend[dev]"
   cd frontend && npm install && cd ..
   ```
4. **Seed DuckDB and index Qdrant**:
   ```bash
   make seed
   make index
   ```
5. **Run the test suite** (works without an LLM API key):
   ```bash
   make test
   ```

## Adding Business Knowledge

### New Metric Definition
1. Add a YAML file under `knowledge/metrics/<metric_id>.yml` following the schema of `knowledge/metrics/active_customers.yml`.
2. Include `metric_id`, `name`, `owner`, `team`, `domain`, `description`, `business_rules`, `source_table`, `referenced_tables`, `verified: true`, `version: 1`, `status: active`, and `aliases`.
3. Reindex Qdrant with `make index` and verify retrieval in Retrieval Explorer.

### New Verified SQL Example
1. Add a parameterized or reporting-period SQL file under `knowledge/queries/<query_name>.sql`.
2. Register its metadata in `knowledge/metadata/verified_queries.yml`, including `referenced_metrics` and `metric_versions` so version-drift detection marks it stale automatically if an upstream metric definition changes.
3. Run `make index` and verify with `make test`.

## Pull Request Checklist

- [ ] All backend unit and regression tests pass (`make test`).
- [ ] Frontend builds cleanly without TypeScript errors (`cd frontend && npm run build`).
- [ ] No API keys, credentials, or local runtime files (`.env`, `*.duckdb`) are committed.
- [ ] Historical benchmark artifacts under `evaluation/results/` are preserved untouched; new benchmark runs are saved under a new versioned directory.
- [ ] Documentation (`README.md`, `BENCHMARKS.md`) reflects any behavioral or configuration changes.
