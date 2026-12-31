"""Tenant-scoped datasets, eval runs, cursor pagination, and noise-aware comparison routes."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Mapping, Sequence
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from evalgate.api.auth import AuthContext
from evalgate.api.deps import ApiProblem, get_db_session, require_roles
from evalgate.application.use_cases import (
    ComparisonReport,
    RunArtifact,
    compare_run_artifacts,
    execute_eval_run,
)
from evalgate.domain.drift import DEFAULT_MIN_SAMPLE_SIZE, compute_psi
from evalgate.domain.gate import CaseOutcome
from evalgate.domain.models import (
    CostReport,
    DomainValidationError,
    EvalCase,
    RatchetPolicy,
    format_decimal,
    require_finite_decimal,
)
from evalgate.domain.statistics import compute_noise_floor
from evalgate.infrastructure.db.models import (
    EvalDatasetRow,
    EvalRunRow,
    MetricSnapshotRow,
    ProjectRow,
)
from evalgate.infrastructure.db.repositories import (
    CursorError,
    DuplicateRunError,
    TenantRepository,
)
from evalgate.infrastructure.integrity import compute_canonical_sha256
from evalgate.infrastructure.outbox import OutboxRepository
from evalgate.infrastructure.stub_provider import StubProvider

router = APIRouter(prefix="/v1", tags=["evals"])
MAX_DATASET_CASES = 100
MAX_RUN_REPEATS = 5
MAX_K = 20
_RUN_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_SHA256_RE = re.compile(r"[0-9a-f]{64}")


class EvalCasePayload(BaseModel):
    """Dataset case schema omitting custom regex fields (blocked in Phase 2 per Q2a)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    case_id: str = Field(min_length=1, max_length=128)
    query: str = Field(min_length=1, max_length=8000)
    relevant_doc_ids: tuple[str, ...] = ()
    evidence_ids: tuple[str, ...] = ()
    expected_schema: tuple[tuple[str, str], ...] = ()


class CreateDatasetRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    project_id: UUID
    name: str = Field(min_length=1, max_length=120)
    cases: list[EvalCasePayload] = Field(min_length=1, max_length=MAX_DATASET_CASES)


class CreateRunRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    dataset_id: UUID
    run_id: str
    manifest_sha256: str
    provider: Literal["stub"] = "stub"
    repeats: int = Field(default=1, ge=1, le=MAX_RUN_REPEATS)
    seed: int = 42
    k: int = Field(default=5, ge=1, le=MAX_K)
    failure_rate: Decimal = Field(default=Decimal("0"), ge=Decimal("0"), le=Decimal("1"))

    @field_validator("run_id")
    @classmethod
    def _validate_run_id(cls, value: str) -> str:
        if not _RUN_ID_RE.fullmatch(value):
            raise ValueError("invalid run_id format")
        return value

    @field_validator("manifest_sha256")
    @classmethod
    def _validate_sha256(cls, value: str) -> str:
        if not _SHA256_RE.fullmatch(value):
            raise ValueError("manifest_sha256 must be 64 lowercase hex chars")
        return value


class CompareRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    baseline_run_id: str = Field(min_length=1, max_length=64)
    candidate_run_id: str = Field(min_length=1, max_length=64)
    thresholds: dict[str, str | Decimal] = Field(default_factory=dict)
    known_floor: dict[str, str | Decimal] = Field(default_factory=dict)
    known_failure: list[str] = Field(default_factory=list)
    lower_is_better: list[str] = Field(default_factory=list)
    allow_dataset_mismatch: bool = False
    strict_warn: bool = False


class DriftRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    expected_counts: list[int] = Field(min_length=2, max_length=200)
    actual_counts: list[int] = Field(min_length=2, max_length=200)
    min_sample_size: int = Field(default=DEFAULT_MIN_SAMPLE_SIZE, ge=1)


class DatasetResponse(BaseModel):
    id: str
    project_id: str
    name: str
    content_sha256: str
    case_count: int
    created_at: str


class DatasetListResponse(BaseModel):
    items: list[DatasetResponse]
    next_cursor: str | None


class RunMetricResponse(BaseModel):
    name: str
    samples: list[str]
    mean: str
    noise_floor: str | None


class RunResponse(BaseModel):
    id: str
    project_id: str
    dataset_id: str
    run_id: str
    provider: str
    manifest_sha256: str
    repeats: int
    seed: int
    case_count: int
    tokens_in: int
    tokens_out: int
    cached_tokens: int
    cache_hit_ratio: str
    latency_p50_ms: str
    latency_p95_ms: str
    total_usd: str
    usd_per_task: str
    cost_per_success_usd: str | None
    metrics: list[RunMetricResponse]
    created_at: str


