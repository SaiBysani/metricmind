import { useMemo, useState } from "react";
import { AlertTriangle, ChevronDown, ChevronRight, Info } from "lucide-react";

const SHORT: Record<string, string> = {
  A_schema_only: "A",
  B_full_context: "B",
  C_bm25: "C",
  D_dense: "D",
  E_hybrid: "E",
  F_hybrid_with_sql: "F",
  G_normalized_hybrid: "G",
  H_normalized_hybrid_with_sql: "H",
};

const STATUS_CLS: Record<string, string> = {
  CORRECT: "text-emerald-400",
  INCORRECT: "text-amber-300",
  CLARIFICATION_REQUESTED: "text-sky-300",
  EXECUTED_UNVERIFIED: "text-sky-300",
};

function fmtMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "N/A";
  return ms >= 1000 ? (ms / 1000).toFixed(2) + " s" : ms.toFixed(2) + " ms";
}
function fmtInt(n: number | null | undefined): string {
  if (n === null || n === undefined) return "N/A";
  return Math.round(n).toLocaleString("en-US");
}
function pctDisp(p: { display?: string } | null | undefined): string {
  return p?.display ?? "N/A";
}
function num(v: any): string {
  if (v === null || v === undefined) return "N/A";
  if (typeof v === "number") return Number.isInteger(v) ? v.toLocaleString("en-US") : v.toFixed(4).replace(/0+$/, "").replace(/\.$/, "");
  return String(v);
}

function Tip({ text }: { text: string }) {
  return (
    <span title={text} className="ml-1 inline-flex cursor-help align-middle text-slate-500">
      <Info className="h-3 w-3" />
    </span>
  );
}

function BarChart({ title, series, max, format, note }: { title: string; series: { label: string; values: { name: string; value: number | null; color: string }[] }[]; max: number; format: (v: number) => string; note?: string }) {
  const W = 560;
  const H = 220;
  const padL = 40;
  const padB = 34;
  const padT = 12;
  const plotW = W - padL - 10;
  const plotH = H - padB - padT;
  const groupW = plotW / Math.max(1, series.length);
  const nBars = series[0]?.values.length || 1;
  const barW = Math.min(26, (groupW * 0.7) / nBars);
  return (
    <div className="rounded-xl border border-border bg-surface p-4">
      <div className="flex items-center justify-between">
        <h4 className="text-xs font-semibold text-white">{title}</h4>
        <div className="flex gap-2 text-[10px] text-slate-400">
          {series[0]?.values.map((v) => (
            <span key={v.name} className="inline-flex items-center gap-1">
              <span className="inline-block h-2 w-2 rounded-sm" style={{ background: v.color }} /> {v.name}
            </span>
          ))}
        </div>
      </div>
      <svg viewBox={"0 0 " + W + " " + H} className="mt-2 w-full" role="img" aria-label={title}>
        {[0, 0.25, 0.5, 0.75, 1].map((t) => {
          const y = padT + plotH - t * plotH;
          return (
            <g key={t}>
              <line x1={padL} x2={W - 10} y1={y} y2={y} stroke="#2a2f3a" strokeWidth={1} />
              <text x={padL - 6} y={y + 3} textAnchor="end" fontSize={9} fill="#94a3b8">{format(max * t)}</text>
            </g>
          );
        })}
        {series.map((g, i) => {
          const gx = padL + i * groupW + (groupW - barW * nBars) / 2;
          return (
            <g key={g.label}>
              {g.values.map((v, j) => {
                if (v.value === null || v.value === undefined) return null;
                const h = Math.max(0, (v.value / max) * plotH);
                const x = gx + j * barW;
                const y = padT + plotH - h;
                return (
                  <g key={v.name}>
                    <rect x={x} y={y} width={barW - 2} height={h} fill={v.color} rx={2}>
                      <title>{g.label + " · " + v.name + ": " + format(v.value)}</title>
                    </rect>
                  </g>
                );
              })}
              <text x={padL + i * groupW + groupW / 2} y={H - padB + 14} textAnchor="middle" fontSize={10} fill="#cbd5e1">{g.label}</text>
            </g>
          );
        })}
      </svg>
      {note && <p className="mt-1 text-[10px] text-slate-500">{note}</p>}
    </div>
  );
}

