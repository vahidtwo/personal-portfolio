"""Add users.eur so a euro holding can be saved on databases created before the column existed.

The amount itself lives in holdings. The legacy column stays in sync, same as usd.

Revision ID: 0013_eur_holding
Revises: 0012_monthly_expense_paid
"""
from alembic import op
from sqlalchemy import inspect, text

revision = "0013_eur_holding"
down_revision = "0012_monthly_expense_paid"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    cols = {c["name"] for c in inspect(conn).get_columns("users")}
    if "eur" not in cols:
        conn.execute(text("ALTER TABLE users ADD COLUMN eur NUMERIC(20, 8) NOT NULL DEFAULT 0"))


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(text("DELETE FROM holdings WHERE asset_key = 'eur'"))
    cols = {c["name"] for c in inspect(conn).get_columns("users")}
    if "eur" in cols:
        conn.execute(text("ALTER TABLE users DROP COLUMN eur"))