class RunListResponse(BaseModel):
    items: list[RunResponse]
    next_cursor: str | None


class AsyncRunResponse(BaseModel):
    job_id: str
    status: str
    run_id: str


class ComparisonMetricResponse(BaseModel):
    name: str
    baseline_mean: str
    candidate_mean: str
    delta: str
    effective_noise_floor: str | None
    verdict: str


class GateFindingResponse(BaseModel):
    name: str
    status: str
    verdict: str
    detail: str


class CompareResponse(BaseModel):
    baseline_run_id: str
    candidate_run_id: str
    baseline_dataset_sha256: str
    candidate_dataset_sha256: str
    dataset_mismatch: bool
    status: str
    exit_code: int
    cost_delta_usd_per_task: str
    latency_p95_delta_ms: str
    comparisons: list[ComparisonMetricResponse]
    findings: list[GateFindingResponse]
    resolved_known_failures: list[str]


class DriftResponse(BaseModel):
    psi: str | None
    status: str
    expected_total: int
    actual_total: int
    min_sample_size: int
    bin_count: int


def canonical_dataset_payload(cases: Sequence[EvalCasePayload]) -> tuple[list[dict[str, Any]], str]:
    """Serialize cases into canonical LF JSONL and compute its SHA-256 digest."""
    seen: set[str] = set()
    rows: list[dict[str, Any]] = []
    for case in cases:
        if case.case_id in seen:
            raise DomainValidationError(f"duplicate case_id '{case.case_id}'")
        seen.add(case.case_id)
        rows.append(
            {
                "case_id": case.case_id,
                "query": case.query,
                "relevant_doc_ids": list(case.relevant_doc_ids),
                "evidence_ids": list(case.evidence_ids),
                "expected_schema": [list(pair) for pair in case.expected_schema],
            }
        )
    lines = [json.dumps(row, sort_keys=True, separators=(",", ":")) for row in rows]
    raw = ("\n".join(lines) + "\n").encode("utf-8")
    return rows, compute_canonical_sha256(raw)


def parse_policy_decimals(raw: Mapping[str, str | Decimal]) -> tuple[tuple[str, Decimal], ...]:
    """Parse and strictly validate finite Decimal policy values."""
    items: list[tuple[str, Decimal]] = []
    for name, value in raw.items():
        try:
            dec = value if isinstance(value, Decimal) else Decimal(value)
        except InvalidOperation as exc:
            raise DomainValidationError(f"invalid decimal for '{name}'") from exc
        items.append((name, require_finite_decimal(dec, name, allow_negative=True)))
    return tuple(items)


def _to_domain_cases(raw_cases: Sequence[dict[str, Any]]) -> tuple[EvalCase, ...]:
    return tuple(
        EvalCase(
            case_id=str(item["case_id"]),
            query=str(item["query"]),
            relevant_doc_ids=tuple(str(x) for x in item.get("relevant_doc_ids", ())),
            evidence_ids=tuple(str(x) for x in item.get("evidence_ids", ())),
            expected_schema=tuple((str(k), str(t)) for k, t in item.get("expected_schema", ())),
        )
        for item in raw_cases
    )


def _snapshot_dicts(artifact: RunArtifact) -> list[dict[str, Any]]:
    snapshots: list[dict[str, Any]] = []
    for name, samples in sorted(artifact.metric_samples.items()):
        est = compute_noise_floor(samples)
        snapshots.append(
            {
                "metric_name": name,
                "samples_decimal_str": [format_decimal(v) for v in samples],
                "mean_value": est.mean,
                "noise_floor": est.noise_floor,
            }
        )
    return snapshots


def _serialize_run(row: EvalRunRow, snapshots: Sequence[MetricSnapshotRow]) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "project_id": str(row.project_id),
        "dataset_id": str(row.dataset_id),
        "run_id": row.run_id,
        "provider": row.provider,
        "manifest_sha256": row.manifest_sha256,
        "repeats": row.repeats,
        "seed": row.seed,
        "case_count": row.case_count,
        "tokens_in": row.tokens_in,
        "tokens_out": row.tokens_out,
        "cached_tokens": row.cached_tokens,
        "cache_hit_ratio": format_decimal(row.cache_hit_ratio),
        "latency_p50_ms": format_decimal(row.latency_p50_ms),
        "latency_p95_ms": format_decimal(row.latency_p95_ms),
        "total_usd": format_decimal(row.total_usd),
        "usd_per_task": format_decimal(row.usd_per_task),
        "cost_per_success_usd": (
            None if row.cost_per_success_usd is None else format_decimal(row.cost_per_success_usd)
        ),
        "metrics": [
            {
                "name": s.metric_name,
                "samples": s.samples_decimal_str,
                "mean": format_decimal(s.mean_value),
                "noise_floor": None if s.noise_floor is None else format_decimal(s.noise_floor),
            }
            for s in snapshots
        ],
        "created_at": row.created_at.isoformat(),
    }


