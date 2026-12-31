import { FormEvent, useState } from "react";
import { ApiError, type CompareResponse, type RunResponse, api } from "../api/client";
import { StatusBadge } from "./StatusBadge";

interface ComparePanelProps {
  runs: RunResponse[];
}

function isRetrievalMetric(name: string): boolean {
  return name.startsWith("recall@") || name === "mrr" || name === "context_precision";
}

export function ComparePanel({ runs }: ComparePanelProps) {
  const [baselineId, setBaselineId] = useState(runs[0]?.run_id ?? "");
  const [candidateId, setCandidateId] = useState(runs[1]?.run_id ?? runs[0]?.run_id ?? "");
  const [allowMismatch, setAllowMismatch] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<CompareResponse | null>(null);

  const effectiveBaseline = baselineId || runs[0]?.run_id || "";
  const effectiveCandidate = candidateId || runs[1]?.run_id || runs[0]?.run_id || "";

  async function handleCompare(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const data = await api.compareRuns({
        baseline_run_id: effectiveBaseline,
        candidate_run_id: effectiveCandidate,
        lower_is_better: ["latency_p95_ms"],
        allow_dataset_mismatch: allowMismatch,
        strict_warn: false,
      });
      setResult(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Could not compare selected runs.");
    } finally {
      setBusy(false);
    }
  }

  const retrieval = result?.comparisons.filter((c) => isRetrievalMetric(c.name)) ?? [];
  const generation = result?.comparisons.filter((c) => !isRetrievalMetric(c.name)) ?? [];

  function renderMetricsTable(title: string, items: CompareResponse["comparisons"]) {
    return (
      <section className="panel stack" aria-label={title}>
        <h3>{title}</h3>
        {items.length === 0 ? (
          <p className="muted">No shared metrics in this section.</p>
        ) : (
          <div className="table-wrap" tabIndex={0} role="region" aria-label={`${title} table`}>
            <table className="compare-table">
              <thead>
                <tr>
                  <th>Metric</th>
                  <th>Baseline</th>
                  <th>Candidate</th>
                  <th>Delta</th>
                  <th>Noise floor</th>
                  <th>Assessment</th>
                </tr>
              </thead>
              <tbody>
                {items.map((m) => (
                  <tr key={m.name}>
                    <td data-label="Metric">
                      <span className="metric-name">
                        <span className="mono">{m.name}</span>
                        {m.name === "latency_p95_ms" && (
                          <span className="muted">(mean per-repeat P95)</span>
                        )}
                      </span>
                    </td>
                    <td className="mono" data-label="Baseline">
                      {m.baseline_mean}
                    </td>
                    <td className="mono" data-label="Candidate">
                      {m.candidate_mean}
                    </td>
                    <td className="mono" data-label="Delta">
                      {m.delta}
                    </td>
                    <td className="mono" data-label="Noise floor">
                      {m.effective_noise_floor ?? "N/A"}
                    </td>
                    <td data-label="Assessment">
                      <StatusBadge value={m.verdict} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    );
  }

  return (
    <div className="stack">
      <section className="panel stack" aria-labelledby="compare-heading">
        <h2 id="compare-heading">Baseline vs Candidate</h2>
        {runs.length === 0 ? (
          <p className="muted">Run at least one evaluation to compare results.</p>
        ) : (
          <form className="stack" onSubmit={handleCompare}>
            <div className="grid-2">
              <div className="field">
                <label htmlFor="cmp-base">Baseline (champion)</label>
                <select
                  id="cmp-base"
                  value={effectiveBaseline}
                  onChange={(e) => setBaselineId(e.target.value)}
                >
                  {runs.map((r) => (
                    <option key={r.id} value={r.run_id}>
                      {r.run_id} ({r.repeats}x)
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label htmlFor="cmp-cand">Candidate (challenger)</label>
                <select
                  id="cmp-cand"
                  value={effectiveCandidate}
                  onChange={(e) => setCandidateId(e.target.value)}
                >
                  {runs.map((r) => (
                    <option key={r.id} value={r.run_id}>
                      {r.run_id} ({r.repeats}x)
                    </option>
                  ))}
                </select>
              </div>
            </div>
            <label className="row-actions" style={{ fontSize: "0.9rem" }}>
              <input
                type="checkbox"
                style={{ width: "auto" }}
                checked={allowMismatch}
                onChange={(e) => setAllowMismatch(e.target.checked)}
              />
              Allow dataset mismatch (emits WARN)
            </label>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              Compare runs
            </button>
          </form>
        )}
      </section>

      {error && (
        <div className="banner banner-error" role="alert">
          {error}
        </div>
      )}

      {result && (
        <div className="stack">
          <section className="panel stack" aria-label="Gate summary">
            <div className="panel-header" style={{ marginBottom: 0 }}>
              <h3 style={{ margin: 0 }}>Gate decision</h3>
              <StatusBadge value={result.status} />
            </div>
            <div className="kpi-grid">
              <div className="kpi-card">
                <div className="kpi-label">Cost delta (USD/task)</div>
                <div className="kpi-value mono">{result.cost_delta_usd_per_task}</div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">Global P95 delta (ms)</div>
                <div className="kpi-value mono">{result.latency_p95_delta_ms}</div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">Dataset match</div>
                <div className="kpi-value">{result.dataset_mismatch ? "Mismatch" : "Verified"}</div>
              </div>
            </div>
          </section>

          {renderMetricsTable("Retrieval Metrics", retrieval)}
          {renderMetricsTable("Generation & Latency Metrics", generation)}

          {result.findings.length > 0 && (
            <section className="panel stack" aria-label="Findings">
              <h3>Findings</h3>
              <ul style={{ margin: 0, paddingLeft: "1.2rem" }}>
                {result.findings.map((f, idx) => (
                  <li key={`${f.name}-${idx}`}>
                    <strong>{f.name}</strong> — <StatusBadge value={f.status} /> {f.detail}
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      )}
    </div>
  );
}
