"""GitHub PR webhook HMAC-SHA256 verification, comment formatting, and httpx reporter."""

from __future__ import annotations

import hashlib
import hmac

import httpx


def verify_github_signature(body: bytes, signature_header: str | None, secret: str) -> bool:
    """Verify X-Hub-Signature-256 against raw body bytes in constant time."""
    if not secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.strip())


def format_pr_comment(
    *,
    status: str,
    baseline_run_id: str,
    candidate_run_id: str,
    cost_delta_usd_per_task: str,
    latency_p95_delta_ms: str,
    note: str = "",
) -> str:
    """Render a concise, objective EvalGate delta summary comment for a GitHub PR."""
    lines = [
        f"### EvalGate Gate: **{status}**",
        "",
        "| Field | Value |",
        "| --- | --- |",
        f"| Comparison | `{baseline_run_id}` → `{candidate_run_id}` |",
        f"| Cost delta (`USD/task`) | `{cost_delta_usd_per_task}` |",
        f"| Latency `P95` delta (`ms`) | `{latency_p95_delta_ms}` |",
    ]
    if note:
        lines.extend(["", f"Note: {note}"])
    return "\n".join(lines) + "\n"


class GitHubPRReporter:
    """Minimal async GitHub Issues/PR comment client with explicit timeout."""

    def __init__(
        self,
        *,
        token: str,
        api_base: str = "https://api.github.com",
        timeout_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._token = token
        self._api_base = api_base.rstrip("/")
        self._timeout = timeout_seconds
        self._transport = transport

    async def post_pr_comment(self, *, repo_full_name: str, pr_number: int, body: str) -> int:
        url = f"{self._api_base}/repos/{repo_full_name}/issues/{pr_number}/comments"
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            resp = await client.post(url, headers=headers, json={"body": body})
            resp.raise_for_status()
            return resp.status_code
