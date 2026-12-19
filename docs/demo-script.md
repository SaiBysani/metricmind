# MetricMind — Revised 10-Minute Demo Script (V2)

Local: http://127.0.0.1:8000 · Live deployment (V1 code until redeployed): https://metricmind-os0m.onrender.com/

Before starting: confirm Knowledge Studio shows active_customers v1 and health shows knowledge version e8f15abcabac with 0 stale docs. If the public demo has METRICMIND_ADMIN_TOKEN set, unlock presenter mode in Knowledge Studio.

## 0:00–1:00 — The problem
"An AI analyst can write SQL, but it does not know your company's definitions." Open AI Analyst.

## 1:00–3:00 — Active Customers
Ask: "How many active customers did we have in November 2026?"
- Recorded V2 replay: Standard 9,931 vs MetricMind 6,684 (ground truth 6,684).
- Scroll to **Why the Answers Differ**: case, absolute difference, and the rule checklist (paid plans, internal accounts, month-end snapshot).
- Point out the three separate lists: Retrieved candidates, Cited by LLM, Verified in SQL.
- Mention the green "Live Run" banner vs the amber "Recorded Replay" banner.

## 3:00–4:30 — Net Revenue and Trial Conversion
- Net revenue: MetricMind $1,176,279.69. In the recorded V2 replay the schema-only arm asked for clarification (case D) because it read November 2026 as unavailable.
- Trial conversion: MetricMind 54.16% vs ground truth 54.18%; difference shown in percentage points.

## 4:30–6:00 — Retrieval Explorer
- Search "How many active customers did we have in November 2026?".
- Turn on **Normalize reporting dates** and open **Query Understanding**: original question, retrieval query "How many active customers did we have?", reporting period November 2026, month-end 2026-11-30.
- Read the rank-change badges and say honestly that normalization helps BM25 and stability but can lower dense ranks.

## 6:00–7:30 — Knowledge Studio: definition change
- Load the v2 preset for active_customers, save & sync. Show the point updated to v2 and v1 verified SQL marked stale.
- Re-ask Active Customers and show the answer changes to the v2 definition (5,150 in DuckDB for Nov 2026).
- Restore demo (V1) and confirm 0 stale docs.

## 7:30–9:00 — Benchmark Lab
- Overview header (18 questions, gpt-4o-mini, seed 42, knowledge e8f15abcabac, eval v2_corrected).
- Charts: accuracy by strategy, input tokens, Recall@K & MRR.
- Before vs After table: V1 F 16/18 → V2 F 18/18; F vs H 18/18 vs 18/18; E vs F 10/18 → 18/18.
- Expand Retrieval Robustness (Temporal).

## 9:00–10:00 — Real failure walkthrough
In Observed Failure Analysis filter condition **G. Normalized Hybrid RRF — Metrics + Schemas**, question **eval_03_customer_churn_oct**:
- Status EXECUTION_ERROR: "Referenced column \"is_paid\" not found" (the real column is is_paid_plan).
- Retrieved documents include metric_customer_churn, so retrieval was not the cause; the SQL generation was.
- Compare with H on the same question: correct 215 because vq_customer_churn_sep_2026 was in context.
Close: "Retrieval quality matters, but verified examples are what turned retrieved definitions into correct SQL."
