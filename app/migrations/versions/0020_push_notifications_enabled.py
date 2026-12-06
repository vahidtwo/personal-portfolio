"""Add users.push_notifications_enabled (account-level اعلان‌ها off switch).

TRUE by default so existing accounts keep receiving push. Turning the settings switch off
sets this to FALSE and clears registered device tokens. Idempotent: skipped when the column
already exists. Downgrade drops the column.

Revision ID: 0020_push_notifications_enabled
Revises: 0019_holdings_buy_price
"""
from alembic import op
from sqlalchemy import inspect, text

revision = "0020_push_notifications_enabled"
down_revision = "0019_holdings_buy_price"
branch_labels = None
depends_on = None


def _has_column(conn) -> bool:
    return any(c["name"] == "push_notifications_enabled" for c in inspect(conn).get_columns("users"))


def upgrade() -> None:
    conn = op.get_bind()
    if _has_column(conn):
        return
    # SQLite ADD COLUMN with a constant default rewrites rows once; every existing user stays on.
    conn.execute(
        text("ALTER TABLE users ADD COLUMN push_notifications_enabled BOOLEAN NOT NULL DEFAULT 1")
    )


def downgrade() -> None:
    conn = op.get_bind()
    if not _has_column(conn):
        return
    conn.execute(text("ALTER TABLE users DROP COLUMN push_notifications_enabled"))
