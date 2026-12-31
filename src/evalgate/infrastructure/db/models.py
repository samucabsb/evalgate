"""SQLAlchemy 2 async ORM schema for EvalGate multi-tenant PostgreSQL persistence."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CHAR,
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    desc,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

JSON_TYPE = JSON().with_variant(JSONB(), "postgresql")
NUMERIC_18_6 = Numeric(18, 6)


class Base(DeclarativeBase):
    """Declarative base shared by ORM models and Alembic migrations."""


class OrganizationRow(Base):
    __tablename__ = "organizations"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    slug: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class UserRow(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("email = lower(email)", name="ck_users_email_lowercase"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class MembershipRow(Base):
    __tablename__ = "memberships"
    __table_args__ = (
        CheckConstraint("role IN ('owner', 'editor', 'viewer')", name="ck_memberships_role"),
    )

    org_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(Text, nullable=False)


class SessionRow(Base):
    __tablename__ = "sessions"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    active_org_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    token_sha256: Mapped[str] = mapped_column(CHAR(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ApiKeyRow(Base):
    __tablename__ = "api_keys"
    __table_args__ = (
        CheckConstraint("role IN ('editor', 'viewer')", name="ck_api_keys_role_no_owner"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    org_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    prefix: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    key_sha256: Mapped[str] = mapped_column(CHAR(64), unique=True, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ProjectRow(Base):
    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("org_id", "slug", name="uq_projects_org_slug"),
        UniqueConstraint("id", "org_id", name="uq_projects_id_org"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    org_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    slug: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class EvalDatasetRow(Base):
    __tablename__ = "eval_datasets"
    __table_args__ = (
        UniqueConstraint("id", "org_id", name="uq_eval_datasets_id_org"),
        ForeignKeyConstraint(
            ["project_id", "org_id"],
            ["projects.id", "projects.org_id"],
            ondelete="CASCADE",
            name="fk_eval_datasets_project_org",
        ),
        Index(
            "ix_eval_datasets_org_created_id",
            "org_id",
            desc("created_at"),
            desc("id"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    org_id: Mapped[UUID] = mapped_column(nullable=False)
    project_id: Mapped[UUID] = mapped_column(nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    content_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    cases_payload: Mapped[list[dict[str, Any]]] = mapped_column(JSON_TYPE, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class EvalRunRow(Base):
    __tablename__ = "eval_runs"
    __table_args__ = (
        UniqueConstraint("org_id", "run_id", name="uq_eval_runs_org_run_id"),
        ForeignKeyConstraint(
            ["project_id", "org_id"],
            ["projects.id", "projects.org_id"],
            ondelete="CASCADE",
            name="fk_eval_runs_project_org",
        ),
        ForeignKeyConstraint(
            ["dataset_id", "org_id"],
            ["eval_datasets.id", "eval_datasets.org_id"],
            ondelete="RESTRICT",
            name="fk_eval_runs_dataset_org",
        ),
        CheckConstraint("repeats >= 1", name="ck_eval_runs_repeats_pos"),
        CheckConstraint("case_count >= 1", name="ck_eval_runs_case_count_pos"),
        CheckConstraint("tokens_in >= 0", name="ck_eval_runs_tokens_in_nonneg"),
        CheckConstraint("tokens_out >= 0", name="ck_eval_runs_tokens_out_nonneg"),
        CheckConstraint(
            "cached_tokens >= 0 AND cached_tokens <= tokens_in",
            name="ck_eval_runs_cached_tokens_bounds",
        ),
        CheckConstraint(
            "cache_hit_ratio >= 0 AND cache_hit_ratio <= 1",
            name="ck_eval_runs_cache_hit_ratio_bounds",
        ),
        CheckConstraint("latency_p50_ms >= 0", name="ck_eval_runs_latency_p50_nonneg"),
        CheckConstraint("latency_p95_ms >= 0", name="ck_eval_runs_latency_p95_nonneg"),
        CheckConstraint("total_usd >= 0", name="ck_eval_runs_total_usd_nonneg"),
        CheckConstraint("usd_per_task >= 0", name="ck_eval_runs_usd_per_task_nonneg"),
        CheckConstraint(
            "cost_per_success_usd IS NULL OR cost_per_success_usd >= 0",
            name="ck_eval_runs_cost_per_success_nonneg",
        ),
        Index("ix_eval_runs_org_created_id", "org_id", desc("created_at"), desc("id")),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    org_id: Mapped[UUID] = mapped_column(nullable=False)
    project_id: Mapped[UUID] = mapped_column(nullable=False)
    dataset_id: Mapped[UUID] = mapped_column(nullable=False)
    run_id: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    manifest_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    repeats: Mapped[int] = mapped_column(Integer, nullable=False)
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    case_count: Mapped[int] = mapped_column(Integer, nullable=False)
    tokens_in: Mapped[int] = mapped_column(Integer, nullable=False)
    tokens_out: Mapped[int] = mapped_column(Integer, nullable=False)
    cached_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    cache_hit_ratio: Mapped[Decimal] = mapped_column(NUMERIC_18_6, nullable=False)
    latency_p50_ms: Mapped[Decimal] = mapped_column(NUMERIC_18_6, nullable=False)
    latency_p95_ms: Mapped[Decimal] = mapped_column(NUMERIC_18_6, nullable=False)
    total_usd: Mapped[Decimal] = mapped_column(NUMERIC_18_6, nullable=False)
    usd_per_task: Mapped[Decimal] = mapped_column(NUMERIC_18_6, nullable=False)
    cost_per_success_usd: Mapped[Decimal | None] = mapped_column(NUMERIC_18_6, nullable=True)
    case_outcomes: Mapped[list[dict[str, Any]]] = mapped_column(JSON_TYPE, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class MetricSnapshotRow(Base):
    __tablename__ = "metric_snapshots"
    __table_args__ = (
        UniqueConstraint("eval_run_id", "metric_name", name="uq_metric_snapshots_run_name"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    eval_run_id: Mapped[UUID] = mapped_column(
        ForeignKey("eval_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    metric_name: Mapped[str] = mapped_column(Text, nullable=False)
    samples_decimal_str: Mapped[list[str]] = mapped_column(JSON_TYPE, nullable=False)
    mean_value: Mapped[Decimal] = mapped_column(NUMERIC_18_6, nullable=False)
    noise_floor: Mapped[Decimal | None] = mapped_column(NUMERIC_18_6, nullable=True)


class OutboxJobRow(Base):
    __tablename__ = "outbox_jobs"
    __table_args__ = (
        CheckConstraint(
            "job_type IN ('eval_run', 'github_pr_comment')",
            name="ck_outbox_jobs_job_type",
        ),
        CheckConstraint(
            "status IN ('pending', 'processing', 'completed', 'dead_letter')",
            name="ck_outbox_jobs_status",
        ),
        CheckConstraint("attempts >= 0", name="ck_outbox_jobs_attempts_nonneg"),
        CheckConstraint("max_attempts >= 1", name="ck_outbox_jobs_max_attempts_pos"),
        Index("ix_outbox_jobs_claim", "status", "next_attempt_at"),
        Index(
            "ix_outbox_jobs_org_created",
            "org_id",
            desc("created_at"),
            desc("id"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    org_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    job_type: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class EvalTraceRow(Base):
    __tablename__ = "eval_traces"
    __table_args__ = (
        UniqueConstraint("org_id", "idempotency_key", name="uq_eval_traces_org_idempotency"),
        ForeignKeyConstraint(
            ["project_id", "org_id"],
            ["projects.id", "projects.org_id"],
            ondelete="CASCADE",
            name="fk_eval_traces_project_org",
        ),
        CheckConstraint("span_count >= 1", name="ck_eval_traces_span_count_pos"),
        Index(
            "ix_eval_traces_org_created_id",
            "org_id",
            desc("created_at"),
            desc("id"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    org_id: Mapped[UUID] = mapped_column(nullable=False)
    project_id: Mapped[UUID] = mapped_column(nullable=False)
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False)
    payload_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    redacted_spans_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON_TYPE, nullable=False)
    span_count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class WebhookEndpointRow(Base):
    __tablename__ = "webhook_endpoints"
    __table_args__ = (
        UniqueConstraint("repo_full_name", name="uq_webhook_endpoints_repo_full_name"),
        ForeignKeyConstraint(
            ["project_id", "org_id"],
            ["projects.id", "projects.org_id"],
            ondelete="CASCADE",
            name="fk_webhook_endpoints_project_org",
        ),
        CheckConstraint(
            "secret_env_key IS NULL OR secret_env_key ~ '^EVALGATE_WH_SECRET_[A-Z0-9_]{1,40}$'",
            name="ck_webhook_endpoints_secret_env_key",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    org_id: Mapped[UUID] = mapped_column(nullable=False)
    project_id: Mapped[UUID] = mapped_column(nullable=False)
    repo_full_name: Mapped[str] = mapped_column(Text, nullable=False)
    secret_env_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class WebhookDeliveryRow(Base):
    __tablename__ = "webhook_deliveries"
    __table_args__ = (
        UniqueConstraint("org_id", "delivery_id", name="uq_webhook_deliveries_org_delivery"),
        CheckConstraint(
            "status IN ('accepted', 'ignored_fork', 'ignored_event', 'failed')",
            name="ck_webhook_deliveries_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    org_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    delivery_id: Mapped[str] = mapped_column(Text, nullable=False)
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    repo_full_name: Mapped[str] = mapped_column(Text, nullable=False)
    pr_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    is_fork: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