def _row_to_artifact(
    row: EvalRunRow,
    dataset_sha256: str,
    snapshots: Sequence[MetricSnapshotRow],
) -> RunArtifact:
    task_count = row.case_count * row.repeats
    passed_cases = sum(1 for item in row.case_outcomes if bool(item.get("passed")))
    succeeded = (
        0
        if row.cost_per_success_usd is None
        else max(1, min(task_count, passed_cases * row.repeats))
    )
    cost_report = CostReport(
        task_count=task_count,
        succeeded_tasks=succeeded,
        tokens_in=row.tokens_in,
        tokens_out=row.tokens_out,
        cached_tokens=row.cached_tokens,
        cache_hit_ratio=row.cache_hit_ratio,
        total_usd=row.total_usd,
        usd_per_task=row.usd_per_task,
        cost_per_successful_task=row.cost_per_success_usd,
    )
    metric_samples = {
        s.metric_name: tuple(Decimal(v) for v in s.samples_decimal_str) for s in snapshots
    }
    outcomes = tuple(
        CaseOutcome(case_id=str(o["case_id"]), passed=bool(o["passed"])) for o in row.case_outcomes
    )
    return RunArtifact(
        run_id=row.run_id,
        provider=row.provider,
        dataset_sha256=dataset_sha256,
        manifest_sha256=row.manifest_sha256,
        created_at=row.created_at,
        repeats=row.repeats,
        seed=row.seed,
        case_count=row.case_count,
        latency_p50_ms=row.latency_p50_ms,
        latency_p95_ms=row.latency_p95_ms,
        cost_report=cost_report,
        metric_samples=metric_samples,
        case_outcomes=outcomes,
    )


def _serialize_comparison(report: ComparisonReport) -> dict[str, Any]:
    return {
        "baseline_run_id": report.baseline_run_id,
        "candidate_run_id": report.candidate_run_id,
        "baseline_dataset_sha256": report.baseline_dataset_sha256,
        "candidate_dataset_sha256": report.candidate_dataset_sha256,
        "dataset_mismatch": report.dataset_mismatch,
        "status": str(report.decision.status),
        "exit_code": report.decision.exit_code,
        "cost_delta_usd_per_task": format_decimal(report.cost_delta_usd_per_task),
        "latency_p95_delta_ms": format_decimal(report.latency_p95_delta_ms),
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
                "verdict": str(c.verdict),
            }
            for c in report.comparisons
        ],
        "findings": [
            {"name": f.name, "status": str(f.status), "verdict": str(f.verdict), "detail": f.detail}
            for f in report.decision.findings
        ],
        "resolved_known_failures": list(report.decision.resolved_known_failures),
    }


