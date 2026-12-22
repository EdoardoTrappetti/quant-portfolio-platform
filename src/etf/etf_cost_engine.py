"""Estimate ETF holding and trading costs using the existing ETF database."""

from dataclasses import dataclass
from decimal import Decimal
from sqlite3 import Connection

from ..brokers.broker_database import currency_code, decimal_amount, iso_date, required_text

ZERO = Decimal("0")


class ETFCostDataError(LookupError):
    """A required ETF, listing or cost record is missing or ambiguous."""


@dataclass(frozen=True)
class TER:
    isin: str
    annual_percent: Decimal
    valid_from: str
    source: str
    cost_type: str = "TER"


@dataclass(frozen=True)
class HoldingCost:
    ter: TER
    currency: str
    cost: Decimal


@dataclass(frozen=True)
class TradingCost:
    listing_id: int
    side: str
    trading_currency: str
    account_currency: str
    mid_notional: Decimal
    execution_notional: Decimal
    spread_cost: Decimal
    fx_cost: Decimal

    @property
    def total(self):
        return self.spread_cost + self.fx_cost


def _positive(value, label):
    amount = decimal_amount(value, label)
    if amount == ZERO:
        raise ValueError(f"{label} must be positive")
    return amount


class ETFCostEngine:
    """Use an initialized ETF connection. The caller owns its transactions."""

    def __init__(self, connection: Connection):
        self.connection = connection

    def record_ter(self, isin, annual_percent, *, valid_from, source):
        """Record a dated TER in percentage points. Repeating a record is safe."""
        return self._record_annual_cost(isin, "TER", annual_percent, valid_from, source)

    def record_kid_ongoing(self, isin, annual_percent, *, valid_from, source):
        """Store KID ongoing charges independently from the published TER."""
        return self._record_annual_cost(isin, "KID_ONGOING", annual_percent, valid_from, source)

    def _record_annual_cost(self, isin, cost_type, annual_percent, valid_from, source):
        isin = required_text(isin, "isin").upper()
        percent = decimal_amount(annual_percent, "annual_percent")
        if percent > 100:
            raise ValueError("annual_percent must be at most 100")
        # The existing SQLite column has REAL affinity.
        stored_percent = float(percent)
        start = iso_date(valid_from)
        source = required_text(source, "source")

        # The first write serializes registrations in SQLite. Existing records
        # keep their original source and value.
        self.connection.execute(
            """INSERT INTO etf_costs (isin, cost_type, cost_value, valid_from, source)
               SELECT m.isin, ?, ?, ?, ?
               FROM etf_master m
               WHERE m.isin = ? AND NOT EXISTS (
                   SELECT 1 FROM etf_costs c
                   WHERE c.isin = m.isin AND c.cost_type = ? AND c.valid_from = ?
               )""",
            (cost_type, stored_percent, start, source, isin, cost_type, start),
        )
        record = self._get_annual_cost(isin, start, (cost_type,))
        if record.valid_from != start:
            raise ETFCostDataError(f"No {cost_type} could be recorded for {isin} on {start}")
        if record.annual_percent != Decimal(str(stored_percent)) or record.source != source:
            raise ValueError(f"A different {cost_type} is already recorded for {isin} on {start}")
        return record

    def get_ter(self, isin, *, as_of):
        return self._get_annual_cost(isin, as_of, ("TER",))

    def get_annual_cost(self, isin, *, as_of):
        """Use the latest KID cost, falling back to TER when no KID covers the date."""
        return self._get_annual_cost(isin, as_of, ("TER", "KID_ONGOING"))

    def _get_annual_cost(self, isin, as_of, types):
        isin = required_text(isin, "isin").upper()
        day = iso_date(as_of)
        placeholders = ", ".join("?" for _ in types)
        rows = self.connection.execute(
            f"""SELECT cost_value, valid_from, source, cost_type
                FROM etf_costs
                WHERE isin = ? AND valid_from <= ? AND cost_type IN ({placeholders})
                ORDER BY (cost_type = 'KID_ONGOING') DESC, valid_from DESC LIMIT 2""",
            (isin, day, *types),
        ).fetchall()
        if not rows:
            raise ETFCostDataError(f"No dated annual cost for {isin} on {day}")
        rate, start, source, cost_type = rows[0]
        if len(rows) > 1 and rows[1][1] == start and rows[1][3] == cost_type:
            raise ETFCostDataError(f"Ambiguous {cost_type} for {isin} from {start}")
        try:
            percent = decimal_amount(rate, cost_type)
            start = iso_date(start)
            source = required_text(source, "source")
            if percent > 100:
                raise ValueError("Annual cost exceeds 100 percent")
        except ValueError as exc:
            raise ETFCostDataError(f"Invalid {cost_type} record for {isin} on {day}") from exc
        return TER(isin, percent, start, source, cost_type)

    def estimate_holding(self, isin, position_value, *, currency, as_of, days=365):
        """Prorate the as-of annual cost on a constant position value using days / 365."""
        value = decimal_amount(position_value, "position_value")
        currency = currency_code(currency)
        if type(days) is not int or days < 0:
            raise ValueError("days must be a nonnegative integer")
        ter = self.get_annual_cost(isin, as_of=as_of)
        cost = value * ter.annual_percent * days / (100 * 365)
        return HoldingCost(ter, currency, cost)

    def estimate_trade(
        self, listing_id, quantity, *, side, bid, ask, account_currency,
        fx_rate=None, fx_fee_percent=None,
    ):
        """Estimate one execution against the midpoint, in account currency.

        fx_rate is units of account currency per unit of trading currency.
        The FX fee is a percentage of the estimated executed notional in account
        currency. BUY executes at the ask and SELL at the bid.
        """
        if type(listing_id) is not int or listing_id <= 0:
            raise ValueError("listing_id must be a positive integer")
        side = required_text(side, "side").upper()
        if side not in ("BUY", "SELL"):
            raise ValueError("side must be BUY or SELL")
        shares = _positive(quantity, "quantity")
        bid = _positive(bid, "bid")
        ask = _positive(ask, "ask")
        if bid > ask:
            raise ValueError("bid cannot exceed ask")
        account = currency_code(account_currency)
        listing = self.connection.execute(
            "SELECT trading_currency FROM etf_listings WHERE listing_id = ?", (listing_id,),
        ).fetchone()
        if listing is None:
            raise ETFCostDataError(f"Unknown ETF listing: {listing_id}")
        trading = currency_code(listing[0])
        if account == trading:
            if fx_rate is not None or fx_fee_percent is not None:
                raise ValueError("Omit FX inputs when the trading and account currency match")
            rate, fee_percent = Decimal("1"), ZERO
        else:
            if fx_rate is None or fx_fee_percent is None:
                raise ValueError("Different currencies require fx_rate and fx_fee_percent")
            rate = _positive(fx_rate, "fx_rate")
            fee_percent = decimal_amount(fx_fee_percent, "fx_fee_percent")
            if fee_percent > 100:
                raise ValueError("fx_fee_percent must be at most 100")
        execution_price = ask if side == "BUY" else bid
        execution_notional = shares * execution_price * rate
        return TradingCost(
            listing_id=listing_id,
            side=side,
            trading_currency=trading,
            account_currency=account,
            mid_notional=shares * (bid + ask) * rate / 2,
            execution_notional=execution_notional,
            spread_cost=shares * (ask - bid) * rate / 2,
            fx_cost=execution_notional * fee_percent / 100,
        )
