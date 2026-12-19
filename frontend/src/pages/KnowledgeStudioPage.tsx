import { useEffect, useState } from "react";
import {
  CheckCircle2,
  GitBranch,
  RefreshCw,
  RotateCcw,
  AlertTriangle,
  ArrowUpRight,
  Loader2,
} from "lucide-react";
import { api, getAdminToken, setAdminToken } from "../services/api";
import type { KnowledgeDocSummary, SyncReport } from "../types/api";

export function KnowledgeStudioPage({
  onJumpToAnalyst,
  onHealthRefresh,
}: {
  onJumpToAnalyst: (question: string) => void;
  onHealthRefresh: () => void;
}) {
  const [yamlText, setYamlText] = useState("");
  const [v1Preset, setV1Preset] = useState("");
  const [v2Preset, setV2Preset] = useState("");
  const [docs, setDocs] = useState<KnowledgeDocSummary[]>([]);
  const [filterType, setFilterType] = useState("all");
  const [search, setSearch] = useState("");
  const [syncing, setSyncing] = useState(false);
  const [syncReport, setSyncReport] = useState<SyncReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [protection, setProtection] = useState(false);
  const [readOnlyPublic, setReadOnlyPublic] = useState(false);
  const [unlocked, setUnlocked] = useState<boolean>(!!getAdminToken());
  const [tokenInput, setTokenInput] = useState("");
  const [unlockMsg, setUnlockMsg] = useState<string | null>(null);

  useEffect(() => {
    api.getHealth().then((h: any) => { setProtection(!!h.admin_protection_enabled); setReadOnlyPublic(!!h.read_only_public); }).catch(() => {});
  }, []);

  const handleUnlock = async () => {
    setAdminToken(tokenInput.trim());
    try {
      await api.verifyAdmin();
      setUnlocked(true);
      setUnlockMsg("Presenter unlocked for this browser session.");
    } catch (e: any) {
      setAdminToken(null);
      setUnlocked(false);
      setUnlockMsg(e?.message || "Token rejected.");
    }
    setTokenInput("");
  };

  const loadAll = async () => {
    const [m, list] = await Promise.all([
      api.getActiveCustomersYaml(),
      api.getKnowledgeDocuments(),
    ]);
    setYamlText(m.yaml_content);
    setV1Preset(m.v1_preset);
    setV2Preset(m.v2_preset);
    setDocs(list.documents);
  };

  useEffect(() => {
    loadAll().catch((e) => setError(e?.message || "Failed to load knowledge."));
  }, []);

  const handleSaveAndSync = async () => {
    setSyncing(true);
    setError(null);
    try {
      const rep = await api.updateActiveCustomersYaml(yamlText);
      setSyncReport(rep);
      await loadAll();
      onHealthRefresh();
    } catch (e: any) {
      setError(e?.message || "Failed to validate or sync YAML.");
    } finally {
      setSyncing(false);
    }
  };

  const handleRestore = async () => {
    setSyncing(true);
    setError(null);
    try {
      const rep = await api.restoreDemo();
      setSyncReport(rep);
      await loadAll();
      onHealthRefresh();
    } catch (e: any) {
      setError(e?.message || "Failed to restore V1 definition.");
    } finally {
      setSyncing(false);
    }
  };

  const filteredDocs = docs.filter((d) => {
    if (filterType !== "all" && d.document_type !== filterType) return false;
    if (search.trim()) {
      const s = search.toLowerCase();
      return (
        d.title.toLowerCase().includes(s) ||
        d.document_id.toLowerCase().includes(s) ||
        d.source_file.toLowerCase().includes(s)
      );
    }
    return true;
  });

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-white">Knowledge Studio</h1>
      {protection && (
        <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg border border-border bg-surface px-3 py-2 text-xs text-slate-300">
          {unlocked ? (
            <>
              <span className="text-emerald-400">Presenter mode unlocked</span>
              <button type="button" onClick={() => { setAdminToken(null); setUnlocked(false); setUnlockMsg(null); }} className="rounded border border-border px-2 py-0.5 hover:border-qdrant/50">Lock</button>
            </>
          ) : (
            <>
              <span>{readOnlyPublic ? "Public demo is read-only: saving, syncing and restoring knowledge are disabled for public visitors." : "Public demo: saving, syncing and restoring knowledge requires the presenter token."}</span>
              <input
                type="password"
                value={tokenInput}
                onChange={(e) => setTokenInput(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && handleUnlock()}
                placeholder="Presenter token"
                className="rounded border border-border bg-canvas px-2 py-1 text-xs text-white"
              />
              <button type="button" onClick={handleUnlock} className="rounded bg-qdrant px-2.5 py-1 font-semibold text-white hover:bg-qdrant-light">Unlock</button>
            </>
          )}
          {unlockMsg && <span className="text-slate-400">{unlockMsg}</span>}
        </div>
      )}
        <p className="mt-1 text-sm text-slate-400">
          Git remains the source of truth; Qdrant is the searchable index. Update the controlled <code className="text-slate-200">active_customers.yml</code> metric definition to see live re-embedding, deterministic UUID5 upsert, and automatic stale-SQL invalidation.
        </p>
      </div>

      {/* Controlled Metric Update Demo */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="lg:col-span-7 rounded-xl border border-border bg-surface p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <GitBranch className="h-4 w-4 text-qdrant-light" />
              <span className="font-mono text-xs font-semibold text-white">
                knowledge/metrics/active_customers.yml
              </span>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setYamlText(v1Preset)}
                className="rounded border border-border bg-canvas px-2.5 py-1 text-xs text-slate-300 hover:border-slate-500 hover:text-white"
              >
                Load V1 (Paid at Month-End)
              </button>
              <button
                type="button"
                onClick={() => setYamlText(v2Preset)}
                className="rounded border border-qdrant/40 bg-qdrant/10 px-2.5 py-1 text-xs text-qdrant-light hover:bg-qdrant/20"
              >
                Load V2 (+ 30d Product Activity)
              </button>
            </div>
          </div>

          <textarea
            value={yamlText}
            onChange={(e) => setYamlText(e.target.value)}
            rows={17}
            spellCheck={false}
            className="w-full rounded-lg border border-border bg-canvas p-3 font-mono text-xs leading-relaxed text-slate-200 focus:border-qdrant focus:outline-none"
          />

          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={syncing || readOnlyPublic || (protection && !unlocked)}
                onClick={handleSaveAndSync}
                className="inline-flex items-center gap-2 rounded-lg bg-qdrant px-4 py-2 text-xs font-semibold text-white hover:bg-qdrant-light disabled:opacity-60"
              >
                {syncing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                Save YAML &amp; Sync to Qdrant
              </button>
              <button
                type="button"
                disabled={syncing || readOnlyPublic || (protection && !unlocked)}
                onClick={handleRestore}
                className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-canvas px-3 py-2 text-xs text-slate-300 hover:text-white"
              >
                <RotateCcw className="h-3.5 w-3.5" /> Restore V1
              </button>
            </div>
            <button
              type="button"
              onClick={() => onJumpToAnalyst("How many active customers did we have in November 2026?")}
              className="inline-flex items-center gap-1 text-xs font-medium text-qdrant-light hover:underline"
            >
              Test in AI Analyst <ArrowUpRight className="h-3.5 w-3.5" />
            </button>
          </div>

          {error && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-2.5 text-xs text-rose-300">
              {error}
            </div>
          )}
        </div>

        {/* Sync Pipeline Log */}
        <div className="lg:col-span-5 rounded-xl border border-border bg-surface p-4 flex flex-col justify-between">
          <div>
            <h3 className="text-sm font-semibold text-white">Synchronization Pipeline</h3>
            <p className="mt-1 text-xs text-slate-400">
              Switching <code className="text-slate-200">active_customers</code> from v1 to v2 updates its Qdrant point in place and automatically invalidates v1-dependent verified SQL examples so stale SQL is never retrieved.
            </p>

            {syncReport ? (
              <div className="mt-4 space-y-2">
                {syncReport.steps.map((step, i) => (
                  <div
                    key={i}
                    className="flex items-start gap-2 rounded-lg border border-border bg-canvas/80 px-3 py-2 text-xs text-slate-200"
                  >
                    <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400 mt-0.5" />
                    <span>{step}</span>
                  </div>
                ))}
                <div className="mt-3 grid grid-cols-3 gap-2 pt-2 text-center font-mono text-xs">
                  <div className="rounded border border-border bg-canvas p-2">
                    <div className="text-slate-400 text-[10px]">Active Verified</div>
                    <div className="text-emerald-400 font-semibold">{syncReport.active_verified}</div>
                  </div>
                  <div className="rounded border border-border bg-canvas p-2">
                    <div className="text-slate-400 text-[10px]">Stale Excluded</div>
                    <div className="text-amber-300 font-semibold">{syncReport.stale_invalidated}</div>
                  </div>
                  <div className="rounded border border-border bg-canvas p-2">
                    <div className="text-slate-400 text-[10px]">Version Hash</div>
                    <div className="text-slate-200 font-semibold">{syncReport.knowledge_version.slice(0, 8)}</div>
                  </div>
                </div>
              </div>
            ) : (
              <div className="mt-6 rounded-lg border border-dashed border-border p-5 text-center text-xs text-slate-500">
                Load V2 and click <strong>Save YAML &amp; Sync to Qdrant</strong> to observe live reindexing and stale SQL invalidation.
              </div>
            )}
          </div>
          <div className="mt-4 border-t border-border/70 pt-3 font-mono text-[11px] text-slate-500">
            CLI equivalent: python -m metricmind.sync
          </div>
        </div>
      </div>

      {/* Knowledge Catalog Browser */}
      <div className="rounded-xl border border-border bg-surface p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-white">
            Git-Versioned Knowledge Catalog ({filteredDocs.length} / {docs.length})
          </h3>
          <div className="flex items-center gap-2">
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter documents..."
              className="rounded-lg border border-border bg-canvas px-3 py-1.5 text-xs text-white focus:border-qdrant focus:outline-none"
            />
            <select
              value={filterType}
              onChange={(e) => setFilterType(e.target.value)}
              className="rounded-lg border border-border bg-canvas px-2.5 py-1.5 text-xs text-slate-200"
            >
              <option value="all">All Types</option>
              <option value="metric">Metrics</option>
              <option value="schema">Schemas &amp; Guides</option>
              <option value="verified_sql">Verified SQL</option>
            </select>
          </div>
        </div>

        <div className="overflow-x-auto rounded-lg border border-border">
          <table className="w-full text-left text-xs">
            <thead className="bg-elevated text-slate-400">
              <tr>
                <th className="px-3 py-2">Document</th>
                <th className="px-3 py-2">Type</th>
                <th className="px-3 py-2">Team</th>
                <th className="px-3 py-2">Status</th>
                <th className="px-3 py-2">Ver</th>
                <th className="px-3 py-2">Hash</th>
                <th className="px-3 py-2">Source File</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/60">
              {filteredDocs.slice(0, 40).map((d) => (
                <tr key={d.document_id} className="hover:bg-elevated/40">
                  <td className="px-3 py-2">
                    <div className="font-medium text-slate-100">{d.title}</div>
                    {d.stale_reason && (
                      <div className="mt-0.5 text-[11px] text-amber-300">{d.stale_reason}</div>
                    )}
                  </td>
                  <td className="px-3 py-2 font-mono text-slate-300">{d.document_type}</td>
                  <td className="px-3 py-2 text-slate-400">{d.team}</td>
                  <td className="px-3 py-2">
                    {d.verified && d.status === "active" ? (
                      <span className="inline-flex items-center gap-1 rounded bg-emerald-500/10 px-2 py-0.5 text-[11px] text-emerald-400">
                        <CheckCircle2 className="h-3 w-3" /> active
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded bg-amber-500/10 px-2 py-0.5 text-[11px] text-amber-300">
                        <AlertTriangle className="h-3 w-3" /> {d.status}
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-2 font-mono text-slate-300">v{d.version}</td>
                  <td className="px-3 py-2 font-mono text-[11px] text-slate-500">{d.content_hash.slice(0, 8)}</td>
                  <td className="px-3 py-2 font-mono text-[11px] text-slate-400">{d.source_file}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
