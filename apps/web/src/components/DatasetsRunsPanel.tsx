import { FormEvent, useState } from "react";
import {
  ApiError,
  type DatasetResponse,
  type ProjectResponse,
  type RunResponse,
  api,
} from "../api/client";
import { RunHistoryTable } from "./RunHistoryTable";

interface DatasetsRunsPanelProps {
  projects: ProjectResponse[];
  datasets: DatasetResponse[];
  runs: RunResponse[];
  runsNextCursor: string | null;
  runsBusy: boolean;
  pageSize: number;
  onChangePageSize: (size: number) => Promise<void>;
  onNextRunsPage: () => Promise<void>;
  onResetRunsPage: () => Promise<void>;
  onRefresh: () => Promise<void>;
}

const DEFAULT_CASES_JSON = JSON.stringify(
  [
    { case_id: "c1", query: "What is EvalGate?", relevant_doc_ids: ["doc-1"], evidence_ids: ["ev-1"] },
    { case_id: "c2", query: "Why measure noise?", relevant_doc_ids: ["doc-2"], evidence_ids: ["ev-2"] },
  ],
  null,
  2,
);
const DEFAULT_MANIFEST_SHA = "0".repeat(64);

export function DatasetsRunsPanel({
  projects,
  datasets,
  runs,
  runsNextCursor,
  runsBusy,
  pageSize,
  onChangePageSize,
  onNextRunsPage,
  onResetRunsPage,
  onRefresh,
}: DatasetsRunsPanelProps) {
  const [projectId, setProjectId] = useState(projects[0]?.id ?? "");
  const [dsName, setDsName] = useState("");
  const [casesText, setCasesText] = useState(DEFAULT_CASES_JSON);
  const [datasetId, setDatasetId] = useState(datasets[0]?.id ?? "");
  const [runId, setRunId] = useState("");
  const [repeats, setRepeats] = useState(2);
  const [seed, setSeed] = useState(42);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const effectiveProjectId = projectId || projects[0]?.id || "";
  const effectiveDatasetId = datasetId || datasets[0]?.id || "";

  async function handleCreateDataset(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const parsed = JSON.parse(casesText) as Array<{
        case_id: string;
        query: string;
        relevant_doc_ids?: string[];
        evidence_ids?: string[];
        expected_schema?: [string, string][];
      }>;
      const created = await api.createDataset({
        project_id: effectiveProjectId,
        name: dsName,
        cases: parsed.map((c) => ({
          case_id: c.case_id,
          query: c.query,
          relevant_doc_ids: c.relevant_doc_ids ?? [],
          evidence_ids: c.evidence_ids ?? [],
          expected_schema: c.expected_schema ?? [],
        })),
      });
      setDsName("");
      setDatasetId(created.id);
      await onRefresh();
      setNotice(`Dataset "${created.name}" created.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Check your dataset cases JSON and try again.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRunEval(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const created = await api.createRun({
        dataset_id: effectiveDatasetId,
        run_id: runId,
        manifest_sha256: DEFAULT_MANIFEST_SHA,
        provider: "stub",
        repeats,
        seed,
        k: 5,
        failure_rate: "0",
      });
      setRunId("");
      await onRefresh();
      setNotice(`Evaluation "${created.run_id}" completed.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Could not run evaluation.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack">
      {error && (
        <div className="banner banner-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="banner banner-success" role="status">
          {notice}
        </div>
      )}

      <div className="grid-2">
        <section className="panel stack" aria-labelledby="datasets-heading">
          <h2 id="datasets-heading">Datasets</h2>
          {projects.length === 0 ? (
            <p className="muted">Create a project on the Overview tab before adding datasets.</p>
          ) : (
            <form className="stack" onSubmit={handleCreateDataset}>
              <div className="field">
                <label htmlFor="ds-project">Project</label>
                <select id="ds-project" value={effectiveProjectId} onChange={(e) => setProjectId(e.target.value)}>
                  {projects.map((p) => (
                    <option key={p.id} value={p.id}>{p.name}</option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label htmlFor="ds-name">Dataset name</label>
                <input id="ds-name" required value={dsName} onChange={(e) => setDsName(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="ds-cases">Evaluation cases (JSON array)</label>
                <textarea id="ds-cases" rows={5} value={casesText} onChange={(e) => setCasesText(e.target.value)} className="mono" />
              </div>
              <button type="submit" className="btn btn-primary" disabled={busy}>
                Create dataset
              </button>
            </form>
          )}
        </section>

        <section className="panel stack" aria-labelledby="run-eval-heading">
          <h2 id="run-eval-heading">Run Evaluation</h2>
          {datasets.length === 0 ? (
            <p className="muted">Create a dataset first to start running evaluations.</p>
          ) : (
            <form className="stack" onSubmit={handleRunEval}>
              <div className="field">
                <label htmlFor="run-dataset">Dataset</label>
                <select id="run-dataset" value={effectiveDatasetId} onChange={(e) => setDatasetId(e.target.value)}>
                  {datasets.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name} ({d.case_count} cases)
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label htmlFor="run-id">Run label</label>
                <input id="run-id" required placeholder="baseline-v1" value={runId} onChange={(e) => setRunId(e.target.value)} />
              </div>
              <div className="grid-2">
                <div className="field">
                  <label htmlFor="run-repeats">Repeats (1–5)</label>
                  <input id="run-repeats" type="number" min={1} max={5} value={repeats} onChange={(e) => setRepeats(Number(e.target.value))} />
                </div>
                <div className="field">
                  <label htmlFor="run-seed">Seed</label>
                  <input id="run-seed" type="number" value={seed} onChange={(e) => setSeed(Number(e.target.value))} />
                </div>
              </div>
              <button type="submit" className="btn btn-primary" disabled={busy}>
                Run evaluation
              </button>
            </form>
          )}
        </section>
      </div>

      <RunHistoryTable
        runs={runs}
        runsNextCursor={runsNextCursor}
        runsBusy={runsBusy}
        pageSize={pageSize}
        onChangePageSize={onChangePageSize}
        onNextRunsPage={onNextRunsPage}
        onResetRunsPage={onResetRunsPage}
      />
    </div>
  );
}