@router.post("/datasets", status_code=201, response_model=DatasetResponse)
async def create_dataset(
    payload: CreateDatasetRequest,
    auth: AuthContext = Depends(require_roles("owner", "editor")),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> dict[str, Any]:
    proj = (
        await session.execute(
            select(ProjectRow.id).where(
                ProjectRow.id == payload.project_id, ProjectRow.org_id == auth.org_id
            )
        )
    ).scalar_one_or_none()
    if proj is None:
        raise ApiProblem(status=404, title="Not Found", detail="Project not found.")
    try:
        raw_cases, digest = canonical_dataset_payload(payload.cases)
    except DomainValidationError as exc:
        raise ApiProblem(status=422, title="Validation Error", detail=str(exc)) from exc
    row = await TenantRepository(session).create_dataset(
        org_id=auth.org_id,
        project_id=payload.project_id,
        name=payload.name,
        content_sha256=digest,
        cases_payload=raw_cases,
    )
    await session.commit()
    return {
        "id": str(row.id),
        "project_id": str(row.project_id),
        "name": row.name,
        "content_sha256": row.content_sha256,
        "case_count": len(raw_cases),
        "created_at": row.created_at.isoformat(),
    }


@router.get("/datasets", response_model=DatasetListResponse)
async def list_datasets(
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = Query(default=None),
    auth: AuthContext = Depends(require_roles("owner", "editor", "viewer")),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> dict[str, Any]:
    try:
        rows, next_cursor = await TenantRepository(session).list_datasets(
            auth.org_id, limit=limit, cursor=cursor
        )
    except CursorError as exc:
        raise ApiProblem(
            status=400, title="Bad Request", detail="Invalid pagination cursor."
        ) from exc
    return {
        "items": [
            {
                "id": str(r.id),
                "project_id": str(r.project_id),
                "name": r.name,
                "content_sha256": r.content_sha256,
                "case_count": len(r.cases_payload),
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
        "next_cursor": next_cursor,
    }


@router.post("/runs", status_code=201, response_model=RunResponse)
async def create_run(
    payload: CreateRunRequest,
    request: Request,
    auth: AuthContext = Depends(require_roles("owner", "editor")),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> dict[str, Any]:
    ds = (
        await session.execute(
            select(EvalDatasetRow).where(
                EvalDatasetRow.id == payload.dataset_id, EvalDatasetRow.org_id == auth.org_id
            )
        )
    ).scalar_one_or_none()
    if ds is None:
        raise ApiProblem(status=404, title="Not Found", detail="Dataset not found.")
    try:
        cases = _to_domain_cases(ds.cases_payload)
        provider = StubProvider(failure_rate=payload.failure_rate)
        artifact = await asyncio.to_thread(
            execute_eval_run,
            run_id=payload.run_id,
            provider_name=payload.provider,
            provider=provider,
            cases=cases,
            dataset_sha256=ds.content_sha256,
            manifest_sha256=payload.manifest_sha256,
            repeats=payload.repeats,
            seed=payload.seed,
            k=payload.k,
        )
    except DomainValidationError as exc:
        raise ApiProblem(status=422, title="Validation Error", detail=str(exc)) from exc

    cost = artifact.cost_report
    repo = TenantRepository(session)
    try:
        row = await repo.create_run(
            org_id=auth.org_id,
            project_id=ds.project_id,
            dataset_id=ds.id,
            run_id=artifact.run_id,
            provider=artifact.provider,
            manifest_sha256=artifact.manifest_sha256,
            repeats=artifact.repeats,
            seed=artifact.seed,
            case_count=artifact.case_count,
            tokens_in=cost.tokens_in,
            tokens_out=cost.tokens_out,
            cached_tokens=cost.cached_tokens,
            cache_hit_ratio=cost.cache_hit_ratio,
            latency_p50_ms=artifact.latency_p50_ms,
            latency_p95_ms=artifact.latency_p95_ms,
            total_usd=cost.total_usd,
            usd_per_task=cost.usd_per_task,
            cost_per_success_usd=cost.cost_per_successful_task,
            case_outcomes=[
                {"case_id": o.case_id, "passed": o.passed} for o in artifact.case_outcomes
            ],
            metric_snapshots=_snapshot_dicts(artifact),
            created_at=artifact.created_at,
        )
        await session.commit()
    except DuplicateRunError as exc:
        await session.rollback()
        raise ApiProblem(status=409, title="Conflict", detail="run_id already exists.") from exc

    snaps = (
        (
            await session.execute(
                select(MetricSnapshotRow)
                .where(MetricSnapshotRow.eval_run_id == row.id)
                .order_by(MetricSnapshotRow.metric_name)
            )
        )
        .scalars()
        .all()
    )
    request.app.state.metrics.record_eval_run(provider=artifact.provider, cost_usd=cost.total_usd)
    return _serialize_run(row, snaps)


@router.post("/runs/async", status_code=202, response_model=AsyncRunResponse)
async def enqueue_run(
    payload: CreateRunRequest,
    auth: AuthContext = Depends(require_roles("owner", "editor")),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> dict[str, str]:
    ds = (
        await session.execute(
            select(EvalDatasetRow.id).where(
                EvalDatasetRow.id == payload.dataset_id, EvalDatasetRow.org_id == auth.org_id
            )
        )
    ).scalar_one_or_none()
    if ds is None:
        raise ApiProblem(status=404, title="Not Found", detail="Dataset not found.")
    job = await OutboxRepository(session).enqueue_job(
        org_id=auth.org_id,
        job_type="eval_run",
        payload_json={
            "dataset_id": str(payload.dataset_id),
            "run_id": payload.run_id,
            "manifest_sha256": payload.manifest_sha256,
            "repeats": payload.repeats,
            "seed": payload.seed,
            "k": payload.k,
            "failure_rate": str(payload.failure_rate),
        },
    )
    job_id = str(job.id)
    await session.commit()
    return {"job_id": job_id, "status": "pending", "run_id": payload.run_id}


@router.get("/runs", response_model=RunListResponse)
async def list_runs(
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = Query(default=None),
    auth: AuthContext = Depends(require_roles("owner", "editor", "viewer")),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> dict[str, Any]:
    try:
        rows, next_cursor = await TenantRepository(session).list_runs(
            auth.org_id, limit=limit, cursor=cursor
        )
    except CursorError as exc:
        raise ApiProblem(
            status=400, title="Bad Request", detail="Invalid pagination cursor."
        ) from exc
    snap_map: dict[UUID, list[MetricSnapshotRow]] = {r.id: [] for r in rows}
    if rows:
        snaps = (
            (
                await session.execute(
                    select(MetricSnapshotRow)
                    .where(MetricSnapshotRow.eval_run_id.in_(list(snap_map)))
                    .order_by(MetricSnapshotRow.metric_name)
                )
            )
            .scalars()
            .all()
        )
        for snap in snaps:
            snap_map[snap.eval_run_id].append(snap)
    return {
        "items": [_serialize_run(r, snap_map[r.id]) for r in rows],
        "next_cursor": next_cursor,
    }


@router.post("/compare", response_model=CompareResponse)
async def compare_runs(
    payload: CompareRequest,
    request: Request,
    auth: AuthContext = Depends(require_roles("owner", "editor", "viewer")),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> dict[str, Any]:
    repo = TenantRepository(session)
    base_row = await repo.get_run_by_run_id(auth.org_id, payload.baseline_run_id)
    cand_row = await repo.get_run_by_run_id(auth.org_id, payload.candidate_run_id)
    if base_row is None or cand_row is None:
        raise ApiProblem(status=404, title="Not Found", detail="Run not found.")

    ds_rows = (
        await session.execute(
            select(EvalDatasetRow.id, EvalDatasetRow.content_sha256).where(
                EvalDatasetRow.id.in_([base_row.dataset_id, cand_row.dataset_id]),
                EvalDatasetRow.org_id == auth.org_id,
            )
        )
    ).all()
    ds_sha = {row_id: sha for row_id, sha in ds_rows}
    snaps = (
        (
            await session.execute(
                select(MetricSnapshotRow).where(
                    MetricSnapshotRow.eval_run_id.in_([base_row.id, cand_row.id])
                )
            )
        )
        .scalars()
        .all()
    )
    snap_map: dict[UUID, list[MetricSnapshotRow]] = {base_row.id: [], cand_row.id: []}
    for snap in snaps:
        snap_map[snap.eval_run_id].append(snap)

    try:
        policy = RatchetPolicy(
            thresholds=parse_policy_decimals(payload.thresholds),
            known_floor=parse_policy_decimals(payload.known_floor),
            known_failure=tuple(payload.known_failure),
            lower_is_better=tuple(payload.lower_is_better),
        )
        baseline = _row_to_artifact(base_row, ds_sha[base_row.dataset_id], snap_map[base_row.id])
        candidate = _row_to_artifact(cand_row, ds_sha[cand_row.dataset_id], snap_map[cand_row.id])
        report = compare_run_artifacts(
            baseline,
            candidate,
            policy,
            allow_dataset_mismatch=payload.allow_dataset_mismatch,
            strict_warn=payload.strict_warn,
        )
    except DomainValidationError as exc:
        raise ApiProblem(status=422, title="Validation Error", detail=str(exc)) from exc
    request.app.state.metrics.record_gate_decision(status=str(report.decision.status))
    return _serialize_comparison(report)


@router.post("/drift", response_model=DriftResponse)
async def evaluate_drift(
    payload: DriftRequest,
    _auth: AuthContext = Depends(require_roles("owner", "editor", "viewer")),  # noqa: B008
) -> dict[str, Any]:
    try:
        drift = compute_psi(
            payload.expected_counts,
            payload.actual_counts,
            min_sample_size=payload.min_sample_size,
        )
    except DomainValidationError as exc:
        raise ApiProblem(status=422, title="Validation Error", detail=str(exc)) from exc
    return {
        "psi": None if drift.psi is None else format_decimal(drift.psi),
        "status": str(drift.status),
        "expected_total": drift.expected_total,
        "actual_total": drift.actual_total,
        "min_sample_size": drift.min_sample_size,
        "bin_count": drift.bin_count,
    }
