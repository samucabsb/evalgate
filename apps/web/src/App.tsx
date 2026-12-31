import { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError,
  type ApiKeyResponse,
  type DatasetResponse,
  type MeResponse,
  type ProjectResponse,
  type RunResponse,
  api,
} from "./api/client";
import { AccountPanel } from "./components/AccountPanel";
import { AuthView } from "./components/AuthView";
import { ComparePanel } from "./components/ComparePanel";
import { DatasetsRunsPanel } from "./components/DatasetsRunsPanel";
import { OverviewKeysPanel } from "./components/OverviewKeysPanel";

type Tab = "overview" | "datasets" | "compare" | "account";

export function App() {
  const [theme, setTheme] = useState<"light" | "dark">(() => {
    const saved = window.localStorage.getItem("evalgate-theme");
    return saved === "dark" ? "dark" : "light";
  });
  const [tab, setTab] = useState<Tab>("overview");
  const [loading, setLoading] = useState(true);
  const [me, setMe] = useState<MeResponse | null>(null);
  const [projects, setProjects] = useState<ProjectResponse[]>([]);
  const [apiKeys, setApiKeys] = useState<ApiKeyResponse[]>([]);
  const [datasets, setDatasets] = useState<DatasetResponse[]>([]);
  const [runs, setRuns] = useState<RunResponse[]>([]);
  const [runsNextCursor, setRunsNextCursor] = useState<string | null>(null);
  const [runsBusy, setRunsBusy] = useState(false);
  const runsReqSeqRef = useRef(0);
  const [pageSize, setPageSize] = useState(10);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    window.localStorage.setItem("evalgate-theme", theme);
  }, [theme]);

  const loadWorkspace = useCallback(async (size: number) => {
    const reqId = ++runsReqSeqRef.current;
    setError(null);
    try {
      const profile = await api.getMe();
      setMe(profile);
      const [projList, dsList, runList, keyList] = await Promise.all([
        api.listProjects(),
        api.listDatasets(50),
        api.listRuns(size),
        profile.role === "owner" ? api.listApiKeys() : Promise.resolve([]),
      ]);
      setProjects(projList);
      setDatasets(dsList.items);
      if (reqId === runsReqSeqRef.current) {
        setRuns(runList.items);
        setRunsNextCursor(runList.next_cursor);
      }
      setApiKeys(keyList);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setMe(null);
      } else {
        setError(err instanceof ApiError ? err.detail : "Failed to load workspace data.");
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadWorkspace(10);
  }, [loadWorkspace]);

  async function handleChangePageSize(size: number) {
    const reqId = ++runsReqSeqRef.current;
    setPageSize(size);
    setRunsBusy(true);
    setError(null);
    try {
      const first = await api.listRuns(size);
      if (reqId === runsReqSeqRef.current) {
        setRuns(first.items);
        setRunsNextCursor(first.next_cursor);
      }
    } catch (err) {
      if (reqId === runsReqSeqRef.current) {
        setError(err instanceof ApiError ? err.detail : "Failed to update page size.");
      }
    } finally {
      if (reqId === runsReqSeqRef.current) {
        setRunsBusy(false);
      }
    }
  }

  async function handleNextRunsPage() {
    if (!runsNextCursor) return;
    const reqId = ++runsReqSeqRef.current;
    setRunsBusy(true);
    setError(null);
    try {
      const next = await api.listRuns(pageSize, runsNextCursor);
      if (reqId === runsReqSeqRef.current) {
        setRuns(next.items);
        setRunsNextCursor(next.next_cursor);
      }
    } catch (err) {
      if (reqId === runsReqSeqRef.current) {
        setError(err instanceof ApiError ? err.detail : "Failed to load next page.");
      }
    } finally {
      if (reqId === runsReqSeqRef.current) {
        setRunsBusy(false);
      }
    }
  }

  async function handleResetRunsPage() {
    const reqId = ++runsReqSeqRef.current;
    setRunsBusy(true);
    setError(null);
    try {
      const first = await api.listRuns(pageSize);
      if (reqId === runsReqSeqRef.current) {
        setRuns(first.items);
        setRunsNextCursor(first.next_cursor);
      }
    } catch (err) {
      if (reqId === runsReqSeqRef.current) {
        setError(err instanceof ApiError ? err.detail : "Failed to reload runs.");
      }
    } finally {
      if (reqId === runsReqSeqRef.current) {
        setRunsBusy(false);
      }
    }
  }

  function handleSignedOut() {
    setMe(null);
    setProjects([]);
    setApiKeys([]);
    setDatasets([]);
    setRuns([]);
    setRunsNextCursor(null);
    setTab("overview");
  }

  const themeToggle = (
    <button
      type="button"
      className="btn"
      onClick={() => setTheme((prev) => (prev === "light" ? "dark" : "light"))}
      aria-label={theme === "light" ? "Switch to dark theme" : "Switch to light theme"}
    >
      {theme === "light" ? "Dark theme" : "Light theme"}
    </button>
  );

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            EG
          </span>
          <span>EvalGate</span>
        </div>
        <div className="header-actions">{themeToggle}</div>
      </header>

      {loading ? (
        <main className="main-content">
          <section className="panel" aria-live="polite">
            Loading workspace...
          </section>
        </main>
      ) : !me ? (
        <AuthView onAuthenticated={() => loadWorkspace(pageSize)} />
      ) : (
        <>
          <nav className="nav-bar" aria-label="Primary">
            {(
              [
                ["overview", "Overview"],
                ["datasets", "Datasets & Runs"],
                ["compare", "Compare"],
                ["account", "Account"],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                className="nav-tab"
                aria-current={tab === id ? "page" : undefined}
                onClick={() => setTab(id)}
              >
                {label}
              </button>
            ))}
          </nav>

          <main className="main-content">
            {error && (
              <div className="banner banner-error" role="alert">
                {error}
              </div>
            )}

            {tab === "overview" && (
              <OverviewKeysPanel
                projects={projects}
                apiKeys={apiKeys}
                runsCount={runs.length}
                isOwner={me.role === "owner"}
                onRefresh={() => loadWorkspace(pageSize)}
                onGoDatasets={() => setTab("datasets")}
              />
            )}

            {tab === "datasets" && (
              <DatasetsRunsPanel
                projects={projects}
                datasets={datasets}
                runs={runs}
                runsNextCursor={runsNextCursor}
                runsBusy={runsBusy}
                pageSize={pageSize}
                onChangePageSize={handleChangePageSize}
                onNextRunsPage={handleNextRunsPage}
                onResetRunsPage={handleResetRunsPage}
                onRefresh={() => loadWorkspace(pageSize)}
              />
            )}

            {tab === "compare" && <ComparePanel runs={runs} />}

            {tab === "account" && <AccountPanel me={me} onSignedOut={handleSignedOut} />}
          </main>
        </>
      )}
    </div>
  );
}
