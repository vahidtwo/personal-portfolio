"""Store optional total and category limits per user and Jalali expense month."""

import sqlalchemy as sa
from alembic import op

revision = "0021_monthly_spend_budgets"
down_revision = "0020_push_notifications_enabled"
branch_labels = None
depends_on = None

TABLE = "monthly_spend_budgets"


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table(TABLE):
        op.create_table(
            TABLE,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("jalali_year", sa.Integer(), nullable=False),
            sa.Column("jalali_month", sa.Integer(), nullable=False),
            sa.Column("category_id", sa.Integer(), sa.ForeignKey("spend_categories.id", ondelete="CASCADE")),
            sa.Column("amount_toman", sa.BigInteger(), nullable=False),
            sa.CheckConstraint("jalali_month BETWEEN 1 AND 12", name="ck_spend_budget_month"),
            sa.CheckConstraint("amount_toman BETWEEN 1 AND 999999999999999", name="ck_spend_budget_amount"),
        )
    op.create_index("ix_monthly_spend_budgets_user_id", TABLE, ["user_id"], if_not_exists=True)
    op.create_index("ix_monthly_spend_budgets_category_id", TABLE, ["category_id"], if_not_exists=True)
    columns = ["user_id", "jalali_year", "jalali_month"]
    op.create_index("ux_spend_budget_total", TABLE, columns, unique=True, sqlite_where=sa.text("category_id IS NULL"), if_not_exists=True)
    op.create_index("ux_spend_budget_category", TABLE, columns + ["category_id"], unique=True,
                    sqlite_where=sa.text("category_id IS NOT NULL"), if_not_exists=True)


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table(TABLE):
        if op.get_bind().execute(sa.text(f"SELECT 1 FROM {TABLE} LIMIT 1")).first() is not None:
            raise RuntimeError("Cannot drop monthly budgets while saved limits exist")
        op.drop_table(TABLE)
