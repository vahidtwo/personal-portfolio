"""Add nullable users.close_requested_at (account close with a 7-day grace period).

NULL = active account. A timestamp = the user closed the account and it waits out the grace period
(the username stays reserved). One new column only; existing rows are untouched. Idempotent: skipped
if the column already exists. Downgrade is refused while any account is still in its grace period.

Revision ID: 0017_close_requested_at
Revises: 0016_spend_category_memory
"""
from alembic import op
from sqlalchemy import inspect, text

revision = "0017_close_requested_at"
down_revision = "0016_spend_category_memory"
branch_labels = None
depends_on = None


def _has_column(conn) -> bool:
    return any(c["name"] == "close_requested_at" for c in inspect(conn).get_columns("users"))


def upgrade() -> None:
    conn = op.get_bind()
    if _has_column(conn):
        return
    # SQLite ADD COLUMN with a NULL default is metadata-only: no row is rewritten.
    conn.execute(text("ALTER TABLE users ADD COLUMN close_requested_at DATETIME NULL"))


def downgrade() -> None:
    conn = op.get_bind()
    if not _has_column(conn):
        return
    pending = conn.execute(text("SELECT COUNT(*) FROM users WHERE close_requested_at IS NOT NULL")).scalar() or 0
    if pending:
        raise RuntimeError("Cannot downgrade while accounts are still in their close grace period")
    conn.execute(text("ALTER TABLE users DROP COLUMN close_requested_at"))
