import type { RunResponse } from "../api/client";

interface RunHistoryTableProps {
  runs: RunResponse[];
  runsNextCursor: string | null;
  runsBusy: boolean;
  pageSize: number;
  onChangePageSize: (size: number) => Promise<void>;
  onNextRunsPage: () => Promise<void>;
  onResetRunsPage: () => Promise<void>;
}

export function RunHistoryTable({
  runs,
  runsNextCursor,
  runsBusy,
  pageSize,
  onChangePageSize,
  onNextRunsPage,
  onResetRunsPage,
}: RunHistoryTableProps) {
  return (
    <section className="panel stack" aria-labelledby="history-heading">
      <div className="panel-header">
        <h2 id="history-heading" style={{ margin: 0 }}>
          Run History
        </h2>
        <div className="row-actions">
          <label htmlFor="page-size" className="muted">
            Page size
          </label>
          <select
            id="page-size"
            style={{ width: "auto" }}
            value={pageSize}
            disabled={runsBusy}
            onChange={(e) => void onChangePageSize(Number(e.target.value))}
          >
            <option value={2}>2</option>
            <option value={10}>10</option>
            <option value={20}>20</option>
          </select>
        </div>
      </div>

      {runs.length === 0 ? (
        <div className="empty-state">
          <p className="muted" style={{ margin: 0 }}>
            No evaluations recorded yet.
          </p>
        </div>
      ) : (
        <div className="table-wrap" tabIndex={0} role="region" aria-label="Run history table">
          <table>
            <thead>
              <tr>
                <th>Run</th>
                <th>Cases</th>
                <th>Repeats</th>
                <th>Latency P95 (ms)</th>
                <th>Cost / task (USD)</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((r) => (
                <tr key={r.id}>
                  <td className="mono">{r.run_id}</td>
                  <td>{r.case_count}</td>
                  <td>{r.repeats}</td>
                  <td className="mono">{r.latency_p95_ms}</td>
                  <td className="mono">{r.usd_per_task}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="row-actions">
        <button
          type="button"
          className="btn"
          disabled={!runsNextCursor || runsBusy}
          onClick={() => void onNextRunsPage()}
        >
          Next page
        </button>
        <button
          type="button"
          className="btn"
          disabled={runsBusy}
          onClick={() => void onResetRunsPage()}
        >
          First page
        </button>
      </div>
    </section>
  );
}
