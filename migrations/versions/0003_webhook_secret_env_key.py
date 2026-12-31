"""Add optional per-endpoint secret_env_key to webhook_endpoints.

Revision ID: 0003_webhook_secret_env_key
Revises: 0002_phase3_outbox_traces
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_webhook_secret_env_key"
down_revision = "0002_phase3_outbox_traces"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "webhook_endpoints",
        sa.Column("secret_env_key", sa.Text(), nullable=True),
    )
    op.create_check_constraint(
        "ck_webhook_endpoints_secret_env_key",
        "webhook_endpoints",
        "secret_env_key IS NULL OR secret_env_key ~ '^EVALGATE_WH_SECRET_[A-Z0-9_]{1,40}$'",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_webhook_endpoints_secret_env_key",
        "webhook_endpoints",
        type_="check",
    )
    op.drop_column("webhook_endpoints", "secret_env_key")
