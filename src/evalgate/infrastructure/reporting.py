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
    PricingTable,
    RatchetPolicy,
    format_decimal,
    quantize_decimal,
)
from evalgate.infrastructure.integrity import (
    DEFAULT_MAX_ARTIFACT_BYTES,
    IntegrityError,
    canonicalize_utf8_lf,
)


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"non-RFC 8259 JSON constant: {token}")


def _load_json_object(
    path: Path,
    *,
    max_bytes: int = DEFAULT_MAX_ARTIFACT_BYTES,
) -> dict[str, Any]:
    if not path.is_file():
        raise IntegrityError(f"file not found: {path}")
    size = path.stat().st_size
    if size > max_bytes:
        raise IntegrityError(f"file exceeds max size limit ({size} > {max_bytes} bytes)")
    text = canonicalize_utf8_lf(path.read_bytes())
    try:
        parsed = json.loads(text, parse_constant=_reject_json_constant)
    except (json.JSONDecodeError, ValueError) as exc:
        raise IntegrityError(f"invalid JSON in {path.name}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise IntegrityError(f"JSON root must be an object: {path.name}")
    return parsed


def _require_key(mapping: dict[str, Any], key: str, context: str) -> Any:
    if key not in mapping:
        raise IntegrityError(f"missing required field '{key}' in {context}")
    return mapping[key]


def _require_str(value: Any, field_name: str) -> str:
    if not isinstance(value, str):
        raise IntegrityError(f"{field_name} must be a string, got {type(value).__name__}")
    return value


def _require_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise IntegrityError(f"{field_name} must be an int (not bool)")
    return value


def _require_bool(value: Any, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise IntegrityError(f"{field_name} must be a bool")
    return value


def _require_dict(value: Any, field_name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise IntegrityError(f"{field_name} must be a JSON object")
    return value


def _require_list(value: Any, field_name: str) -> list[Any]:
    if not isinstance(value, list):
        raise IntegrityError(f"{field_name} must be a JSON array")
    return value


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


def load_run_artifact(
    path: Path,
    *,
    max_bytes: int = DEFAULT_MAX_ARTIFACT_BYTES,
) -> RunArtifact:
    """Load and validate a serialized RunArtifact JSON file."""
    data = _load_json_object(path, max_bytes=max_bytes)
    ctx = path.name
    cost = _require_dict(_require_key(data, "cost_report", ctx), "cost_report")
    raw_cost_ok = _require_key(cost, "cost_per_successful_task", "cost_report")
    raw_created_at = _require_str(_require_key(data, "created_at", ctx), "created_at")
    try:
        created_at = datetime.fromisoformat(raw_created_at)
    except ValueError as exc:
        raise IntegrityError(f"invalid ISO timestamp for created_at: {exc}") from exc

    raw_samples = _require_dict(_require_key(data, "metric_samples", ctx), "metric_samples")
    metric_samples = {
        _require_str(name, "metric_samples key"): tuple(
            _parse_decimal(v, f"metric_samples.{name}")
            for v in _require_list(vals, f"metric_samples.{name}")
        )
        for name, vals in raw_samples.items()
    }

    raw_outcomes = _require_list(_require_key(data, "case_outcomes", ctx), "case_outcomes")
    outcomes: list[CaseOutcome] = []
    for idx, item in enumerate(raw_outcomes):
        obj = _require_dict(item, f"case_outcomes[{idx}]")
        cid = _require_str(_require_key(obj, "case_id", f"case_outcomes[{idx}]"), "case_id")
        passed = _require_bool(_require_key(obj, "passed", f"case_outcomes[{idx}]"), "passed")
        try:
            outcomes.append(CaseOutcome(case_id=cid, passed=passed))
        except DomainValidationError as exc:
            raise IntegrityError(f"invalid case_outcomes[{idx}]: {exc}") from exc

    try:
        cost_report = CostReport(
            task_count=_require_int(_require_key(cost, "task_count", "cost_report"), "task_count"),
            succeeded_tasks=_require_int(
                _require_key(cost, "succeeded_tasks", "cost_report"), "succeeded_tasks"
            ),
            tokens_in=_require_int(_require_key(cost, "tokens_in", "cost_report"), "tokens_in"),
            tokens_out=_require_int(_require_key(cost, "tokens_out", "cost_report"), "tokens_out"),
            cached_tokens=_require_int(
                _require_key(cost, "cached_tokens", "cost_report"), "cached_tokens"
            ),
            cache_hit_ratio=_parse_decimal(
                _require_key(cost, "cache_hit_ratio", "cost_report"), "cache_hit_ratio"
            ),
            total_usd=_parse_decimal(_require_key(cost, "total_usd", "cost_report"), "total_usd"),
            usd_per_task=_parse_decimal(
                _require_key(cost, "usd_per_task", "cost_report"), "usd_per_task"
            ),
            cost_per_successful_task=(
                None
                if raw_cost_ok is None
                else _parse_decimal(raw_cost_ok, "cost_per_successful_task")
            ),
        )
        return RunArtifact(
            run_id=_require_str(_require_key(data, "run_id", ctx), "run_id"),
            provider=_require_str(_require_key(data, "provider", ctx), "provider"),
            dataset_sha256=_require_str(
                _require_key(data, "dataset_sha256", ctx), "dataset_sha256"
            ),
            manifest_sha256=_require_str(
                _require_key(data, "manifest_sha256", ctx), "manifest_sha256"
            ),
            created_at=created_at,
            repeats=_require_int(_require_key(data, "repeats", ctx), "repeats"),
            seed=_require_int(_require_key(data, "seed", ctx), "seed"),
            case_count=_require_int(_require_key(data, "case_count", ctx), "case_count"),
            latency_p50_ms=_parse_decimal(
                _require_key(data, "latency_p50_ms", ctx), "latency_p50_ms"
            ),
            latency_p95_ms=_parse_decimal(
                _require_key(data, "latency_p95_ms", ctx), "latency_p95_ms"
            ),
            cost_report=cost_report,
            metric_samples=metric_samples,
            case_outcomes=tuple(outcomes),
        )
    except DomainValidationError as exc:
        raise IntegrityError(f"invalid run artifact {ctx}: {exc}") from exc


def load_pricing_table(
    path: Path,
    *,
    max_bytes: int = DEFAULT_MAX_ARTIFACT_BYTES,
) -> PricingTable:
    """Load strict Decimal-string per-1M-token pricing JSON (forbids floats/extra keys)."""
    raw = _load_json_object(path, max_bytes=max_bytes)
    expected_keys = ("input_per_1m", "cached_input_per_1m", "output_per_1m")
    extra = sorted(set(raw) - set(expected_keys))
    if extra:
        raise IntegrityError(f"unexpected pricing keys: {', '.join(extra)}")
    parsed: dict[str, Decimal] = {}
    for key in expected_keys:
        val = _require_str(_require_key(raw, key, path.name), key)
        try:
            parsed[key] = Decimal(val)
        except InvalidOperation as exc:
            raise IntegrityError(f"invalid Decimal string for '{key}': {val}") from exc
    try:
        return PricingTable(
            input_per_1m=parsed["input_per_1m"],
            cached_input_per_1m=parsed["cached_input_per_1m"],
            output_per_1m=parsed["output_per_1m"],
        )
    except DomainValidationError as exc:
        raise IntegrityError(f"invalid pricing table in {path.name}: {exc}") from exc


def load_ratchet_policy(
    path: Path,
    *,
    max_bytes: int = DEFAULT_MAX_ARTIFACT_BYTES,
) -> RatchetPolicy:
    """Load a RatchetPolicy JSON file without mutating it (G-03)."""
    data = _load_json_object(path, max_bytes=max_bytes)
    raw_thresholds = _require_dict(data.get("thresholds", {}), "thresholds")
    raw_floor = _require_dict(data.get("known_floor", {}), "known_floor")
    raw_failures = _require_list(data.get("known_failure", []), "known_failure")
    raw_lower = _require_list(data.get("lower_is_better", []), "lower_is_better")

    thresholds = tuple(
        (_require_str(k, "thresholds key"), _parse_decimal(v, f"thresholds.{k}"))
        for k, v in raw_thresholds.items()
    )
    known_floor = tuple(
        (_require_str(k, "known_floor key"), _parse_decimal(v, f"known_floor.{k}"))
        for k, v in raw_floor.items()
    )
    known_failure = tuple(_require_str(c, "known_failure item") for c in raw_failures)
    lower_is_better = tuple(_require_str(m, "lower_is_better item") for m in raw_lower)
    try:
        return RatchetPolicy(
            thresholds=thresholds,
            known_floor=known_floor,
            known_failure=known_failure,
            lower_is_better=lower_is_better,
        )
    except DomainValidationError as exc:
        raise IntegrityError(f"invalid ratchet policy {path.name}: {exc}") from exc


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
