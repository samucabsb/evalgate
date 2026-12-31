"""Offline unit tests verifying SQLAlchemy schema invariants and Alembic metadata."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Numeric, UniqueConstraint

from evalgate.infrastructure.db.models import Base

EXPECTED_TABLES = {
    "organizations",
    "users",
    "memberships",
    "sessions",
    "api_keys",
    "projects",
    "eval_datasets",
    "eval_runs",
    "metric_snapshots",
    "outbox_jobs",
    "eval_traces",
    "webhook_endpoints",
    "webhook_deliveries",
}


def test_metadata_defines_all_phase3_tables() -> None:
    assert set(Base.metadata.tables) == EXPECTED_TABLES


def test_phase3_unique_constraints_and_no_secret_column() -> None:
    traces = Base.metadata.tables["eval_traces"]
    trace_uniques = {
        tuple(c.name for c in uc.columns)
        for uc in traces.constraints
        if isinstance(uc, UniqueConstraint)
    }
    assert ("org_id", "idempotency_key") in trace_uniques

    endpoints = Base.metadata.tables["webhook_endpoints"]
    assert "secret_sha256" not in endpoints.c
    endpoint_uniques = {
        tuple(c.name for c in uc.columns)
        for uc in endpoints.constraints
        if isinstance(uc, UniqueConstraint)
    }
    assert ("repo_full_name",) in endpoint_uniques

    deliveries = Base.metadata.tables["webhook_deliveries"]
    delivery_uniques = {
        tuple(c.name for c in uc.columns)
        for uc in deliveries.constraints
        if isinstance(uc, UniqueConstraint)
    }
    assert ("org_id", "delivery_id") in delivery_uniques


def test_eval_runs_columns_precision_and_composite_constraints() -> None:
    table = Base.metadata.tables["eval_runs"]
    for required_col in (
        "case_count",
        "tokens_in",
        "tokens_out",
        "cached_tokens",
        "cache_hit_ratio",
        "latency_p50_ms",
        "latency_p95_ms",
        "total_usd",
        "usd_per_task",
        "cost_per_success_usd",
        "created_at",
    ):
        assert required_col in table.c

    for decimal_col in (
        "cache_hit_ratio",
        "latency_p50_ms",
        "latency_p95_ms",
        "total_usd",
        "usd_per_task",
        "cost_per_success_usd",
    ):
        col_type = table.c[decimal_col].type
        assert isinstance(col_type, Numeric)
        assert col_type.precision == 18
        assert col_type.scale == 6

    unique_cols = {
        tuple(c.name for c in uc.columns)
        for uc in table.constraints
        if isinstance(uc, UniqueConstraint)
    }
    assert ("org_id", "run_id") in unique_cols

    fk_pairs = {
        tuple(elem.parent.name for elem in fk.elements) for fk in table.foreign_key_constraints
    }
    assert ("project_id", "org_id") in fk_pairs
    assert ("dataset_id", "org_id") in fk_pairs


def test_projects_datasets_users_and_api_keys_constraints() -> None:
    for parent_name in ("projects", "eval_datasets"):
        parent = Base.metadata.tables[parent_name]
        unique_cols = {
            tuple(c.name for c in uc.columns)
            for uc in parent.constraints
            if isinstance(uc, UniqueConstraint)
        }
        assert ("id", "org_id") in unique_cols

    datasets = Base.metadata.tables["eval_datasets"]
    dataset_fks = {
        tuple(elem.parent.name for elem in fk.elements) for fk in datasets.foreign_key_constraints
    }
    assert ("project_id", "org_id") in dataset_fks

    users = Base.metadata.tables["users"]
    user_checks = " ".join(str(c.sqltext) for c in users.constraints if hasattr(c, "sqltext"))
    assert "lower(email)" in user_checks.lower()

    api_keys = Base.metadata.tables["api_keys"]
    key_checks = " ".join(str(c.sqltext) for c in api_keys.constraints if hasattr(c, "sqltext"))
    assert "editor" in key_checks and "viewer" in key_checks and "owner" not in key_checks


def test_pagination_indexes_present() -> None:
    for table_name in ("eval_runs", "eval_datasets"):
        table = Base.metadata.tables[table_name]
        expr_tuples = {
            tuple(str(expr).lower() for expr in idx.expressions) for idx in table.indexes
        }
        assert any(
            len(cols) == 3
            and "org_id" in cols[0]
            and "created_at" in cols[1]
            and "desc" in cols[1]
            and "id" in cols[2]
            and "desc" in cols[2]
            for cols in expr_tuples
        ), f"missing (org_id, created_at DESC, id DESC) index on {table_name}: {expr_tuples}"


def test_alembic_single_head_revision() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    cfg = Config(str(repo_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(repo_root / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert script.get_heads() == ["0002_phase3_outbox_traces_webhooks"]
