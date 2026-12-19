import { useEffect, useState } from "react";
import { BarChart3, Play, Loader2, AlertTriangle, CheckCircle2, XCircle, ChevronDown, ChevronRight, Lock } from "lucide-react";
import { api, getAdminToken } from "../services/api";
import { BenchmarkV2Panel } from "../components/BenchmarkV2Panel";

export function BenchmarkLabPage() {
  const [data, setData] = useState<any>(null);
  const [running, setRunning] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selectedArm, setSelectedArm] = useState<string>("F_hybrid_with_sql");
  const [v2View, setV2View] = useState<any>(null);
  const [showArchivedV1, setShowArchivedV1] = useState(false);
  const [writesLocked, setWritesLocked] = useState(false);
  const [readOnlyPublic, setReadOnlyPublic] = useState(false);

  useEffect(() => {
    api.getLatestBenchmark().then(setData).catch((e) => setError(e?.message || "Failed to load benchmark."));
    api.getBenchmarkV2().then(setV2View).catch(() => setV2View(null));
    api.getHealth().then((h: any) => {
      setReadOnlyPublic(!!h.read_only_public);
      setWritesLocked(!!h.read_only_public || (!!h.admin_protection_enabled && !getAdminToken()));
    }).catch(() => {});
  }, []);

  const handleRun = async (mode: "retrieval" | "smoke" | "full") => {
    setRunning(mode);
    setError(null);
    try {
      const res = await api.runBenchmark(mode);
      setData(res);
    } catch (e: any) {
      setError(e?.message || "Benchmark run failed.");
    } finally {
      setRunning(null);
    }
  };

  const retrievalRows = data?.retrieval_benchmark?.summary || [];
  const llmRows = data?.llm_benchmark?.summary || [];
  const failures = data?.llm_benchmark?.failures || [];
  const perQ = (data?.llm_benchmark?.per_question || []).filter(
    (r: any) => !selectedArm || r.arm === selectedArm
  );

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white">Benchmark Lab</h1>
          <p className="mt-1 text-sm text-slate-400">
            Research question: <em>How do different retrieval strategies affect the accuracy of AI-generated SQL?</em>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {writesLocked && (
            <span className="inline-flex items-center gap-1 rounded-lg border border-border bg-surface px-2.5 py-1.5 text-[11px] text-slate-400">
              <Lock className="h-3 w-3" /> {readOnlyPublic ? "Public demo (read-only)" : "Presenter token required to run"}
            </span>
          )}
          <button
            type="button"
            disabled={!!running || writesLocked}
            title={writesLocked ? "Disabled in public read-only demo" : "Run local retrieval-only benchmark"}
            onClick={() => handleRun("retrieval")}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-2 text-xs font-medium text-slate-200 hover:border-qdrant/50 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {running === "retrieval" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
            Run Retrieval-Only
          </button>
          <button
            type="button"
            disabled={!!running || writesLocked}
            title={writesLocked ? "Disabled in public read-only demo" : "Run 3-question smoke benchmark"}
            onClick={() => handleRun("smoke")}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-2 text-xs font-medium text-slate-200 hover:border-qdrant/50 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {running === "smoke" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
            Smoke LLM (3 Qs)
          </button>
          <button
            type="button"
            disabled={!!running || writesLocked}
            title={writesLocked ? "Disabled in public read-only demo" : "Run full 18-question benchmark matrix"}
            onClick={() => handleRun("full")}
            className="inline-flex items-center gap-1.5 rounded-lg bg-qdrant px-3.5 py-2 text-xs font-semibold text-white hover:bg-qdrant-light disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {running === "full" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <BarChart3 className="h-3.5 w-3.5" />}
            Run Full Matrix (18 Qs)
          </button>
        </div>
      </div>

      {v2View?.v2 && (
        <div className="rounded-xl border border-border bg-surface/80 px-4 py-2.5 text-xs text-slate-400 flex flex-wrap items-center justify-between gap-2">
          <span>
            Latest verified evaluation ({v2View.latest_version === "v2.1" ? "V2.1" : "V2"}) on synthetic NovaMetrics warehouse. Regression benchmark (18 questions) — not a claim of 100% unseen generalization.
          </span>
          <span className="font-mono text-[11px] text-slate-300">
            model={v2View.v2.model ?? "N/A"} | seed={v2View.v2.dataset_seed ?? "N/A"} | {v2View.v2.timestamp ? new Date(v2View.v2.timestamp).toLocaleString() : "N/A"}
          </span>
        </div>
      )}

      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">
          {error}
        </div>
      )}

      {v2View && <BenchmarkV2Panel view={v2View} />}

      <div className="rounded-xl border border-border bg-surface/60">
        <button
          type="button"
          onClick={() => setShowArchivedV1((s) => !s)}
          className="flex w-full items-center justify-between px-4 py-3 text-left text-sm font-semibold text-slate-200 hover:text-white"
        >
          <span className="inline-flex items-center gap-2">
            {showArchivedV1 ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
            Archived V1 Results (preserved historical baseline)
          </span>
          <span className="font-mono text-[11px] font-normal text-slate-500">
            {data?.timestamp ? new Date(data.timestamp).toLocaleString() : "N/A"} · click to {showArchivedV1 ? "collapse" : "expand"}
          </span>
        </button>
      </div>
      {showArchivedV1 && (<>

      {/* Retrieval Quality Table + Bars */}
      {retrievalRows.length > 0 && (
        <div className="rounded-xl border border-border bg-surface p-4 space-y-3">
          <h3 className="text-sm font-semibold text-white">
            1. Retrieval-Only Evaluation (18 Held-Out Questions, Top-5)
          </h3>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border text-slate-400">
                <tr>
                  <th className="py-2 pr-4">Strategy</th>
                  <th className="py-2 px-3">Recall@5</th>
                  <th className="py-2 px-3">MRR</th>
                  <th className="py-2 px-3">Avg Latency</th>
                  <th className="py-2 px-3">Untrusted Leakage</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/60">
                {retrievalRows.map((r: any) => (
                  <tr key={r.strategy}>
                    <td className="py-2.5 pr-4 font-medium text-slate-100">{r.label}</td>
                    <td className="py-2.5 px-3">
                      <div className="flex items-center gap-2">
                        <div className="h-2 w-24 rounded-full bg-canvas overflow-hidden">
                          <div
                            className="h-full bg-qdrant-light"
                            style={{ width: `${Math.round(r.recall_at_5 * 100)}%` }}
                          />
                        </div>
                        <span className="font-mono text-slate-200">{(r.recall_at_5 * 100).toFixed(1)}%</span>
                      </div>
                    </td>
                    <td className="py-2.5 px-3 font-mono text-slate-200">{r.mrr.toFixed(3)}</td>
                    <td className="py-2.5 px-3 font-mono text-slate-300">{r.avg_latency_ms}ms</td>
                    <td className="py-2.5 px-3 font-mono">
                      <span className={r.untrusted_leakage_pct > 0 ? "text-amber-300" : "text-emerald-400"}>
                        {r.untrusted_leakage_pct.toFixed(1)}%
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* End-to-End LLM Accuracy Table */}
      <div className="rounded-xl border border-border bg-surface p-4 space-y-3">
        <h3 className="text-sm font-semibold text-white">
          2. End-to-End SQL Accuracy Comparison (Conditions A–F)
        </h3>
        {llmRows.length === 0 ? (
          <p className="text-xs text-slate-400">
            {data?.llm_benchmark?.reason || "No LLM benchmark results yet. Click Smoke LLM or Run Full Matrix above."}
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border text-slate-400">
                <tr>
                  <th className="py-2 pr-4">Experimental Condition</th>
                  <th className="py-2 px-3">Answer Accuracy</th>
                  <th className="py-2 px-3">SQL Exec Success</th>
                  <th className="py-2 px-3">Silent Wrong</th>
                  <th className="py-2 px-3">Avg Input Tokens</th>
                  <th className="py-2 px-3">Avg Total Latency</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/60">
                {llmRows.map((r: any) => (
                  <tr key={r.arm}>
                    <td className="py-2.5 pr-4 font-medium text-slate-100">{r.label}</td>
                    <td className="py-2.5 px-3">
                      <div className="flex items-center gap-2">
                        <div className="h-2 w-28 rounded-full bg-canvas overflow-hidden">
                          <div
                            className="h-full bg-emerald-400"
                            style={{ width: `${Math.round(r.accuracy_pct)}%` }}
                          />
                        </div>
                        <span className="font-mono font-semibold text-white">{r.accuracy_pct.toFixed(1)}%</span>
                      </div>
                    </td>
                    <td className="py-2.5 px-3 font-mono text-slate-300">{r.exec_success_pct.toFixed(1)}%</td>
                    <td className="py-2.5 px-3 font-mono">
                      <span className={r.silent_wrong_count > 0 ? "text-amber-300" : "text-emerald-400"}>
                        {r.silent_wrong_count}
                      </span>
                    </td>
                    <td className="py-2.5 px-3 font-mono text-slate-300">{Math.round(r.avg_input_tokens).toLocaleString()}</td>
                    <td className="py-2.5 px-3 font-mono text-slate-300">{Math.round(r.avg_total_ms)}ms</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Observed Failure Analysis */}
      {failures.length > 0 && (
        <div className="rounded-xl border border-amber-500/30 bg-surface p-4 space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-amber-300">
            <AlertTriangle className="h-4 w-4" />
            Observed Failure Analysis ({failures.length} total misses across arms — showing top 3)
          </div>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
            {failures.slice(0, 3).map((f: any, idx: number) => (
              <div key={idx} className="rounded-lg border border-border bg-canvas/80 p-3 text-xs space-y-1.5">
                <div className="font-mono text-[10px] text-qdrant-light">{f.arm} • {f.eval_id}</div>
                <div className="font-medium text-white">{f.question}</div>
                <div className="font-mono text-[11px] text-slate-400">
                  Actual: <span className="text-amber-300">{String(f.actual_value)}</span> | Expected: <span className="text-emerald-400">{String(f.expected_value)}</span>
                </div>
                <div className="text-slate-300 leading-relaxed">{f.root_cause}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Per-question drilldown */}
      {perQ.length > 0 && (
        <div className="rounded-xl border border-border bg-surface p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">Per-Question Drill-Down</h3>
            <select
              value={selectedArm}
              onChange={(e) => setSelectedArm(e.target.value)}
              className="rounded border border-border bg-canvas px-2.5 py-1 text-xs text-slate-200"
            >
              {llmRows.map((r: any) => (
                <option key={r.arm} value={r.arm}>
                  {r.label}
                </option>
              ))}
            </select>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border text-slate-400">
                <tr>
                  <th className="py-2 pr-3">Question</th>
                  <th className="py-2 px-2">Category</th>
                  <th className="py-2 px-2">Actual</th>
                  <th className="py-2 px-2">Expected</th>
                  <th className="py-2 px-2">Result</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/60">
                {perQ.map((r: any) => (
                  <tr key={`${r.arm}-${r.eval_id}`}>
                    <td className="py-2 pr-3 text-slate-200">{r.question}</td>
                    <td className="py-2 px-2 font-mono text-[11px] text-slate-400">{r.category}</td>
                    <td className="py-2 px-2 font-mono text-slate-300">{String(r.actual_value ?? "N/A")}</td>
                    <td className="py-2 px-2 font-mono text-emerald-400">{String(r.ground_truth_value)}</td>
                    <td className="py-2 px-2">
                      {r.correct ? (
                        <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                      ) : (
                        <XCircle className="h-4 w-4 text-rose-400" />
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      </>)}
    </div>
  );
}
