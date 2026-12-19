import re
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, attribute_keyed_dict, mapped_column, relationship, validates

from app.db import Base
from app.token_crypto import EncryptedToken


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(128))
    full_name: Mapped[str] = mapped_column(String(80), default="")
    mobile: Mapped[str] = mapped_column(String(20), default="")
    salary_toman: Mapped[Decimal] = mapped_column(Numeric(20, 2), default=Decimal("0"))
    _legacy_gold_grams: Mapped[Decimal] = mapped_column("gold_grams", Numeric(20, 8), default=Decimal("0"))
    _legacy_coin_emami: Mapped[Decimal] = mapped_column("coin_emami", Numeric(20, 8), default=Decimal("0"))
    _legacy_coin_bahar: Mapped[Decimal] = mapped_column("coin_bahar", Numeric(20, 8), default=Decimal("0"))
    _legacy_coin_half: Mapped[Decimal] = mapped_column("coin_half", Numeric(20, 8), default=Decimal("0"))
    _legacy_coin_quarter: Mapped[Decimal] = mapped_column("coin_quarter", Numeric(20, 8), default=Decimal("0"))
    _legacy_coin_gram: Mapped[Decimal] = mapped_column("coin_gram", Numeric(20, 8), default=Decimal("0"))
    _legacy_silver_grams: Mapped[Decimal] = mapped_column("silver_grams", Numeric(20, 8), default=Decimal("0"))
    _legacy_btc: Mapped[Decimal] = mapped_column("btc", Numeric(20, 8), default=Decimal("0"))
    _legacy_ada: Mapped[Decimal] = mapped_column("ada", Numeric(20, 8), default=Decimal("0"))
    _legacy_eth: Mapped[Decimal] = mapped_column("eth", Numeric(20, 8), default=Decimal("0"))
    _legacy_sol: Mapped[Decimal] = mapped_column("sol", Numeric(20, 8), default=Decimal("0"))
    _legacy_doge: Mapped[Decimal] = mapped_column("doge", Numeric(20, 8), default=Decimal("0"))
    _legacy_matic: Mapped[Decimal] = mapped_column("matic", Numeric(20, 8), default=Decimal("0"))
    _legacy_usd: Mapped[Decimal] = mapped_column("usd", Numeric(20, 8), default=Decimal("0"))
    _legacy_eur: Mapped[Decimal] = mapped_column("eur", Numeric(20, 8), default=Decimal("0"))
    _legacy_cash_toman: Mapped[Decimal] = mapped_column("cash_toman", Numeric(20, 2), default=Decimal("0"))
    car_toman: Mapped[Decimal] = mapped_column(Numeric(20, 2), default=Decimal("0"))
    _legacy_car_count: Mapped[int] = mapped_column("car_count", default=0)
    # Encrypted at rest ("enc1:" + Fernet); the attribute is always plaintext (or None if unreadable).
    sanjeh_token: Mapped[str | None] = mapped_column(EncryptedToken(512), nullable=True)
    # last Sanjeh fetch outcome: 'ok' | 'rejected' | 'failed'; NULL (rows before 0004) = treated as connected
    sanjeh_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    mcp_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    car_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 'none' | 'manual' | 'sanjeh'. A manual value is typed by the user and never touched by the Sanjeh job.
    car_source: Mapped[str] = mapped_column(String(16), default="none", server_default="none")
    # Reserved for the buy-price feature; unused for now.
    car_buy_total_toman: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # NULL = active. Set = the user closed the account; it is purged after the grace period.
    close_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Settings «اعلان‌ها» switch. False = do not send push (device tokens are cleared on turn-off).
    push_notifications_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="1", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    snapshots: Mapped[list["PortfolioSnapshot"]] = relationship(back_populates="user")
    debts: Mapped[list["Debt"]] = relationship(back_populates="user")
    monthly_expenses: Mapped[list["MonthlyExpense"]] = relationship(back_populates="user")
    daily_spends: Mapped[list["DailySpend"]] = relationship(back_populates="user")
    push_tokens: Mapped[list["PushDeviceToken"]] = relationship(back_populates="user")
    custom_assets: Mapped[list["CustomAsset"]] = relationship(
        back_populates="user", order_by="CustomAsset.id", cascade="all, delete-orphan"
    )
    holdings: Mapped[dict[str, "Holding"]] = relationship(
        back_populates="user",
        collection_class=attribute_keyed_dict("asset_key"),
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    def get_holding(self, key: str):
        row = self.holdings.get(key)
        qty = Decimal(row.quantity) if row is not None else Decimal("0")
        return int(qty) if key in INT_HOLDING_KEYS else qty

    def set_holding(self, key: str, value) -> None:
        if key not in HOLDING_KEYS:
            raise KeyError(key)
        qty = Decimal(value or 0)
        row = self.holdings.get(key)
        if row is None:
            self.holdings[key] = Holding(asset_key=key, quantity=qty)
        else:
            row.quantity = qty
        # Transition: keep the legacy column in sync so a rollback still shows current values.
        # Keys added after the holdings table (e.g. usdt) have no legacy column.
        if key not in HOLDINGS_ONLY_KEYS:
            setattr(self, f"_legacy_{key}", int(qty) if key in INT_HOLDING_KEYS else qty)

    def get_holding_buy(self, key: str) -> Decimal | None:
        row = self.holdings.get(key)
        return Decimal(row.buy_total_toman) if row is not None and row.buy_total_toman is not None else None

    def set_holding_buy(self, key: str, value: Decimal | None) -> None:
        if key not in BUY_PRICE_KEYS:
            raise KeyError(key)
        row = self.holdings.get(key)
        if row is None:
            if value is None:
                return
            self.holdings[key] = Holding(asset_key=key, quantity=Decimal("0"), buy_total_toman=value)
        else:
            row.buy_total_toman = value


HOLDING_KEYS: tuple[str, ...] = ('gold_grams', 'coin_emami', 'coin_bahar', 'coin_half', 'coin_quarter', 'coin_gram', 'silver_grams', 'btc', 'ada', 'eth', 'sol', 'doge', 'matic', 'usd', 'eur', 'usdt', 'cash_toman', 'car_count')
INT_HOLDING_KEYS = frozenset({"car_count"})
HOLDINGS_ONLY_KEYS = frozenset({"usdt"})
# Cost basis is meaningful only for market-priced holdings; cash and the car count have no buy price here
# (the car's own manual buy price is users.car_buy_total_toman).
BUY_PRICE_KEYS = frozenset(HOLDING_KEYS) - {"cash_toman", "car_count"}


def _holding_property(key: str) -> property:
    return property(lambda self: self.get_holding(key), lambda self, v: self.set_holding(key, v))


for _key in HOLDING_KEYS:
    setattr(User, _key, _holding_property(_key))


class Holding(Base):
    __tablename__ = "holdings"
    __table_args__ = (UniqueConstraint("user_id", "asset_key", name="uq_holdings_user_asset"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    asset_key: Mapped[str] = mapped_column(String(32))
    quantity: Mapped[Decimal] = mapped_column(Numeric(20, 8), default=Decimal("0"))
    buy_total_toman: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    user: Mapped["User"] = relationship(back_populates="holdings")


CUSTOM_GROUPS: tuple[str, ...] = ("deposit", "property", "equity", "other")
CUSTOM_NAME_MAX = 40


class CustomAsset(Base):
    """A named asset with a toman value the user types (deposit, property, fund, other). Never auto-priced."""

    __tablename__ = "custom_assets"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(CUSTOM_NAME_MAX))
    group_key: Mapped[str] = mapped_column(String(16))
    value_toman: Mapped[Decimal] = mapped_column(Numeric(20, 2))
    # Reserved for the buy-price feature; unused for now.
    buy_total_toman: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped["User"] = relationship(back_populates="custom_assets")


class PushDeviceToken(Base):
    __tablename__ = "push_device_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    token: Mapped[str] = mapped_column(String(512), unique=True, index=True)
    platform: Mapped[str] = mapped_column(String(16), default="web")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    user: Mapped[User] = relationship(back_populates="push_tokens")


class MarketPrice(Base):
    __tablename__ = "market_prices"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    price_toman: Mapped[Decimal] = mapped_column(Numeric(24, 4))
    source_updated_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ThirdPartyToken(Base):
    """API key for a service that may read stored market prices. The raw key is not stored."""

    __tablename__ = "third_party_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    token_prefix: Mapped[str] = mapped_column(String(12))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class PortfolioSnapshot(Base):
    __tablename__ = "portfolio_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    taken_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    total_toman: Mapped[Decimal] = mapped_column(Numeric(24, 2))
    breakdown_json: Mapped[str] = mapped_column(Text, default="{}")

    user: Mapped[User] = relationship(back_populates="snapshots")


class Debt(Base):
    __tablename__ = "debts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(64), default="")
    monthly_toman: Mapped[Decimal] = mapped_column(Numeric(20, 2))
    months_left: Mapped[int] = mapped_column()
    due_year: Mapped[int] = mapped_column()
    due_month: Mapped[int] = mapped_column()
    due_day: Mapped[int] = mapped_column()
    # Upcoming push N days before each due date. NULL = default (1), 0 = same day, -1 = off.
    reminder_days_before: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    # Tehran calendar date of the last «پرداخت شد». NULL until that action runs on this row.
    last_paid_on: Mapped[date | None] = mapped_column(Date, nullable=True, default=None)
    # Soft delete timestamp (UTC); NULL = visible loan, non-NULL = hidden while preserving payment history.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped[User] = relationship(back_populates="debts")
    payments: Mapped[list["DebtPayment"]] = relationship(
        back_populates="debt",
        order_by="DebtPayment.id.desc()",
    )


class DebtPayment(Base):
    """History row for one «پرداخت شد» tap on a loan. Preserved on loan soft-delete (no CASCADE)."""

    __tablename__ = "debt_payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    debt_id: Mapped[int] = mapped_column(ForeignKey("debts.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    paid_on: Mapped[date] = mapped_column(Date)
    amount_toman: Mapped[Decimal] = mapped_column(Numeric(20, 2))
    kind: Mapped[str] = mapped_column(String(16), default="full")
    period_jy: Mapped[int] = mapped_column(Integer)
    period_jm: Mapped[int] = mapped_column(Integer)
    before_months_left: Mapped[int] = mapped_column(Integer)
    before_due_year: Mapped[int] = mapped_column(Integer)
    before_due_month: Mapped[int] = mapped_column(Integer)
    before_due_day: Mapped[int] = mapped_column(Integer)
    before_last_paid_on: Mapped[date | None] = mapped_column(Date, nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    debt: Mapped[Debt] = relationship(back_populates="payments")


class MonthlyExpense(Base):
    """Recurring monthly cost such as rent. Not included in portfolio reports."""

    __tablename__ = "monthly_expenses"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(64), default="")
    amount_toman: Mapped[Decimal] = mapped_column(Numeric(20, 2))
    due_day: Mapped[int] = mapped_column()
    # Jalali (year, month) in Asia/Tehran when marked paid for that month; NULL = unpaid.
    paid_jy: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    paid_jm: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped[User] = relationship(back_populates="monthly_expenses")


class SpendCategory(Base):
    """Global parent or subcategory for one-off daily spends, shared by every user; only admins change it.

    Archived rows are hidden from pickers but old spends still show their name.
    (COALESCE(parent_id, 0), name_key) is unique through an index created by the migration.
    """

    __tablename__ = "spend_categories"
    __table_args__ = (UniqueConstraint("slug", name="uq_spend_categories_slug"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("spend_categories.id"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(64))
    name_key: Mapped[str] = mapped_column(String(64), default="", server_default="")
    slug: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_seed: Mapped[bool] = mapped_column(Boolean, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    icon: Mapped[str | None] = mapped_column(String(16), nullable=True)
    color: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    parent: Mapped["SpendCategory | None"] = relationship(remote_side="SpendCategory.id")

    @validates("name")
    def _keep_name_key(self, _key, value):
        self.name_key = category_name_key(value)
        return value


def category_name_key(name: str | None) -> str:
    """Matching key for category names: Arabic ي/ك as Persian ی/ک, no ZWNJ, spaces collapsed, case-folded."""
    text = (name or "").replace("\u064a", "\u06cc").replace("\u0643", "\u06a9").replace("\u200c", "")
    return re.sub(r"\s+", " ", text).strip().casefold()


def merchant_name_key(name: str | None) -> str:
    """Normalized key for SMS merchant memory (same normalization as category_name_key, capped at 80 chars)."""
    return category_name_key(name)[:80]


class DailySpend(Base):
    """One-off daily spend in toman. Not part of portfolio value or مانده."""

    __tablename__ = "daily_spends"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("spend_categories.id"), index=True)
    amount_toman: Mapped[Decimal] = mapped_column(Numeric(20, 2))
    spent_on: Mapped[date] = mapped_column(Date, index=True)
    note: Mapped[str] = mapped_column(String(120), default="")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    category_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped[User] = relationship(back_populates="daily_spends")
    category: Mapped[SpendCategory] = relationship()


class MonthlySpendBudget(Base):
    __tablename__ = "monthly_spend_budgets"
    __table_args__ = (
        CheckConstraint("jalali_month BETWEEN 1 AND 12", name="ck_spend_budget_month"),
        CheckConstraint("amount_toman BETWEEN 1 AND 999999999999999", name="ck_spend_budget_amount"),
        Index("ux_spend_budget_total", "user_id", "jalali_year", "jalali_month",
              unique=True, sqlite_where=text("category_id IS NULL")),
        Index("ux_spend_budget_category", "user_id", "jalali_year", "jalali_month", "category_id",
              unique=True, sqlite_where=text("category_id IS NOT NULL")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    jalali_year: Mapped[int] = mapped_column(Integer)
    jalali_month: Mapped[int] = mapped_column(Integer)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("spend_categories.id", ondelete="CASCADE"), index=True)
    amount_toman: Mapped[int] = mapped_column(BigInteger)


class SpendMerchantCategory(Base):
    """Per-user merchant-to-category memory for incoming SMS spends."""

    __tablename__ = "spend_merchant_categories"
    __table_args__ = (UniqueConstraint("user_id", "merchant_key", name="uq_spend_merchant_user_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    merchant_key: Mapped[str] = mapped_column(String(80))
    merchant_label: Mapped[str] = mapped_column(String(80))
    category_id: Mapped[int] = mapped_column(ForeignKey("spend_categories.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    user: Mapped[User] = relationship()
    category: Mapped[SpendCategory] = relationship()


class AdminAuditLog(Base):
    """Append-only log of destructive admin actions (e.g. batch user delete)."""

    __tablename__ = "admin_audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_username: Mapped[str] = mapped_column(String(32))
    action: Mapped[str] = mapped_column(String(32))
    targets_json: Mapped[str] = mapped_column(Text)
    counts_json: Mapped[str] = mapped_column(Text)
    backup_filename: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class DueReminder(Base):
    """One row per reminder sent: (loan, kind, Jalali due date) is sent at most once."""

    __tablename__ = "due_reminders"
    __table_args__ = (UniqueConstraint("debt_id", "kind", "due_date", name="uq_due_reminders_once"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    debt_id: Mapped[int] = mapped_column(Integer, index=True)
    kind: Mapped[str] = mapped_column(String(16))
    due_date: Mapped[str] = mapped_column(String(10))
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
