# MetricMind V2 — Interview Findings

Measured on the NovaMetrics synthetic warehouse (seed 42), knowledge version e8f15abcabac, gpt-4o-mini. Full tables: docs/benchmark-report-v2.md.

## 1. Does Qdrant-powered business context improve SQL accuracy over a schema-only analyst?
Yes. V2: schema-only A 3/18 (16.7%) vs Hybrid + verified SQL F 18/18 (100.0%) and H 18/18 (100.0%). V1: A 2/18 (11.1%) vs F 16/18 (88.9%).

## 2. Is hybrid retrieval better than dense or BM25 alone?
For end-to-end accuracy in V2: BM25 C 9/18, Dense D 7/18, Hybrid E 10/18. Hybrid is best of the three, but none is close to Hybrid + verified SQL (18/18). Retrieval-only (raw, top-5): Recall@5 dense 0.574, BM25 0.768, hybrid 0.768; MRR dense 0.863, BM25 0.917, hybrid 0.875. BM25 alone has the best raw MRR on this small catalog.

## 3. What do verified SQL examples add?
E → F: 10/18 → 18/18, silent wrong answers 7 → 0, for about +333 average input tokens (2,255.7 → 2,588.8). Churn is the clearest case: without the verified churn example the model invented a column (is_paid) or counted cancellations.

## 4. Why not just put the whole catalog in the prompt?
The full catalog (B) also scored 18/18 in V2, but used 10,460.9 average input tokens vs 2,588.8 for F (about 75% fewer). Retrieval keeps prompt size roughly constant as the catalog grows; on 117 documents the accuracy ceiling is reachable either way.

## 5. Does separating reporting periods from business intent help retrieval?
Mixed, and reported honestly. On the 18 held-out questions, normalized BM25 Top-1 went 15/18 → 17/18 and normalized hybrid Top-1 14/18 → 16/18 (untyped top-5). Per document type, normalization helped metric definitions for BM25 (13/18 → 16/18 Top-1) but hurt schema retrieval (hybrid schema Recall@3 15/18 → 12/18) and verified SQL (hybrid Top-1 15/17 → 13/17). So only metric-definition retrieval uses the normalized query.

## 6. What did the temporal robustness experiment show?
260 retrieval-only queries. Normalization made ranks much more stable across reporting periods (hybrid rank consistency 10/16 (62.5%) → 15/16 (93.8%) for intents; BM25 4/16 → 16/16). BM25 Top-1 on intents rose 66.2% → 81.2%, but dense fell 72.5% → 62.5% and hybrid fell 80.0% → 76.9%. Negative controls improved for all methods (hybrid 81/100 → 90/100) and metric-defining temporal terms were preserved. End-to-end, E vs G and F vs H were ties (10/18 and 18/18).

## 7. How are failures classified now?
Every outcome gets an explicit status: CORRECT, INCORRECT, CLARIFICATION_REQUESTED, GENERATION_ERROR, VALIDATION_ERROR, EXECUTION_ERROR, EXECUTED_UNVERIFIED, RETRIEVAL_ERROR, plus structured fields. Clarifications are never reported as execution errors, which fixes V1's "SQL execution/validation failed: None". Valid 0 and NULL results are handled, and executed queries without ground truth are EXECUTED_UNVERIFIED.

## 8. What caused the V1 failures on trial conversion, past_due and churn?
- trial_conversion (V1 F 53.66): retrieval succeeded; the model applied a wrong completed-trial cutoff (2023-10-31). With the shared temporal context in V2, F and H returned 54.16 (correct within tolerance).
- past_due (V1 F clarification): V2 F answered 708 correctly with the same raw retrieval, pointing to a generation/temporal refusal, not missing knowledge. The V1 failure label was wrong.
- customer_churn: F/H correct (215); arms without verified SQL failed at generation (invalid column is_paid or canceled-status shortcut) despite retrieving metric_customer_churn.

## 9. Does the system abstain on unsupported questions?
Mostly: 6/7 (85.7%) appropriate clarifications for A, B, F and H on the separate unsupported set. The miss is the ambiguous "What was our revenue?", which every condition answered. Some clarification messages gave the wrong reason (calling November 2026 outside coverage).

## 10. What are the limitations and next steps?
Small synthetic sample, one run per condition, LLM variance at temperature 0, tolerance-based matching, rule checks for only 5 metrics, and ceiling effects for F/H. Next: more questions per metric, repeated runs with confidence intervals, a better ambiguity detector for unqualified metrics, and evaluating normalization on larger catalogs where retrieval is the bottleneck.
