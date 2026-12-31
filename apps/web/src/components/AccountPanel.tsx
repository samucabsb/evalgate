import { useState } from "react";
import { ApiError, type MeResponse, api } from "../api/client";

interface AccountPanelProps {
  me: MeResponse;
  onSignedOut: () => void;
}

export function AccountPanel({ me, onSignedOut }: AccountPanelProps) {
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleLogout() {
    setBusy(true);
    setError(null);
    try {
      await api.logout();
      onSignedOut();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Could not sign out.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete() {
    setBusy(true);
    setError(null);
    try {
      await api.deleteMe();
      onSignedOut();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setError(
          "You are the only owner of this workspace. Add another owner before deleting your account.",
        );
      } else {
        setError(err instanceof ApiError ? err.detail : "Could not delete account.");
      }
      setConfirming(false);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack">
      <section className="panel stack" aria-labelledby="account-heading">
        <h2 id="account-heading">Account</h2>
        <div className="grid-2">
          <div>
            <div className="muted">Email</div>
            <div>{me.email}</div>
          </div>
          <div>
            <div className="muted">Role</div>
            <div>{me.role}</div>
          </div>
        </div>
        <div className="row-actions">
          <button type="button" className="btn" disabled={busy} onClick={() => void handleLogout()}>
            Sign out
          </button>
        </div>
      </section>

      <section className="panel stack" aria-labelledby="delete-heading">
        <h2 id="delete-heading">Delete account (Data Erasure)</h2>
        <p className="muted" style={{ margin: 0 }}>
          Permanently erase your user account and active sessions. Workspaces require at least one
          remaining owner.
        </p>

        {error && (
          <div className="banner banner-error" role="alert">
            {error}
          </div>
        )}

        {!confirming ? (
          <div className="row-actions">
            <button
              type="button"
              className="btn btn-danger"
              disabled={busy}
              onClick={() => setConfirming(true)}
            >
              Delete my account
            </button>
          </div>
        ) : (
          <div className="banner banner-caution stack">
            <strong>Confirm permanent account deletion?</strong>
            <div className="row-actions">
              <button
                type="button"
                className="btn btn-danger"
                disabled={busy}
                onClick={() => void handleDelete()}
              >
                Confirm delete
              </button>
              <button type="button" className="btn" disabled={busy} onClick={() => setConfirming(false)}>
                Cancel
              </button>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
