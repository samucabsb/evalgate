"""arq worker tasks draining the PostgreSQL Transactional Outbox."""

from __future__ import annotations

import asyncio
import logging
import os
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from arq.connections import RedisSettings
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from evalgate.application.use_cases import execute_eval_run
from evalgate.domain.models import DomainValidationError, EvalCase, format_decimal
from evalgate.domain.statistics import compute_noise_floor
from evalgate.infrastructure.db.models import EvalDatasetRow
from evalgate.infrastructure.db.repositories import DuplicateRunError, TenantRepository
from evalgate.infrastructure.db.session import create_async_db_engine, create_session_factory
from evalgate.infrastructure.observability import configure_telemetry, get_tracer
from evalgate.infrastructure.outbox import OutboxRepository
from evalgate.infrastructure.stub_provider import StubProvider
from evalgate.worker.circuit_breaker import CircuitBreaker

logger = logging.getLogger("evalgate.worker")
_BREAKERS: dict[str, CircuitBreaker] = {}
_JOB_TIMEOUT_SECONDS = 30.0


def _get_breaker(job_type: str) -> CircuitBreaker:
    breaker = _BREAKERS.get(job_type)
    if breaker is None:
        breaker = CircuitBreaker(failure_threshold=5, recovery_timeout_seconds=30.0)
        _BREAKERS[job_type] = breaker
    return breaker


def _to_domain_cases(raw_cases: list[dict[str, Any]]) -> tuple[EvalCase, ...]:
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


async def _execute_eval_run_job(
    session: AsyncSession,
    org_id: UUID,
    payload: dict[str, Any],
) -> None:
    dataset_id = UUID(str(payload["dataset_id"]))
    run_id = str(payload["run_id"])
    manifest_sha256 = str(payload["manifest_sha256"])
    repeats = int(payload.get("repeats", 1))
    seed = int(payload.get("seed", 42))
    k = int(payload.get("k", 5))
    failure_rate = Decimal(str(payload.get("failure_rate", "0")))

    ds = (
        await session.execute(
            select(EvalDatasetRow).where(
                EvalDatasetRow.id == dataset_id, EvalDatasetRow.org_id == org_id
            )
        )
    ).scalar_one_or_none()
    if ds is None:
        raise ValueError("dataset not found for org")

    cases = _to_domain_cases(ds.cases_payload)
    artifact = await asyncio.to_thread(
        execute_eval_run,
        run_id=run_id,
        provider_name="stub",
        provider=StubProvider(failure_rate=failure_rate),
        cases=cases,
        dataset_sha256=ds.content_sha256,
        manifest_sha256=manifest_sha256,
        repeats=repeats,
        seed=seed,
        k=k,
    )
    snapshots = [
        {
            "metric_name": name,
            "samples_decimal_str": [format_decimal(v) for v in samples],
            "mean_value": compute_noise_floor(samples).mean,
            "noise_floor": compute_noise_floor(samples).noise_floor,
        }
        for name, samples in sorted(artifact.metric_samples.items())
    ]
    cost = artifact.cost_report
    try:
        await TenantRepository(session).create_run(
            org_id=org_id,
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
            metric_snapshots=snapshots,
            created_at=artifact.created_at,
        )
    except DuplicateRunError:
        logger.info("eval_run_job_idempotent_duplicate org_id=%s run_id=%s", org_id, run_id)


async def process_outbox_job(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    lease_seconds: int = 60,
    timeout_seconds: float = _JOB_TIMEOUT_SECONDS,
    github_comment_handler: Any | None = None,
) -> bool:
    """Reclaim expired leases, claim one pending job via SKIP LOCKED, and execute it."""
    async with session_factory() as session:
        repo = OutboxRepository(session)
        await repo.reclaim_expired_leases()
        job = await repo.claim_next_job(lease_seconds=lease_seconds)
        await session.commit()
        if job is None:
            return False
        job_id = job.id
        org_id = job.org_id
        job_type = job.job_type
        payload = dict(job.payload_json)

    breaker = _get_breaker(job_type)
    if not breaker.allow_request():
        async with session_factory() as session:
            await OutboxRepository(session).mark_failed(
                job_id,
                error=f"circuit_open:{job_type}",
                now=datetime.now(UTC),
            )
            await session.commit()
        return True

    try:
        with get_tracer("evalgate.worker").start_as_current_span("outbox.process_job") as span:
            span.set_attribute("evalgate.job_type", job_type)
            async with asyncio.timeout(timeout_seconds), session_factory() as session:
                if job_type == "eval_run":
                    await _execute_eval_run_job(session, org_id, payload)
                elif job_type == "github_pr_comment":
                    if github_comment_handler is not None:
                        await github_comment_handler(payload)
                else:
                    raise ValueError(f"unsupported job_type: {job_type}")
                await OutboxRepository(session).mark_completed(job_id)
                await session.commit()
        breaker.record_success()
    except (
        SQLAlchemyError,
        DomainValidationError,
        KeyError,
        TypeError,
        ValueError,
        TimeoutError,
        OSError,
    ) as exc:
        breaker.record_failure()
        async with session_factory() as session:
            await OutboxRepository(session).mark_failed(
                job_id,
                error=f"{type(exc).__name__}: {exc}",
                now=datetime.now(UTC),
            )
            await session.commit()
    return True


async def run_outbox_relay(ctx: dict[str, Any]) -> bool:
    """arq task entrypoint draining a single outbox job using the worker DB factory."""
    factory: async_sessionmaker[AsyncSession] = ctx["session_factory"]
    return await process_outbox_job(factory)


async def _startup(ctx: dict[str, Any]) -> None:
    engine = create_async_db_engine(os.environ["EVALGATE_DATABASE_URL"])
    ctx["db_engine"] = engine
    ctx["session_factory"] = create_session_factory(engine)
    ctx["telemetry"] = configure_telemetry(
        otlp_endpoint=os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", ""),
        service_name=os.getenv("OTEL_SERVICE_NAME", "evalgate-worker"),
        set_global=True,
    )


async def _shutdown(ctx: dict[str, Any]) -> None:
    telemetry = ctx.get("telemetry")
    if telemetry is not None:
        telemetry.force_flush()
    engine = ctx.get("db_engine")
    if engine is not None:
        await engine.dispose()


class WorkerSettings:
    """arq worker configuration reading Redis URL from EVALGATE_REDIS_URL."""

    functions = [run_outbox_relay]
    on_startup = _startup
    on_shutdown = _shutdown
    redis_settings = RedisSettings.from_dsn(
        os.getenv("EVALGATE_REDIS_URL", "redis://127.0.0.1:6379/0")
    )
