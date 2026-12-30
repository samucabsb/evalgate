"""Immutable UTF-8/LF JSON and Markdown report serialization and loaders."""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from evalgate.application.use_cases import ComparisonReport, RunArtifact
from evalgate.domain.gate import CaseOutcome
from evalgate.domain.models import (
    CostReport,
    DomainValidationError,
    RatchetPolicy,
    format_decimal,
    quantize_decimal,
)
from evalgate.infrastructure.integrity import IntegrityError, canonicalize_utf8_lf


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"non-RFC 8259 JSON constant: {token}")


def _load_json_object(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise IntegrityError(f"file not found: {path}")
    text = canonicalize_utf8_lf(path.read_bytes())
    try:
        parsed = json.loads(text, parse_constant=_reject_json_constant)
    except (json.JSONDecodeError, ValueError) as exc:
        raise IntegrityError(f"invalid JSON in {path.name}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise IntegrityError(f"JSON root must be an object: {path.name}")
    return parsed


def _parse_decimal(value: Any, field_name: str) -> Decimal:
    if isinstance(value, (bool, float)):
        raise IntegrityError(f"{field_name} must be a decimal string or int, not {type(value)}")
    try:
        return quantize_decimal(Decimal(str(value)))
    except (InvalidOperation, DomainValidationError) as exc:
        raise IntegrityError(f"invalid decimal for {field_name}: {exc}") from exc


def write_immutable_text(path: Path, content: str) -> Path:
    """Write UTF-8/LF text atomically, refusing to overwrite existing files."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "x", encoding="utf-8", newline="\n") as handle:
        handle.write(content)
    return path


def run_artifact_to_json(artifact: RunArtifact) -> str:
    """Serialize RunArtifact as strict canonical JSON with 6dp Decimal strings (G-07)."""
    payload = {
        "run_id": artifact.run_id,
        "provider": artifact.provider,
        "dataset_sha256": artifact.dataset_sha256,
        "manifest_sha256": artifact.manifest_sha256,
        "created_at": artifact.created_at.isoformat(),
        "repeats": artifact.repeats,
        "seed": artifact.seed,
        "case_count": artifact.case_count,
        "latency_p50_ms": format_decimal(artifact.latency_p50_ms),
        "latency_p95_ms": format_decimal(artifact.latency_p95_ms),
        "cost_report": artifact.cost_report.to_dict(),
        "metric_samples": {
            name: [format_decimal(val) for val in vals]
            for name, vals in sorted(artifact.metric_samples.items())
        },
        "case_outcomes": [
            {"case_id": outcome.case_id, "passed": outcome.passed}
            for outcome in artifact.case_outcomes
        ],
    }
    return json.dumps(payload, indent=2, allow_nan=False) + "\n"


def load_run_artifact(path: Path) -> RunArtifact:
    """Load and validate a serialized RunArtifact JSON file."""
    data = _load_json_object(path)
    cost = data["cost_report"]
    raw_cost_ok = cost["cost_per_successful_task"]
    cost_report = CostReport(
        task_count=int(cost["task_count"]),
        succeeded_tasks=int(cost["succeeded_tasks"]),
        tokens_in=int(cost["tokens_in"]),
        tokens_out=int(cost["tokens_out"]),
        cached_tokens=int(cost["cached_tokens"]),
        cache_hit_ratio=_parse_decimal(cost["cache_hit_ratio"], "cache_hit_ratio"),
        total_usd=_parse_decimal(cost["total_usd"], "total_usd"),
        usd_per_task=_parse_decimal(cost["usd_per_task"], "usd_per_task"),
        cost_per_successful_task=(
            None if raw_cost_ok is None else _parse_decimal(raw_cost_ok, "cost_per_successful_task")
        ),
    )
    metric_samples = {
        str(name): tuple(_parse_decimal(v, f"metric_samples.{name}") for v in vals)
        for name, vals in data["metric_samples"].items()
    }
    case_outcomes = tuple(
        CaseOutcome(case_id=item["case_id"], passed=item["passed"])
        for item in data["case_outcomes"]
    )
    return RunArtifact(
        run_id=str(data["run_id"]),
        provider=str(data["provider"]),
        dataset_sha256=str(data["dataset_sha256"]),
        manifest_sha256=str(data["manifest_sha256"]),
        created_at=datetime.fromisoformat(str(data["created_at"])),
        repeats=int(data["repeats"]),
        seed=int(data["seed"]),
        case_count=int(data["case_count"]),
        latency_p50_ms=_parse_decimal(data["latency_p50_ms"], "latency_p50_ms"),
        latency_p95_ms=_parse_decimal(data["latency_p95_ms"], "latency_p95_ms"),
        cost_report=cost_report,
        metric_samples=metric_samples,
        case_outcomes=case_outcomes,
    )


def load_ratchet_policy(path: Path) -> RatchetPolicy:
    """Load a RatchetPolicy JSON file without mutating it (G-03)."""
    data = _load_json_object(path)
    thresholds = tuple(
        (str(k), _parse_decimal(v, f"thresholds.{k}"))
        for k, v in data.get("thresholds", {}).items()
    )
    known_floor = tuple(
        (str(k), _parse_decimal(v, f"known_floor.{k}"))
        for k, v in data.get("known_floor", {}).items()
    )
    known_failure = tuple(str(c) for c in data.get("known_failure", []))
    lower_is_better = tuple(str(m) for m in data.get("lower_is_better", []))
    return RatchetPolicy(
        thresholds=thresholds,
        known_floor=known_floor,
        known_failure=known_failure,
        lower_is_better=lower_is_better,
    )


def render_run_markdown(artifact: RunArtifact) -> str:
    """Render a concise Markdown summary for a single evaluation run."""
    cost_ok = (
        "N/A"
        if artifact.cost_report.cost_per_successful_task is None
        else f"${format_decimal(artifact.cost_report.cost_per_successful_task)}"
    )
    lines = [
        f"# EvalGate Run: `{artifact.run_id}`",
        "",
        f"- **Provider:** `{artifact.provider}`",
        f"- **Dataset SHA-256:** `{artifact.dataset_sha256}`",
        f"- **Manifest SHA-256:** `{artifact.manifest_sha256}`",
        f"- **Repeats / Seed:** `{artifact.repeats}` / `{artifact.seed}`",
        f"- **Latency P50 / P95:** `{format_decimal(artifact.latency_p50_ms)} ms` / "
        f"`{format_decimal(artifact.latency_p95_ms)} ms`",
        f"- **USD/task / Cost per success:** `${format_decimal(artifact.cost_report.usd_per_task)}`"
        f" / `{cost_ok}`",
        "",
    ]
    return "\n".join(lines)


def render_comparison_json(report: ComparisonReport) -> str:
    """Serialize ComparisonReport as strict JSON with 6dp Decimal strings (G-07)."""
    payload = {
        "status": report.decision.status.value,
        "exit_code": report.decision.exit_code,
        "baseline_run_id": report.baseline_run_id,
        "candidate_run_id": report.candidate_run_id,
        "baseline_dataset_sha256": report.baseline_dataset_sha256,
        "candidate_dataset_sha256": report.candidate_dataset_sha256,
        "dataset_mismatch": report.dataset_mismatch,
        "cost_delta_usd_per_task": format_decimal(report.cost_delta_usd_per_task),
        "latency_p95_delta_ms": format_decimal(report.latency_p95_delta_ms),
        "resolved_known_failures": list(report.decision.resolved_known_failures),
        "comparisons": [
            {
                "name": c.name,
                "baseline_mean": format_decimal(c.baseline.mean),
                "candidate_mean": format_decimal(c.candidate.mean),
                "delta": format_decimal(c.delta),
                "effective_noise_floor": (
                    None
                    if c.effective_noise_floor is None
                    else format_decimal(c.effective_noise_floor)
                ),
                "verdict": c.verdict.value,
            }
            for c in report.comparisons
        ],
        "findings": [
            {
                "name": f.name,
                "status": f.status.value,
                "verdict": f.verdict.value,
                "detail": f.detail,
            }
            for f in report.decision.findings
        ],
    }
    return json.dumps(payload, indent=2, allow_nan=False) + "\n"


def render_comparison_markdown(report: ComparisonReport) -> str:
    """Render a PR-ready Markdown comparison summary."""
    lines = [
        f"## EvalGate Comparison — `{report.decision.status.value}`",
        "",
        f"- **Baseline:** `{report.baseline_run_id}` (`{report.baseline_dataset_sha256[:12]}`)",
        f"- **Candidate:** `{report.candidate_run_id}` (`{report.candidate_dataset_sha256[:12]}`)",
        f"- **Cost delta (USD/task):** `{format_decimal(report.cost_delta_usd_per_task)}`",
        f"- **Latency P95 delta (ms):** `{format_decimal(report.latency_p95_delta_ms)}`",
        "",
        "| Metric | Baseline | Candidate | Delta | Noise Floor | Verdict |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for c in report.comparisons:
        noise = (
            "N/A" if c.effective_noise_floor is None else format_decimal(c.effective_noise_floor)
        )
        lines.append(
            f"| `{c.name}` | {format_decimal(c.baseline.mean)} | "
            f"{format_decimal(c.candidate.mean)} | {format_decimal(c.delta)} | "
            f"{noise} | `{c.verdict.value}` |"
        )
    if report.decision.findings:
        lines.extend(["", "### Findings"])
        lines.extend(
            f"- **[{f.status.value}]** `{f.name}` (`{f.verdict.value}`): {f.detail}"
            for f in report.decision.findings
        )
    return "\n".join(lines) + "\n"
