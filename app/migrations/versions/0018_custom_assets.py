"""Add custom_assets (named manual-value assets) and users.car_source / users.car_buy_total_toman.

Backfill: car_source is 'sanjeh' for users who already have a Sanjeh token and 'none' for everyone else, so
existing accounts look exactly the same. No manual car or custom asset is invented. Idempotent: every step is
skipped when its table or column already exists. Downgrade drops the table and the two columns.

Revision ID: 0018_custom_assets
Revises: 0017_close_requested_at
"""
from alembic import op
from sqlalchemy import inspect, text

revision = "0018_custom_assets"
down_revision = "0017_close_requested_at"
branch_labels = None
depends_on = None


def _has_table(conn, name: str) -> bool:
    return name in inspect(conn).get_table_names()


def _columns(conn, table: str) -> set[str]:
    return {c["name"] for c in inspect(conn).get_columns(table)}


def _indexes(conn, table: str) -> set[str]:
    return {idx["name"] for idx in inspect(conn).get_indexes(table)}


def upgrade() -> None:
    conn = op.get_bind()
    if not _has_table(conn, "custom_assets"):
        conn.execute(
            text(
                """
                CREATE TABLE custom_assets (
                    id INTEGER NOT NULL PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id),
                    name VARCHAR(40) NOT NULL,
                    group_key VARCHAR(16) NOT NULL,
                    value_toman NUMERIC(20, 2) NOT NULL,
                    buy_total_toman NUMERIC(20, 2),
                    created_at DATETIME NOT NULL,
                    updated_at DATETIME NOT NULL
                )
                """
            )
        )
    if "ix_custom_assets_user_id" not in _indexes(conn, "custom_assets"):
        conn.execute(text("CREATE INDEX ix_custom_assets_user_id ON custom_assets (user_id)"))

    cols = _columns(conn, "users")
    if "car_source" not in cols:
        conn.execute(text("ALTER TABLE users ADD COLUMN car_source VARCHAR(16) NOT NULL DEFAULT 'none'"))
        conn.execute(text(
            "UPDATE users SET car_source = 'sanjeh' WHERE sanjeh_token IS NOT NULL AND TRIM(sanjeh_token) != ''"
        ))
    if "car_buy_total_toman" not in cols:
        conn.execute(text("ALTER TABLE users ADD COLUMN car_buy_total_toman NUMERIC(20, 2)"))


def downgrade() -> None:
    conn = op.get_bind()
    cols = _columns(conn, "users")
    if "car_buy_total_toman" in cols:
        conn.execute(text("ALTER TABLE users DROP COLUMN car_buy_total_toman"))
    if "car_source" in cols:
        conn.execute(text("ALTER TABLE users DROP COLUMN car_source"))
    if _has_table(conn, "custom_assets"):
        if "ix_custom_assets_user_id" in _indexes(conn, "custom_assets"):
            conn.execute(text("DROP INDEX ix_custom_assets_user_id"))
        conn.execute(text("DROP TABLE custom_assets"))
