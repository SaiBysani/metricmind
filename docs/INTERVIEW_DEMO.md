# MetricMind — 10-Minute Live Interview Demo Script

> **Target Audience**: Qdrant Developer Relations Lead, Senior DevRel Engineer, Core Engineer  
> **App URL**: `http://127.0.0.1:8000` (Backend + UI) | Qdrant: `http://127.0.0.1:6333`

---

### 0:00 – 0:45 | The Developer Problem
"When developers build AI data analysts today, they usually pass the database schema to an LLM and generate SQL. Modern LLMs write syntactically valid SQL — that's not the hard part anymore. The hard part is **business semantics**. Every real warehouse has overlapping tables, legacy columns, internal test accounts, and team-specific KPI rules. Both queries can execute with zero errors, yet return completely different numbers. MetricMind asks one question: **Can better retrieval make AI-generated SQL more trustworthy?**"

### 0:45 – 1:30 | Architecture & Fair Setup
*(Point to the top verified Status Bar: Qdrant 117 pts, DuckDB 16 tables / 840k rows, FastEmbed MiniLM + BM25, gpt-4o-mini)*  
"Everything here is live and local: a 16-table deterministic SaaS warehouse called NovaMetrics in DuckDB, 117 Git-versioned YAML and SQL knowledge records indexed in Qdrant using the official Python client directly — no LangChain or LlamaIndex. On the left, the Standard AI Analyst sees only the physical schema. On the right, MetricMind uses the **exact same LLM, temperature, schema, and base instructions** — the only difference is business context retrieved from Qdrant."

### 1:30 – 3:30 | Hero Side-by-Side Comparison (AI Analyst)
1. Click **"How many active customers did we have in November 2026?"** → **Compare Answers**.
   - **Standard (Schema-Only)** queries `customer_activity` → returns **12,286**. Valid SQL, zero errors — **off by 5,602 customers**.
   - **MetricMind (Qdrant)** retrieves `metric_active_customers` + `schema_customer_snapshot` in ~48ms → queries `customer_snapshot` filtering `subscription_status='active'`, `is_paid_plan=TRUE`, `is_internal=FALSE` → returns **6,684** (exact Ground Truth match!).
2. Expand **Generated SQL** on both sides and click **Show retrieval** on the right panel to show exact Qdrant document IDs, RRF ranking scores, and Git source paths.
3. Run one more quick hit: **"What was our net revenue in November 2026?"**
   - Standard returns **$1,256,009.68** (off by **$79,729.99** because it misses `recognition_status='recognized'` and `is_internal=FALSE`).
   - MetricMind returns **$1,176,279.69** — exact to the penny!

### 3:30 – 5:30 | Retrieval Explorer (Dense vs BM25 vs Hybrid RRF + Metadata Filtering)
*(Switch to **Retrieval Explorer**)*
1. Search **"Revenue after refunds"** (business paraphrase) → Dense captures semantic meaning (`metric_net_revenue`, `metric_refund_rate`).
2. Search **"subscription_status"** or **"recognized_amount"** (exact warehouse column) → BM25 sparse search locks onto exact identifier docs immediately.
3. Show the 3rd column: **Qdrant Native Hybrid RRF** (`Prefetch` + `FusionQuery(Fusion.RRF)`) combining both ranks cleanly without score normalization.
4. **Uncheck** *Verified only* and *Active definitions only*, search **"legacy_customers"** or **"active customers"** → show deprecated/draft distractors leaking in. Re-check them → Qdrant payload indexes filter them out *before* fusion.

### 5:30 – 7:15 | Live Knowledge Update & Stale SQL Invalidation (Knowledge Studio)
*(Switch to **Knowledge Studio**)*
"Git is the source of truth; Qdrant is the index. Suppose Finance tightens the Active Customers definition to require 30-day qualifying product activity."
1. Click **Load V2 (+ 30d Product Activity)** → **Save YAML & Sync to Qdrant**.
2. Point to the live sync log:
   - `active_customers.yml` updated in place (deterministic UUID5 point ID — zero duplicates).
   - **Dependent v1 verified SQL examples automatically invalidated** (`status="stale"`) so stale SQL is excluded from Qdrant retrieval!
3. Click **Test in AI Analyst** → re-run Active Customers → MetricMind now joins `customer_activity` and returns **5,150** instead of **6,684**!
4. Click **Restore V1** in Knowledge Studio to leave the demo clean.

### 7:15 – 9:15 | Real Benchmark Results & Failure Analysis (Benchmark Lab)
*(Switch to **Benchmark Lab**)*
- Highlight the **18 held-out questions** (never indexed in Qdrant):
  - **Schema-Only (A)**: 11.1% accuracy, 9 silent wrong answers.
  - **Dense (D)**: 44.4% | **Hybrid Metrics+Schemas (E)**: 55.6% | **BM25 (C)**: 61.1%.
  - **Hybrid RRF + Verified SQL (F)**: **88.9% (16/18)**, only **1 silent wrong answer**, at **2,034 input tokens/query**.
  - **Full Catalog (B)**: **94.4% (17/18)** — *be honest!*: on 117 docs, stuffing the full prompt works, at **9,902 tokens/query (5x cost)**. Qdrant gives nearly the same accuracy at 1/5th the tokens and scales when catalogs hit thousands of docs.
- Highlight **one real observed failure** in Condition F: on *"What percentage of trial users converted to paid plans?"*, Qdrant retrieved all 3 right docs, yet `gpt-4o-mini` hallucinated `trial_end_date <= DATE '2023-10-31'` (its pretraining cutoff) because the prompt had no explicit date cutoff — proving retrieval alone doesn't guarantee zero LLM mistakes.

### 9:15 – 10:00 | Developer Value & Wrap-Up
*(Flash **How It Works** → actual 20-line Qdrant Python snippet)*
"A developer can clone this, run `docker compose up -d && make seed && make index`, and reuse this exact 20-line Qdrant hybrid query in their own analytics stack."

---

### Live Demo Fallback Plan
If OpenAI API or Wi-Fi hiccups during the live interview:
1. All 5 hero demo runs are already saved as **verified recorded replays** in `data/replays/`. Select any run from the **Replay Previous Run** dropdown on the AI Analyst page (explicitly labeled as a recorded execution).
2. **Retrieval Explorer**, **Knowledge Studio**, **DuckDB**, and **Retrieval-Only Benchmarks** run 100% locally with zero internet dependency.
