"""Initial Phase 2 multi-tenant schema with composite anti-IDOR foreign keys."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
NUMERIC_18_6 = sa.Numeric(18, 6)


def upgrade() -> None:
    op.create_table(
        "organizations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("email = lower(email)", name="ck_users_email_lowercase"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email"),
    )
    op.create_table(
        "memberships",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.CheckConstraint("role IN ('owner', 'editor', 'viewer')", name="ck_memberships_role"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("org_id", "user_id"),
    )
    op.create_table(
        "sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("active_org_id", sa.Uuid(), nullable=False),
        sa.Column("token_sha256", sa.CHAR(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["active_org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_sha256"),
    )
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"], unique=False)
    op.create_table(
        "api_keys",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("prefix", sa.Text(), nullable=False),
        sa.Column("key_sha256", sa.CHAR(length=64), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role IN ('editor', 'viewer')", name="ck_api_keys_role_no_owner"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key_sha256"),
        sa.UniqueConstraint("prefix"),
    )
    op.create_index("ix_api_keys_org_id", "api_keys", ["org_id"], unique=False)
    op.create_table(
        "projects",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "org_id", name="uq_projects_id_org"),
        sa.UniqueConstraint("org_id", "slug", name="uq_projects_org_slug"),
    )
    op.create_table(
        "eval_datasets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("content_sha256", sa.CHAR(length=64), nullable=False),
        sa.Column("cases_payload", JSON_TYPE, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id", "org_id"],
            ["projects.id", "projects.org_id"],
            name="fk_eval_datasets_project_org",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "org_id", name="uq_eval_datasets_id_org"),
    )
    op.create_index(
        "ix_eval_datasets_org_created_id",
        "eval_datasets",
        ["org_id", sa.literal_column("created_at DESC"), sa.literal_column("id DESC")],
        unique=False,
    )
    op.create_table(
        "eval_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("manifest_sha256", sa.CHAR(length=64), nullable=False),
        sa.Column("repeats", sa.Integer(), nullable=False),
        sa.Column("seed", sa.Integer(), nullable=False),
        sa.Column("case_count", sa.Integer(), nullable=False),
        sa.Column("tokens_in", sa.Integer(), nullable=False),
        sa.Column("tokens_out", sa.Integer(), nullable=False),
        sa.Column("cached_tokens", sa.Integer(), nullable=False),
        sa.Column("cache_hit_ratio", NUMERIC_18_6, nullable=False),
        sa.Column("latency_p50_ms", NUMERIC_18_6, nullable=False),
        sa.Column("latency_p95_ms", NUMERIC_18_6, nullable=False),
        sa.Column("total_usd", NUMERIC_18_6, nullable=False),
        sa.Column("usd_per_task", NUMERIC_18_6, nullable=False),
        sa.Column("cost_per_success_usd", NUMERIC_18_6, nullable=True),
        sa.Column("case_outcomes", JSON_TYPE, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("repeats >= 1", name="ck_eval_runs_repeats_pos"),
        sa.CheckConstraint("case_count >= 1", name="ck_eval_runs_case_count_pos"),
        sa.CheckConstraint("tokens_in >= 0", name="ck_eval_runs_tokens_in_nonneg"),
        sa.CheckConstraint("tokens_out >= 0", name="ck_eval_runs_tokens_out_nonneg"),
        sa.CheckConstraint(
            "cached_tokens >= 0 AND cached_tokens <= tokens_in",
            name="ck_eval_runs_cached_tokens_bounds",
        ),
        sa.CheckConstraint(
            "cache_hit_ratio >= 0 AND cache_hit_ratio <= 1",
            name="ck_eval_runs_cache_hit_ratio_bounds",
        ),
        sa.CheckConstraint("latency_p50_ms >= 0", name="ck_eval_runs_latency_p50_nonneg"),
        sa.CheckConstraint("latency_p95_ms >= 0", name="ck_eval_runs_latency_p95_nonneg"),
        sa.CheckConstraint("total_usd >= 0", name="ck_eval_runs_total_usd_nonneg"),
        sa.CheckConstraint("usd_per_task >= 0", name="ck_eval_runs_usd_per_task_nonneg"),
        sa.CheckConstraint(
            "cost_per_success_usd IS NULL OR cost_per_success_usd >= 0",
            name="ck_eval_runs_cost_per_success_nonneg",
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "org_id"],
            ["eval_datasets.id", "eval_datasets.org_id"],
            name="fk_eval_runs_dataset_org",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "org_id"],
            ["projects.id", "projects.org_id"],
            name="fk_eval_runs_project_org",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "run_id", name="uq_eval_runs_org_run_id"),
    )
    op.create_index(
        "ix_eval_runs_org_created_id",
        "eval_runs",
        ["org_id", sa.literal_column("created_at DESC"), sa.literal_column("id DESC")],
        unique=False,
    )
    op.create_table(
        "metric_snapshots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("eval_run_id", sa.Uuid(), nullable=False),
        sa.Column("metric_name", sa.Text(), nullable=False),
        sa.Column("samples_decimal_str", JSON_TYPE, nullable=False),
        sa.Column("mean_value", NUMERIC_18_6, nullable=False),
        sa.Column("noise_floor", NUMERIC_18_6, nullable=True),
        sa.ForeignKeyConstraint(["eval_run_id"], ["eval_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("eval_run_id", "metric_name", name="uq_metric_snapshots_run_name"),
    )
    op.create_index("ix_metric_snapshots_eval_run_id", "metric_snapshots", ["eval_run_id"])


def downgrade() -> None:
    op.drop_index("ix_metric_snapshots_eval_run_id", table_name="metric_snapshots")
    op.drop_table("metric_snapshots")
    op.drop_index("ix_eval_runs_org_created_id", table_name="eval_runs")
    op.drop_table("eval_runs")
    op.drop_index("ix_eval_datasets_org_created_id", table_name="eval_datasets")
    op.drop_table("eval_datasets")
    op.drop_table("projects")
    op.drop_index("ix_api_keys_org_id", table_name="api_keys")
    op.drop_table("api_keys")
    op.drop_index("ix_sessions_user_id", table_name="sessions")
    op.drop_table("sessions")
    op.drop_table("memberships")
    op.drop_table("users")
    op.drop_table("organizations")
