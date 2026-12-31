import { FormEvent, useState } from "react";
import { ApiError, api } from "../api/client";

interface AuthViewProps {
  onAuthenticated: () => Promise<void>;
}

export function AuthView({ onAuthenticated }: AuthViewProps) {
  const [mode, setMode] = useState<"register" | "login">("register");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [orgSlug, setOrgSlug] = useState("");
  const [orgName, setOrgName] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      if (mode === "register") {
        await api.register({ email, password, org_slug: orgSlug, org_name: orgName });
      } else {
        await api.login({ email, password });
      }
      await onAuthenticated();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Could not complete authentication.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="auth-wrap">
      <section className="panel stack" aria-labelledby="auth-heading">
        <h1 id="auth-heading" style={{ margin: 0, fontSize: "1.4rem" }}>
          {mode === "register" ? "Create workspace" : "Sign in to EvalGate"}
        </h1>
        <p className="muted" style={{ margin: 0 }}>
          Compare baseline vs candidate evaluations with noise-aware gating.
        </p>

        <div className="row-actions" role="group" aria-label="Authentication mode">
          <button
            type="button"
            className={`btn ${mode === "register" ? "btn-primary" : ""}`}
            aria-pressed={mode === "register"}
            onClick={() => {
              setMode("register");
              setError(null);
            }}
          >
            Create workspace
          </button>
          <button
            type="button"
            className={`btn ${mode === "login" ? "btn-primary" : ""}`}
            aria-pressed={mode === "login"}
            onClick={() => {
              setMode("login");
              setError(null);
            }}
          >
            Sign in
          </button>
        </div>

        {error && (
          <div className="banner banner-error" role="alert">
            {error}
          </div>
        )}

        <form className="stack" onSubmit={handleSubmit}>
          <div className="field">
            <label htmlFor="auth-email">Work email</label>
            <input
              id="auth-email"
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>

          <div className="field">
            <label htmlFor="auth-password">Password</label>
            <input
              id="auth-password"
              type="password"
              required
              minLength={mode === "register" ? 12 : 1}
              autoComplete={mode === "register" ? "new-password" : "current-password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </div>

          {mode === "register" && (
            <>
              <div className="field">
                <label htmlFor="org-name">Workspace name</label>
                <input
                  id="org-name"
                  required
                  value={orgName}
                  onChange={(e) => setOrgName(e.target.value)}
                />
              </div>
              <div className="field">
                <label htmlFor="org-slug">Workspace URL slug</label>
                <input
                  id="org-slug"
                  required
                  pattern="^[a-z0-9][a-z0-9-]*$"
                  placeholder="acme-ai"
                  value={orgSlug}
                  onChange={(e) => setOrgSlug(e.target.value)}
                />
              </div>
            </>
          )}

          <button type="submit" className="btn btn-primary" disabled={submitting}>
            {submitting ? "Working..." : mode === "register" ? "Create workspace" : "Sign in"}
          </button>
        </form>
      </section>
    </main>
  );
}
