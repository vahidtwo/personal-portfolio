"""API keys for services that read stored market prices.

The raw key is never stored. Downgrade drops the table.

Revision ID: 0014_third_party_tokens
Revises: 0013_eur_holding
"""
from alembic import op
from sqlalchemy import inspect, text

revision = "0014_third_party_tokens"
down_revision = "0013_eur_holding"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    if "third_party_tokens" in inspect(conn).get_table_names():
        return
    conn.execute(text(
        "CREATE TABLE third_party_tokens ("
        "id INTEGER NOT NULL PRIMARY KEY, "
        "name VARCHAR(64) NOT NULL, "
        "token_hash VARCHAR(64) NOT NULL, "
        "token_prefix VARCHAR(12) NOT NULL, "
        "created_at DATETIME NOT NULL, "
        "updated_at DATETIME NOT NULL, "
        "UNIQUE (name), "
        "UNIQUE (token_hash))"
    ))


def downgrade() -> None:
    conn = op.get_bind()
    if "third_party_tokens" in inspect(conn).get_table_names():
        conn.execute(text("DROP TABLE third_party_tokens"))