export function BenchmarkV2Panel({ view }: { view: any }) {
  const [showTemporal, setShowTemporal] = useState(false);
  const [fCond, setFCond] = useState("");
  const [fType, setFType] = useState("");
  const [fCat, setFCat] = useState("");
  const [fMetric, setFMetric] = useState("");
  const [expanded, setExpanded] = useState<string | null>(null);

  const v2 = view?.v2;
  const summary: any[] = v2?.llm_benchmark?.summary || [];
  const failures: any[] = v2?.llm_benchmark?.failures || [];
  const v1 = view?.v1_original;

  const byCond = useMemo(() => Object.fromEntries(summary.map((s) => [s.condition, s])), [summary]);
  const v1ByArm = useMemo(() => Object.fromEntries((v1?.summary || []).map((s: any) => [s.arm, s])), [v1]);

  const failureTypes = useMemo(() => [...new Set(failures.map((f) => f.failure_type))].sort(), [failures]);
  const categories = useMemo(() => [...new Set(failures.map((f) => f.category))].sort(), [failures]);
  const metrics = useMemo(() => [...new Set(failures.map((f) => f.eval_id))].sort(), [failures]);
  const filtered = failures.filter(
    (f) => (!fCond || f.condition === fCond) && (!fType || f.failure_type === fType) && (!fCat || f.category === fCat) && (!fMetric || f.eval_id === fMetric)
  );

  if (!v2) {
    return (
      <div className="rounded-xl border border-border bg-surface p-4 text-xs text-slate-400">
        V2 corrected benchmark results are not available yet. Run <code>python -m metricmind.run_v2 full</code>.
      </div>
    );
  }

  const A = byCond["A_schema_only"], B = byCond["B_full_context"], F = byCond["F_hybrid_with_sql"], H = byCond["H_normalized_hybrid_with_sql"];
  const cards = [
    { label: "Schema-only accuracy (A)", value: pctDisp(A?.end_to_end_accuracy), sub: "Physical schema only" },
    { label: "Full catalog accuracy (B)", value: pctDisp(B?.end_to_end_accuracy), sub: "Avg input " + fmtInt(B?.tokens?.avg_input) + " tokens" },
    { label: "Raw Hybrid + SQL accuracy (F)", value: pctDisp(F?.end_to_end_accuracy), sub: "Avg input " + fmtInt(F?.tokens?.avg_input) + " tokens" },
    { label: "Normalized Hybrid + SQL accuracy (H)", value: pctDisp(H?.end_to_end_accuracy), sub: "Avg input " + fmtInt(H?.tokens?.avg_input) + " tokens" },
    { label: "Silent wrong answers (H)", value: H ? H.silent_wrong_answers.display : "N/A", sub: "Executed but differs from ground truth" },
    {
      label: "Unsupported questions clarified",
      value: (() => {
        const u = (view?.unsupported?.summary || []).find((x: any) => x.condition === "H_normalized_hybrid_with_sql");
        return u ? u.appropriate_clarification.display : "N/A";
      })(),
      sub: "Separate 7-question abstention set (H)",
    },
  ];

  const beforeAfter = ["A_schema_only", "B_full_context", "C_bm25", "D_dense", "E_hybrid", "F_hybrid_with_sql"].map((arm) => ({
    arm,
    v1: v1ByArm[arm],
    v2: byCond[arm],
  }));

  const temporal = view?.temporal_robustness;
  const retr = view?.retrieval_v2;

  return (
    <div className="space-y-5">
      {/* Overview header */}
      <div className="rounded-xl border border-qdrant/30 bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-white">{view?.latest_version === "v2.1" ? "V2.1 Refined Evaluation" : "V2 Corrected Evaluation"} — 8 Conditions (A–H)</h3>
          <span className="font-mono text-[11px] text-slate-500">{view?.v2_file}</span>
        </div>
        <div className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-[11px] text-slate-400">
          <span>Questions: <strong className="text-slate-200">{v2.question_ids?.length}</strong></span>
          <span>Model: <strong className="text-slate-200">{v2.model}</strong></span>
          <span>Dataset seed: <strong className="text-slate-200">{v2.dataset_seed}</strong></span>
          <span>Knowledge version: <strong className="text-slate-200">{v2.knowledge_state?.knowledge_version}</strong> (active_customers v{v2.knowledge_state?.active_customers_version})</span>
          <span>Run: <strong className="text-slate-200">{v2.timestamp ? new Date(v2.timestamp).toLocaleString() : "N/A"}</strong></span>
          <span>Eval version: <strong className="text-slate-200">{v2.eval_version}</strong></span>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        {cards.map((c) => (
          <div key={c.label} className="rounded-xl border border-border bg-surface p-3">
            <div className="text-[11px] text-slate-400">{c.label}</div>
            <div className="mt-1 font-mono text-lg font-semibold text-white">{c.value}</div>
            <div className="text-[10px] text-slate-500">{c.sub}</div>
          </div>
        ))}
      </div>

      {/* Charts */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <BarChart
          title="Answer Accuracy by Strategy"
          max={100}
          format={(v) => Math.round(v) + "%"}
          series={summary.map((s) => ({ label: SHORT[s.condition], values: [{ name: "Accuracy", value: s.end_to_end_accuracy.pct, color: "#dc244c" }] }))}
        />
        <BarChart
          title="Average Input Tokens by Strategy"
          max={Math.max(...summary.map((s) => s.tokens.avg_input || 0)) * 1.1 || 1}
          format={(v) => fmtInt(v)}
          series={summary.map((s) => ({ label: SHORT[s.condition], values: [{ name: "Avg input tokens", value: s.tokens.avg_input, color: "#f59e0b" }] }))}
          note="Provider-reported prompt tokens."
        />
        <BarChart
          title="Retrieval Recall@K & MRR (context passed to LLM)"
          max={1}
          format={(v) => v.toFixed(2)}
          series={summary.filter((s) => s.retrieval_recall_at_k !== null).map((s) => ({
            label: SHORT[s.condition],
            values: [
              { name: "Recall@K", value: s.retrieval_recall_at_k, color: "#38bdf8" },
              { name: "MRR", value: s.mrr, color: "#34d399" },
            ],
          }))}
          note="A and B do not use retrieval."
        />
      </div>

      {/* Full metric table */}
      <div className="rounded-xl border border-border bg-surface p-4 space-y-3">
        <h3 className="text-sm font-semibold text-white">All Evaluation Metrics by Condition (explicit denominators)</h3>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-[11px]">
            <thead className="border-b border-border text-slate-400">
              <tr>
                <th className="py-2 pr-3">Condition</th>
                <th className="py-2 px-2">Accuracy<Tip text="Correct answers / all questions" /></th>
                <th className="py-2 px-2">SQL generated<Tip text="Questions where SQL was generated (clarifications excluded) / all questions" /></th>
                <th className="py-2 px-2">Exec coverage<Tip text="Successfully executed / all questions" /></th>
                <th className="py-2 px-2">Exec success | attempted<Tip text="Successfully executed / execution attempted" /></th>
                <th className="py-2 px-2">Silent wrong</th>
                <th className="py-2 px-2">Clarifications</th>
                <th className="py-2 px-2">Validation failures<Tip text="Validation failures / validation attempted" /></th>
                <th className="py-2 px-2">Recall@K</th>
                <th className="py-2 px-2">MRR</th>
                <th className="py-2 px-2">Leakage / doc<Tip text="Untrusted (unverified or inactive) retrieved documents / all retrieved documents" /></th>
                <th className="py-2 px-2">Leakage / query<Tip text="Queries with at least one untrusted retrieved document / all queries" /></th>
                <th className="py-2 px-2">Input tok avg / total</th>
                <th className="py-2 px-2">Output tok avg / total</th>
                <th className="py-2 px-2">Latency retr / LLM / SQL</th>
                <th className="py-2 px-2">Total avg / median / P95<Tip text="P95 over 18 questions is exploratory" /></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/60 font-mono">
              {summary.map((s) => (
                <tr key={s.condition}>
                  <td className="py-2 pr-3 font-sans font-medium text-slate-100">{s.label}</td>
                  <td className="py-2 px-2 text-white">{pctDisp(s.end_to_end_accuracy)}</td>
                  <td className="py-2 px-2 text-slate-300">{pctDisp(s.sql_generation_rate)}</td>
                  <td className="py-2 px-2 text-slate-300">{pctDisp(s.sql_execution_coverage)}</td>
                  <td className="py-2 px-2 text-slate-300">{pctDisp(s.conditional_execution_success)}</td>
                  <td className="py-2 px-2"><span className={s.silent_wrong_answers.count > 0 ? "text-amber-300" : "text-emerald-400"}>{s.silent_wrong_answers.display}</span></td>
                  <td className="py-2 px-2 text-slate-300">{pctDisp(s.clarification_rate)}</td>
                  <td className="py-2 px-2 text-slate-300">{pctDisp(s.validation_failure_rate)}</td>
                  <td className="py-2 px-2 text-slate-300">{s.retrieval_recall_at_k ?? "N/A"}</td>
                  <td className="py-2 px-2 text-slate-300">{s.mrr ?? "N/A"}</td>
                  <td className="py-2 px-2 text-slate-300">{pctDisp(s.untrusted_leakage_per_doc)}</td>
                  <td className="py-2 px-2 text-slate-300">{pctDisp(s.untrusted_leakage_per_query)}</td>
                  <td className="py-2 px-2 text-slate-300">{fmtInt(s.tokens.avg_input)} / {fmtInt(s.tokens.total_input)}</td>
                  <td className="py-2 px-2 text-slate-300">{fmtInt(s.tokens.avg_output)} / {fmtInt(s.tokens.total_output)}</td>
                  <td className="py-2 px-2 text-slate-300">{fmtMs(s.latency.retrieval.avg_ms)} / {fmtMs(s.latency.llm_generation.avg_ms)} / {fmtMs(s.latency.sql_execution.avg_ms)}</td>
                  <td className="py-2 px-2 text-slate-300">{fmtMs(s.latency.total.avg_ms)} / {fmtMs(s.latency.total.median_ms)} / {fmtMs(s.latency.total.p95_ms)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Before vs After */}
      <div className="rounded-xl border border-border bg-surface p-4 space-y-3">
        <h3 className="text-sm font-semibold text-white">Before vs After — V1 Original vs {v2.eval_version === "v2_1" ? "V2.1" : "V2 Corrected"}</h3>
        <p className="text-[11px] text-slate-400">
          V1 and V2 differ in the shared prompt: V2 adds the dataset temporal context (identical for every condition), citation/clarification instructions, and explicit outcome classification.
          V1 artifacts are preserved unchanged in <code>evaluation/results/v1_original/</code>.
        </p>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-border text-slate-400">
              <tr>
                <th className="py-2 pr-3">Condition</th>
                <th className="py-2 px-2">V1 Original accuracy<Tip text="From the preserved V1 benchmark (commit d91d2b0, gpt-4o-mini, seed 42, knowledge e8f15abcabac)" /></th>
                <th className="py-2 px-2">{v2.eval_version === "v2_1" ? "V2.1" : "V2 Corrected"} accuracy</th>
                <th className="py-2 px-2">V1 silent wrong</th>
                <th className="py-2 px-2">{v2.eval_version === "v2_1" ? "V2.1" : "V2"} silent wrong</th>
                <th className="py-2 px-2">V1 avg input tok</th>
                <th className="py-2 px-2">{v2.eval_version === "v2_1" ? "V2.1" : "V2"} avg input tok</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/60 font-mono">
              {beforeAfter.map((r) => (
                <tr key={r.arm}>
                  <td className="py-2 pr-3 font-sans text-slate-100">{r.v2?.label ?? r.arm}</td>
                  <td className="py-2 px-2 text-slate-300">{r.v1?.accuracy?.display ?? "N/A"}</td>
                  <td className="py-2 px-2 text-white">{pctDisp(r.v2?.end_to_end_accuracy)}</td>
                  <td className="py-2 px-2 text-slate-300">{r.v1?.silent_wrong_count ?? "N/A"}</td>
                  <td className="py-2 px-2 text-slate-300">{r.v2?.silent_wrong_answers?.count ?? "N/A"}</td>
                  <td className="py-2 px-2 text-slate-300">{fmtInt(r.v1?.avg_input_tokens)}</td>
                  <td className="py-2 px-2 text-slate-300">{fmtInt(r.v2?.tokens?.avg_input)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          {[
            { title: "Controlled: Raw F vs Normalized H", a: F, b: H, aName: "F (raw)", bName: "H (normalized)", tip: "Same prompt, same verified-SQL context budget; only the metric-definition retrieval query differs (reporting period separated)." },
            { title: "Controlled: Raw E vs Normalized G", a: byCond["E_hybrid"], b: byCond["G_normalized_hybrid"], aName: "E (raw)", bName: "G (normalized)", tip: "Metrics + schemas only, no verified SQL." },
            { title: "Hybrid E vs Hybrid + Verified SQL F", a: byCond["E_hybrid"], b: F, aName: "E", bName: "F", tip: "Adds verified SQL examples to the retrieved context." },
          ].map((c) => (
            <div key={c.title} className="rounded-lg border border-border bg-canvas/60 p-3 text-xs">
              <div className="font-semibold text-slate-100">{c.title}<Tip text={c.tip} /></div>
              <div className="mt-2 grid grid-cols-2 gap-2 font-mono">
                <div><div className="text-[10px] text-slate-500">{c.aName}</div><div className="text-slate-200">{pctDisp(c.a?.end_to_end_accuracy)}</div><div className="text-[10px] text-slate-500">silent {c.a?.silent_wrong_answers?.count ?? "N/A"} · R {c.a?.retrieval_recall_at_k ?? "N/A"}</div></div>
                <div><div className="text-[10px] text-slate-500">{c.bName}</div><div className="text-slate-200">{pctDisp(c.b?.end_to_end_accuracy)}</div><div className="text-[10px] text-slate-500">silent {c.b?.silent_wrong_answers?.count ?? "N/A"} · R {c.b?.retrieval_recall_at_k ?? "N/A"}</div></div>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Retrieval raw vs normalized */}
      {retr && (
        <div className="rounded-xl border border-border bg-surface p-4 space-y-3">
          <h3 className="text-sm font-semibold text-white">Retrieval-Only: Raw vs Normalized Queries (18 questions, top-5, no LLM)</h3>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border text-slate-400">
                <tr>
                  <th className="py-2 pr-3">Strategy</th>
                  <th className="py-2 px-2">Top-1 expected hit</th>
                  <th className="py-2 px-2">Recall@5</th>
                  <th className="py-2 px-2">MRR</th>
                  <th className="py-2 px-2">Avg latency</th>
                  <th className="py-2 px-2">Leakage / doc</th>
                  <th className="py-2 px-2">Leakage / query</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/60 font-mono">
                {retr.summary.map((r: any) => (
                  <tr key={r.strategy}>
                    <td className="py-2 pr-3 font-sans text-slate-100">{r.label}</td>
                    <td className="py-2 px-2 text-slate-300">{r.top_1_expected_hit.display}</td>
                    <td className="py-2 px-2 text-slate-300">{r.recall_at_5}</td>
                    <td className="py-2 px-2 text-slate-300">{r.mrr}</td>
                    <td className="py-2 px-2 text-slate-300">{fmtMs(r.latency.avg_ms)}</td>
                    <td className="py-2 px-2 text-slate-300">{r.untrusted_leakage_per_doc.display}</td>
                    <td className="py-2 px-2 text-slate-300">{r.untrusted_leakage_per_query.display}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <details className="text-xs">
            <summary className="cursor-pointer text-qdrant-light">Per document type (metric / schema / verified SQL), type-filtered top-10</summary>
            <table className="mt-2 w-full text-left text-[11px]">
              <thead className="border-b border-border text-slate-400">
                <tr><th className="py-1 pr-3">Doc type</th><th className="py-1 px-2">Method</th><th className="py-1 px-2">Query</th><th className="py-1 px-2">Top-1</th><th className="py-1 px-2">Recall@3</th><th className="py-1 px-2">MRR</th></tr>
              </thead>
              <tbody className="divide-y divide-border/60 font-mono">
                {retr.per_document_type.map((t: any, i: number) => (
                  <tr key={i}>
                    <td className="py-1 pr-3 font-sans text-slate-200">{t.document_type}</td>
                    <td className="py-1 px-2 text-slate-300">{t.method}</td>
                    <td className="py-1 px-2 text-slate-300">{t.query_mode}</td>
                    <td className="py-1 px-2 text-slate-300">{t.top_1.display}</td>
                    <td className="py-1 px-2 text-slate-300">{t.recall_at_3.display}</td>
                    <td className="py-1 px-2 text-slate-300">{t.mrr}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        </div>
      )}

      {/* Temporal robustness */}
      {temporal && (
        <div className="rounded-xl border border-border bg-surface p-4">
          <button type="button" onClick={() => setShowTemporal((v) => !v)} className="flex w-full items-center justify-between text-left">
            <span className="text-sm font-semibold text-white">Retrieval Robustness (Temporal) — {temporal.counts.total_queries} retrieval-only queries</span>
            {showTemporal ? <ChevronDown className="h-4 w-4 text-slate-400" /> : <ChevronRight className="h-4 w-4 text-slate-400" />}
          </button>
          {showTemporal && (
            <div className="mt-3 space-y-3 text-xs">
              <p className="text-slate-400">Research question: <em>{temporal.research_question}</em> Metric documents only; {temporal.counts.intent_queries} intent queries across {temporal.setup.periods.length} reporting periods, plus {temporal.counts.negative_control_queries} negative controls.</p>
              {[
                ["Business-intent queries", temporal.aggregate_intents, temporal.rank_consistency_intents],
                ["Negative controls (temporal terms define the metric)", temporal.aggregate_negative_controls, temporal.rank_consistency_negative_controls],
              ].map(([title, agg, cons]: any) => (
                <div key={title} className="overflow-x-auto">
                  <div className="mb-1 font-semibold text-slate-200">{title}</div>
                  <table className="w-full text-left text-[11px]">
                    <thead className="border-b border-border text-slate-400">
                      <tr><th className="py-1 pr-3">Config</th><th className="py-1 px-2">Top-1</th><th className="py-1 px-2">Recall@3</th><th className="py-1 px-2">Recall@5</th><th className="py-1 px-2">MRR</th><th className="py-1 px-2">Rank consistency<Tip text="Share of (metric, phrasing) groups whose relevant-document rank is identical across all reporting periods" /></th><th className="py-1 px-2">Avg latency</th></tr>
                    </thead>
                    <tbody className="divide-y divide-border/60 font-mono">
                      {["raw_dense", "normalized_dense", "raw_bm25", "normalized_bm25", "raw_hybrid", "normalized_hybrid"].map((cfg) => (
                        <tr key={cfg}>
                          <td className="py-1 pr-3 font-sans text-slate-200">{cfg.replace("_", " ")}</td>
                          <td className="py-1 px-2 text-slate-300">{agg[cfg].top_1.display}</td>
                          <td className="py-1 px-2 text-slate-300">{agg[cfg].recall_at_3.display}</td>
                          <td className="py-1 px-2 text-slate-300">{agg[cfg].recall_at_5.display}</td>
                          <td className="py-1 px-2 text-slate-300">{agg[cfg].mrr}</td>
                          <td className="py-1 px-2 text-slate-300">{cons[cfg].display}</td>
                          <td className="py-1 px-2 text-slate-300">{fmtMs(agg[cfg].latency.avg_ms)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <div className="mt-1 text-[11px] text-slate-400">
                    {["dense", "bm25", "hybrid"].map((m) => (
                      <span key={m} className="mr-4">{m}: improved {agg["change_" + m].improved} · unchanged {agg["change_" + m].unchanged} · degraded {agg["change_" + m].degraded}</span>
                    ))}
                  </div>
                </div>
              ))}
              <div className="overflow-x-auto">
                <div className="mb-1 font-semibold text-slate-200">Per metric — Top-1 of relevant metric document</div>
                <table className="w-full text-left text-[11px]">
                  <thead className="border-b border-border text-slate-400">
                    <tr><th className="py-1 pr-3">Metric</th><th className="py-1 px-2">Group</th>{["raw_dense", "normalized_dense", "raw_bm25", "normalized_bm25", "raw_hybrid", "normalized_hybrid"].map((c) => <th key={c} className="py-1 px-2">{c.replace("_", " ")}</th>)}</tr>
                  </thead>
                  <tbody className="divide-y divide-border/60 font-mono">
                    {Object.entries(temporal.per_metric).map(([m, v]: any) => (
                      <tr key={m}>
                        <td className="py-1 pr-3 font-sans text-slate-200">{m}</td>
                        <td className="py-1 px-2 text-slate-400">{v.group}</td>
                        {["raw_dense", "normalized_dense", "raw_bm25", "normalized_bm25", "raw_hybrid", "normalized_hybrid"].map((c) => <td key={c} className="py-1 px-2 text-slate-300">{v[c].top_1.display}</td>)}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Unsupported */}
      {view?.unsupported && (
        <div className="rounded-xl border border-border bg-surface p-4 space-y-2">
          <h3 className="text-sm font-semibold text-white">Unsupported / Abstention Check (7 separate questions)</h3>
          <p className="text-[11px] text-slate-400">{view.unsupported.note}</p>
          <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
            {view.unsupported.summary.map((u: any) => (
              <div key={u.condition} className="rounded-lg border border-border bg-canvas/60 p-2 text-xs">
                <div className="text-slate-300">{u.label}</div>
                <div className="font-mono text-slate-100">{u.appropriate_clarification.display}</div>
                <div className="text-[10px] text-slate-500">confident answers: {u.confident_answers} · errors: {u.errors}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Failure analysis */}
      <div className="rounded-xl border border-amber-500/30 bg-surface p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-sm font-semibold text-amber-300">
            <AlertTriangle className="h-4 w-4" /> Observed Failure Analysis — {v2.eval_version === "v2_1" ? "V2.1" : "V2"} ({filtered.length} of {failures.length} non-correct outcomes)
          </div>
          <div className="flex flex-wrap gap-2 text-xs">
            <select value={fCond} onChange={(e) => setFCond(e.target.value)} className="rounded border border-border bg-canvas px-2 py-1 text-slate-200">
              <option value="">All conditions</option>
              {summary.map((s) => <option key={s.condition} value={s.condition}>{s.label}</option>)}
            </select>
            <select value={fType} onChange={(e) => setFType(e.target.value)} className="rounded border border-border bg-canvas px-2 py-1 text-slate-200">
              <option value="">All failure types</option>
              {failureTypes.map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
            <select value={fCat} onChange={(e) => setFCat(e.target.value)} className="rounded border border-border bg-canvas px-2 py-1 text-slate-200">
              <option value="">All categories</option>
              {categories.map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
            <select value={fMetric} onChange={(e) => setFMetric(e.target.value)} className="rounded border border-border bg-canvas px-2 py-1 text-slate-200">
              <option value="">All questions</option>
              {metrics.map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
          </div>
        </div>
        {failures.length === 0 && <p className="text-xs text-slate-400">No failures recorded.</p>}
        <div className="space-y-2">
          {filtered.map((f) => {
            const key = f.condition + "|" + f.eval_id;
            const open = expanded === key;
            return (
              <div key={key} className="rounded-lg border border-border bg-canvas/80 p-3 text-xs">
                <button type="button" onClick={() => setExpanded(open ? null : key)} className="flex w-full flex-wrap items-center justify-between gap-2 text-left">
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-[10px] text-qdrant-light">{SHORT[f.condition]} · {f.eval_id}</span>
                    <span className="text-slate-100">{f.question}</span>
                  </span>
                  <span className={"font-mono text-[11px] " + (STATUS_CLS[f.status] || "text-rose-300")}>{f.status}</span>
                </button>
                <div className="mt-1 text-slate-300">{f.failure_reason}</div>
                {open && (
                  <div className="mt-2 space-y-2 border-t border-border/60 pt-2">
                    <div className="font-mono text-[11px] text-slate-400">Actual: <span className="text-amber-300">{num(f.actual_value)}</span> | Expected: <span className="text-emerald-400">{num(f.expected_value)}</span> | failure type: {f.failure_type} | category: {f.category}</div>
                    {f.clarification_question && <div className="text-sky-300">Clarification asked: {f.clarification_question}</div>}
                    <div className="text-[11px] text-slate-400">Retrieved: <span className="font-mono">{(f.retrieved_ids || []).join(", ") || "none"}</span></div>
                    <div className="text-[11px] text-slate-400">Expected docs: <span className="font-mono">{(f.expected_doc_ids || []).join(", ")}</span> · Cited: <span className="font-mono">{(f.cited_document_ids || []).join(", ") || "none"}</span></div>
                    <div className="grid grid-cols-1 gap-2 lg:grid-cols-2">
                      <div><div className="text-[10px] uppercase text-slate-500">Generated SQL</div><pre className="mt-1 overflow-x-auto whitespace-pre-wrap rounded bg-canvas p-2 font-mono text-[11px] text-slate-200">{f.generated_sql || "(none)"}</pre></div>
                      <div><div className="text-[10px] uppercase text-slate-500">Ground truth SQL</div><pre className="mt-1 overflow-x-auto whitespace-pre-wrap rounded bg-canvas p-2 font-mono text-[11px] text-slate-200">{f.ground_truth_sql}</pre></div>
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
