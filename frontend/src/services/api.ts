import type {
  CompareResponse,
  HealthStatus,
  KnowledgeDocSummary,
  ReplaySummary,
  RetrievalCompareResponse,
  SyncReport,
} from "../types/api";

async function fetchJson<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `HTTP ${res.status}`);
  }
  return res.json();
}

export const api = {
  getHealth: () => fetchJson<HealthStatus>("/api/health"),

  compareAnalysts: (question: string, top_k = 6, save_replay = false) =>
    fetchJson<CompareResponse>("/api/compare", {
      method: "POST",
      body: JSON.stringify({ question, top_k, save_replay }),
    }),

  compareRetrieval: (payload: {
    query: string;
    top_k: number;
    verified_only: boolean;
    active_only: boolean;
    team?: string | null;
    document_type?: string | null;
  }) =>
    fetchJson<RetrievalCompareResponse>("/api/retrieval/compare", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getRetrievalCode: () => fetchJson<{ language: string; code: string }>("/api/retrieval/code"),

  getKnowledgeDocuments: () =>
    fetchJson<{
      knowledge_version: string;
      total: number;
      invalidated_queries: string[];
      documents: KnowledgeDocSummary[];
    }>("/api/knowledge/documents"),

  getActiveCustomersYaml: () =>
    fetchJson<{
      source_file: string;
      yaml_content: string;
      v1_preset: string;
      v2_preset: string;
    }>("/api/knowledge/metrics/active_customers"),

  updateActiveCustomersYaml: (yaml_content: string) =>
    fetchJson<SyncReport>("/api/knowledge/metrics/active_customers", {
      method: "PUT",
      body: JSON.stringify({ yaml_content }),
    }),

  syncKnowledge: () =>
    fetchJson<SyncReport>("/api/knowledge/sync", { method: "POST" }),

  restoreDemo: () =>
    fetchJson<SyncReport>("/api/knowledge/restore-demo", { method: "POST" }),

  getLatestBenchmark: () => fetchJson<any>("/api/benchmarks/latest"),

  runBenchmark: (mode: "retrieval" | "smoke" | "full") =>
    fetchJson<any>(`/api/benchmarks/run?mode=${mode}`, { method: "POST" }),

  listReplays: () => fetchJson<{ replays: ReplaySummary[] }>("/api/replays"),

  getReplay: (filename: string) =>
    fetchJson<CompareResponse>(`/api/replays/${encodeURIComponent(filename)}`),
};
