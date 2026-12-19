import { useEffect, useState } from "react";
import { Search, SlidersHorizontal, Layers, CheckCircle2, AlertTriangle, Loader2 } from "lucide-react";
import { api } from "../services/api";
import type { RetrievalCompareResponse, RetrievalHit } from "../types/api";

const EXAMPLE_QUERIES = [
  "How many paying customers do we have?",
  "subscription_status",
  "recognized_amount",
  "Revenue after refunds",
  "Customers who stopped paying",
  "Users who signed up but never upgraded",
  "Current subscribers excluding free trials",
];

export function RetrievalExplorerPage() {
  const [query, setQuery] = useState(EXAMPLE_QUERIES[0]);
  const [verifiedOnly, setVerifiedOnly] = useState(true);
  const [activeOnly, setActiveOnly] = useState(true);
  const [team, setTeam] = useState("");
  const [docType, setDocType] = useState("");
  const [topK, setTopK] = useState(5);
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState<RetrievalCompareResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  const runSearch = async (qOverride?: string) => {
    const q = (qOverride ?? query).trim();
    if (!q) return;
    setQuery(q);
    setLoading(true);
    setError(null);
    try {
      const res = await api.compareRetrieval({
        query: q,
        top_k: topK,
        verified_only: verifiedOnly,
        active_only: activeOnly,
        team: team || null,
        document_type: docType || null,
      });
      setData(res);
    } catch (e: any) {
      setError(e?.message || "Retrieval comparison failed.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    runSearch(EXAMPLE_QUERIES[0]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const renderColumn = (
    title: string,
    subtitle: string,
    latencyMs: number,
    hits: RetrievalHit[],
    accent = false
  ) => (
    <div
      className={`rounded-xl border p-4 ${
        accent ? "border-qdrant/40 bg-surface" : "border-border bg-surface"
      }`}
    >
      <div className="flex items-center justify-between pb-3 border-b border-border/80">
        <div>
          <h3 className="text-sm font-semibold text-white">{title}</h3>
          <p className="text-[11px] text-slate-400">{subtitle}</p>
        </div>
        <span className="font-mono text-xs text-slate-400">{latencyMs}ms</span>
      </div>

      <div className="mt-3 space-y-2.5">
        {hits.length === 0 && (
          <p className="text-xs text-slate-500 py-6 text-center">No matching documents for current filters.</p>
        )}
        {hits.map((h) => (
          <div
            key={`${title}-${h.document_id}`}
            className="rounded-lg border border-border bg-canvas/80 p-3 text-xs"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-1.5">
                <span className="flex h-5 w-5 items-center justify-center rounded bg-elevated font-mono text-[11px] font-semibold text-white">
                  #{h.rank}
                </span>
                <span className="font-semibold text-slate-100 leading-snug">{h.title}</span>
              </div>
              <span className="shrink-0 rounded bg-elevated px-1.5 py-0.5 font-mono text-[10px] text-qdrant-light">
                {h.score_type}: {h.score.toFixed(4)}
              </span>
            </div>

            <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[10px] font-mono">
              <span className="rounded bg-elevated px-1.5 py-0.5 text-slate-300">{h.document_type}</span>
              <span className="rounded bg-elevated px-1.5 py-0.5 text-slate-400">{h.team}</span>
              {h.verified && h.status === "active" ? (
                <span className="inline-flex items-center gap-0.5 rounded bg-emerald-500/10 px-1.5 py-0.5 text-emerald-400">
                  <CheckCircle2 className="h-2.5 w-2.5" /> verified
                </span>
              ) : (
                <span className="inline-flex items-center gap-0.5 rounded bg-amber-500/10 px-1.5 py-0.5 text-amber-300">
                  <AlertTriangle className="h-2.5 w-2.5" /> {h.status}
                </span>
              )}
              {h.in_both_dense_and_sparse && (
                <span className="rounded bg-qdrant/15 px-1.5 py-0.5 text-qdrant-light">
                  in both (D#{h.dense_rank} / S#{h.sparse_rank})
                </span>
              )}
              {!h.in_both_dense_and_sparse && (h.dense_rank || h.sparse_rank) && accent && (
                <span className="text-slate-500">
                  {h.dense_rank ? `D#${h.dense_rank}` : ""} {h.sparse_rank ? `S#${h.sparse_rank}` : ""}
                </span>
              )}
            </div>

            <p className="mt-2 text-[11px] text-slate-400 line-clamp-3 leading-relaxed">{h.excerpt}</p>
            <div className="mt-1.5 font-mono text-[10px] text-slate-500 truncate">{h.source_file}</div>
          </div>
        ))}
      </div>
    </div>
  );

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-white">Retrieval Explorer</h1>
        <p className="mt-1 text-sm text-slate-400">
          Inspect how Qdrant dense semantic search, BM25 sparse lexical search, native Reciprocal Rank Fusion (RRF), and metadata payload filters behave on the exact same query.
        </p>
      </div>

      {/* Search & Filters */}
      <div className="rounded-xl border border-border bg-surface p-4 space-y-3">
        <div className="flex flex-col gap-3 sm:flex-row">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-slate-500" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && runSearch()}
              className="w-full rounded-lg border border-border bg-canvas py-2.5 pl-9 pr-4 text-sm text-white focus:border-qdrant focus:outline-none"
              placeholder="Search business concepts or exact SQL column names..."
            />
          </div>
          <button
            type="button"
            disabled={loading}
            onClick={() => runSearch()}
            className="inline-flex items-center justify-center gap-2 rounded-lg bg-qdrant px-5 py-2.5 text-sm font-semibold text-white hover:bg-qdrant-light disabled:opacity-60 transition"
          >
            {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Layers className="h-4 w-4" />}
            Compare Retrieval
          </button>
        </div>

        <div className="flex flex-wrap gap-1.5">
          {EXAMPLE_QUERIES.map((eq) => (
            <button
              key={eq}
              type="button"
              onClick={() => runSearch(eq)}
              className="rounded-md border border-border bg-canvas/70 px-2.5 py-1 text-xs text-slate-300 hover:border-qdrant/50 hover:text-white transition"
            >
              {eq}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-4 pt-2 border-t border-border/70 text-xs text-slate-300">
          <span className="inline-flex items-center gap-1.5 font-medium text-slate-400">
            <SlidersHorizontal className="h-3.5 w-3.5" /> Metadata Filters:
          </span>
          <label className="flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={verifiedOnly}
              onChange={(e) => setVerifiedOnly(e.target.checked)}
              className="accent-[#dc244c]"
            />
            Verified only
          </label>
          <label className="flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={activeOnly}
              onChange={(e) => setActiveOnly(e.target.checked)}
              className="accent-[#dc244c]"
            />
            Active definitions only
          </label>
          <select
            value={team}
            onChange={(e) => setTeam(e.target.value)}
            className="rounded border border-border bg-canvas px-2 py-1 text-xs text-slate-200"
          >
            <option value="">All Teams</option>
            <option value="finance">Finance</option>
            <option value="product">Product</option>
            <option value="growth">Growth</option>
            <option value="sales">Sales</option>
            <option value="data">Data</option>
          </select>
          <select
            value={docType}
            onChange={(e) => setDocType(e.target.value)}
            className="rounded border border-border bg-canvas px-2 py-1 text-xs text-slate-200"
          >
            <option value="">All Doc Types</option>
            <option value="metric">Metric</option>
            <option value="schema">Schema</option>
            <option value="verified_sql">Verified SQL</option>
          </select>
          <select
            value={topK}
            onChange={(e) => setTopK(Number(e.target.value))}
            className="rounded border border-border bg-canvas px-2 py-1 text-xs text-slate-200"
          >
            {[3, 5, 8, 10].map((k) => (
              <option key={k} value={k}>
                Top {k}
              </option>
            ))}
          </select>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">
          {error}
        </div>
      )}

      {data && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          {renderColumn("Dense Search", "all-MiniLM-L6-v2 (384-dim cosine)", data.dense_latency_ms, data.dense_results)}
          {renderColumn("BM25 Sparse Search", "Qdrant/bm25 (server-side IDF)", data.sparse_latency_ms, data.sparse_results)}
          {renderColumn("Hybrid Search (Qdrant RRF)", "Native Prefetch + FusionQuery(RRF)", data.hybrid_latency_ms, data.hybrid_results, true)}
        </div>
      )}

      {/* Educational RRF Card */}
      <div className="rounded-xl border border-border bg-surface p-4 text-xs text-slate-300">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="font-semibold text-white">How Reciprocal Rank Fusion (RRF) Works</span>
          <code className="rounded bg-canvas px-2.5 py-1 text-qdrant-light">
            RRF(d) = Σ 1 / (k + rank_i(d))
          </code>
        </div>
        <p className="mt-2 leading-relaxed text-slate-400">
          Dense cosine similarity scores and BM25 lexical scores live on incompatible scales. Qdrant&apos;s native RRF combines rank positions from both prefetch branches without fragile score normalization. Try unchecking <em>Verified only</em> and <em>Active definitions only</em> and searching <code className="text-slate-200">legacy_customers</code> or <code className="text-slate-200">active customers</code> to observe how metadata filters exclude deprecated records before fusion.
        </p>
      </div>
    </div>
  );
}
