"""Add holdings.buy_total_toman (optional cost basis for a market-priced holding).

custom_assets.buy_total_toman and users.car_buy_total_toman already exist (0018); this is the last
reserved column for Phase 6 item 5. No data is backfilled: every existing holding keeps buy_total_toman
NULL (no cost basis known). Idempotent: skipped when the column already exists. Downgrade drops it.

Revision ID: 0019_holdings_buy_price
Revises: 0018_custom_assets
"""
from alembic import op
from sqlalchemy import inspect, text

revision = "0019_holdings_buy_price"
down_revision = "0018_custom_assets"
branch_labels = None
depends_on = None


def _columns(conn, table: str) -> set[str]:
    return {c["name"] for c in inspect(conn).get_columns(table)}


def upgrade() -> None:
    conn = op.get_bind()
    if "buy_total_toman" not in _columns(conn, "holdings"):
        conn.execute(text("ALTER TABLE holdings ADD COLUMN buy_total_toman NUMERIC(20, 2)"))


def downgrade() -> None:
    conn = op.get_bind()
    if "buy_total_toman" in _columns(conn, "holdings"):
        conn.execute(text("ALTER TABLE holdings DROP COLUMN buy_total_toman"))
