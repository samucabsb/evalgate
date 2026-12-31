import { FormEvent, useState } from "react";
import { ApiError, type ApiKeyResponse, type ProjectResponse, api } from "../api/client";
import { StatusBadge } from "./StatusBadge";

interface OverviewKeysPanelProps {
  projects: ProjectResponse[];
  apiKeys: ApiKeyResponse[];
  runsCount: number;
  isOwner: boolean;
  onRefresh: () => Promise<void>;
  onGoDatasets: () => void;
}

export function OverviewKeysPanel({
  projects,
  apiKeys,
  runsCount,
  isOwner,
  onRefresh,
  onGoDatasets,
}: OverviewKeysPanelProps) {
  const [slug, setSlug] = useState("");
  const [name, setName] = useState("");
  const [role, setRole] = useState<"editor" | "viewer">("editor");
  const [live, setLive] = useState(false);
  const [createdPlaintext, setCreatedPlaintext] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function handleCreateProject(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.createProject({ slug, name });
      setSlug("");
      setName("");
      setNotice("Project created.");
      await onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Could not create project.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateKey(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const created = await api.createApiKey({ role, live });
      setCreatedPlaintext(created.api_key);
      setNotice("API key created. Copy it now — it will not be shown again.");
      await onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Could not create API key.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRevoke(keyId: string) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.revokeApiKey(keyId);
      setNotice("API key revoked.");
      await onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Could not revoke API key.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack">
      <section className="kpi-grid" aria-label="Workspace summary">
        <div className="kpi-card">
          <div className="kpi-label">Projects</div>
          <div className="kpi-value">{projects.length}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Active API keys</div>
          <div className="kpi-value">{apiKeys.filter((k) => !k.revoked_at).length}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Loaded runs</div>
          <div className="kpi-value">{runsCount}</div>
        </div>
      </section>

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

      {createdPlaintext && (
        <div className="banner banner-caution stack" role="alert">
          <strong>Save this key now — it is shown only once:</strong>
          <code className="mono">{createdPlaintext}</code>
          <div className="row-actions">
            <button type="button" className="btn" onClick={() => setCreatedPlaintext(null)}>
              Dismiss key
            </button>
          </div>
        </div>
      )}

      <div className="grid-2">
        <section className="panel stack" aria-labelledby="projects-heading">
          <h2 id="projects-heading">Projects</h2>
          {projects.length === 0 ? (
            <div className="empty-state stack">
              <p className="muted" style={{ margin: 0 }}>
                No projects yet. Create your first project to organize datasets and runs.
              </p>
            </div>
          ) : (
            <div className="table-wrap" tabIndex={0} role="region" aria-label="Projects table">
              <table>
                <thead>
                  <tr>
                    <th>Name</th>
                    <th>Slug</th>
                  </tr>
                </thead>
                <tbody>
                  {projects.map((p) => (
                    <tr key={p.id}>
                      <td>{p.name}</td>
                      <td className="mono">{p.slug}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <form className="stack" onSubmit={handleCreateProject}>
            <div className="field">
              <label htmlFor="proj-name">Project name</label>
              <input id="proj-name" required value={name} onChange={(e) => setName(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="proj-slug">Project slug</label>
              <input
                id="proj-slug"
                required
                pattern="^[a-z0-9][a-z0-9-]*$"
                placeholder="rag-support"
                value={slug}
                onChange={(e) => setSlug(e.target.value)}
              />
            </div>
            <div className="row-actions">
              <button type="submit" className="btn btn-primary" disabled={busy}>
                Create project
              </button>
              {projects.length > 0 && (
                <button type="button" className="btn" onClick={onGoDatasets}>
                  Go to datasets
                </button>
              )}
            </div>
          </form>
        </section>

        <section className="panel stack" aria-labelledby="keys-heading">
          <h2 id="keys-heading">API Keys</h2>
          {!isOwner ? (
            <p className="muted">Only workspace owners can manage API keys.</p>
          ) : (
            <>
              <form className="stack" onSubmit={handleCreateKey}>
                <div className="field">
                  <label htmlFor="key-role">Key role</label>
                  <select
                    id="key-role"
                    value={role}
                    onChange={(e) => setRole(e.target.value as "editor" | "viewer")}
                  >
                    <option value="editor">Editor (create datasets & runs)</option>
                    <option value="viewer">Viewer (read & compare only)</option>
                  </select>
                </div>
                <label className="row-actions" style={{ fontSize: "0.9rem" }}>
                  <input
                    type="checkbox"
                    style={{ width: "auto" }}
                    checked={live}
                    onChange={(e) => setLive(e.target.checked)}
                  />
                  Mark as live key prefix
                </label>
                <button type="submit" className="btn btn-primary" disabled={busy}>
                  Create API key
                </button>
              </form>

              {apiKeys.length === 0 ? (
                <p className="muted">No API keys created yet.</p>
              ) : (
                <div className="table-wrap" tabIndex={0} role="region" aria-label="API keys table">
                  <table>
                    <thead>
                      <tr>
                        <th>Prefix</th>
                        <th>Role</th>
                        <th>Status</th>
                        <th>Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {apiKeys.map((k) => (
                        <tr key={k.id}>
                          <td className="mono">{k.prefix}</td>
                          <td>{k.role}</td>
                          <td>
                            <StatusBadge value={k.revoked_at ? "Revoked" : "Active"} />
                          </td>
                          <td>
                            {!k.revoked_at && (
                              <button
                                type="button"
                                className="btn btn-danger"
                                disabled={busy}
                                onClick={() => void handleRevoke(k.id)}
                              >
                                Revoke
                              </button>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </section>
      </div>
    </div>
  );
}
