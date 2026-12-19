import { useEffect, useState } from "react";
import {
  Sparkles,
  Search,
  BookMarked,
  BarChart3,
  HelpCircle,
  Layers,
} from "lucide-react";
import { api } from "./services/api";
import type { HealthStatus } from "./types/api";
import { StatusBar } from "./components/StatusBar";
import { AnalystPage } from "./pages/AnalystPage";
import { RetrievalExplorerPage } from "./pages/RetrievalExplorerPage";
import { KnowledgeStudioPage } from "./pages/KnowledgeStudioPage";
import { BenchmarkLabPage } from "./pages/BenchmarkLabPage";
import { HowItWorksPage } from "./pages/HowItWorksPage";

type TabKey = "analyst" | "retrieval" | "knowledge" | "benchmark" | "how";

const NAV_ITEMS: { key: TabKey; label: string; icon: React.ReactNode }[] = [
  { key: "analyst", label: "AI Analyst", icon: <Sparkles className="h-4 w-4" /> },
  { key: "retrieval", label: "Retrieval Explorer", icon: <Search className="h-4 w-4" /> },
  { key: "knowledge", label: "Knowledge Studio", icon: <BookMarked className="h-4 w-4" /> },
  { key: "benchmark", label: "Benchmark Lab", icon: <BarChart3 className="h-4 w-4" /> },
  { key: "how", label: "How It Works", icon: <HelpCircle className="h-4 w-4" /> },
];

export default function App() {
  const [tab, setTab] = useState<TabKey>("analyst");
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [analystQuestion, setAnalystQuestion] = useState<string | undefined>(undefined);

  const refreshHealth = () => {
    api.getHealth().then(setHealth).catch(() => setHealth(null));
  };

  useEffect(() => {
    refreshHealth();
  }, []);

  return (
    <div className="min-h-screen bg-canvas text-slate-100 flex flex-col">
      {/* Top Navigation */}
      <header className="sticky top-0 z-30 border-b border-border bg-canvas/90 backdrop-blur">
        <div className="mx-auto flex max-w-[1400px] items-center justify-between px-6 py-3">
          <div className="flex items-center gap-3">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-qdrant/15 border border-qdrant/40 text-qdrant-light">
              <Layers className="h-4 w-4" />
            </div>
            <div>
              <div className="text-sm font-bold tracking-tight text-white">MetricMind</div>
              <div className="text-[11px] text-slate-400">
                Business-aware AI analytics powered by Qdrant
              </div>
            </div>
          </div>

          <nav className="flex items-center gap-1 overflow-x-auto">
            {NAV_ITEMS.map((item) => (
              <button
                key={item.key}
                type="button"
                onClick={() => setTab(item.key)}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  tab === item.key
                    ? "bg-qdrant/15 text-white border border-qdrant/40"
                    : "text-slate-400 hover:bg-surface hover:text-slate-200 border border-transparent"
                }`}
              >
                {item.icon}
                <span>{item.label}</span>
              </button>
            ))}
          </nav>
        </div>
      </header>

      <StatusBar health={health} />

      <main className="mx-auto w-full max-w-[1400px] flex-1 px-6 py-6">
        {tab === "analyst" && <AnalystPage initialQuestion={analystQuestion} />}
        {tab === "retrieval" && <RetrievalExplorerPage />}
        {tab === "knowledge" && (
          <KnowledgeStudioPage
            onHealthRefresh={refreshHealth}
            onJumpToAnalyst={(q) => {
              setAnalystQuestion(q);
              setTab("analyst");
            }}
          />
        )}
        {tab === "benchmark" && <BenchmarkLabPage />}
        {tab === "how" && <HowItWorksPage />}
      </main>
    </div>
  );
}
