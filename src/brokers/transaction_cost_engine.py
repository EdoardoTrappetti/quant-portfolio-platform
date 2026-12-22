"""Calculate order commissions and their impact on starting capital."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .broker_database import (
    AppliedTariff, BrokerDatabase, currency_code, decimal_amount, normalize_order_type,
)


@dataclass(frozen=True)
class Order:
    order_type: str
    value: Decimal

    def __post_init__(self):
        object.__setattr__(self, "order_type", normalize_order_type(self.order_type))
        value = decimal_amount(self.value, "order value")
        if value == 0:
            raise ValueError("order value must be positive")
        object.__setattr__(self, "value", value)


@dataclass(frozen=True)
class OrderCost:
    order: Order
    tariff: AppliedTariff
    fee: Decimal

    @property
    def currency(self):
        return self.tariff.rule.currency

    @property
    def cash_flow(self):
        gross_flow = self.order.value
        if self.order.order_type not in ("SELL", "PAC_SELL"):
            gross_flow = -gross_flow
        return gross_flow - self.fee


@dataclass(frozen=True)
class CapitalScenario:
    capital: Decimal
    currency: str
    orders: tuple[OrderCost, ...]

    @property
    def total_fee(self):
        return sum((order.fee for order in self.orders), Decimal("0"))

    @property
    def fee_pct_of_capital(self):
        return self.total_fee * 100 / self.capital

    @property
    def net_cash_flow(self):
        return sum((order.cash_flow for order in self.orders), Decimal("0"))


def calculate_transaction_cost(
    broker, order_value, order_type, *, plan="standard", currency="EUR",
    as_of=None, simulation=False, database=None,
):
    """Calculate fixed fee + percentage of notional, bounded by min and max."""
    order = Order(order_type, order_value)
    db = BrokerDatabase() if database is None else database
    tariff = db.find_tariff(
        broker, plan, order.order_type, currency,
        as_of=date.today() if as_of is None else as_of, simulation=simulation,
    )
    return price_order(order, tariff)


def price_order(order, tariff):
    """Apply a previously resolved tariff to an order."""
    rule = tariff.rule
    if order.order_type != rule.order_type:
        raise ValueError("Order type must match the tariff rule")
    fee = rule.fixed_fee + order.value * rule.percentage_rate / 100
    if rule.minimum_fee is not None:
        fee = max(fee, rule.minimum_fee)
    if rule.maximum_fee is not None:
        fee = min(fee, rule.maximum_fee)
    return OrderCost(order, tariff, fee)


def evaluate_capital_scenario(
    broker, capital, orders, *, plan="standard", currency="EUR",
    as_of=None, simulation=False, database=None,
):
    """Evaluate proposed orders in the same currency as the starting capital."""
    capital = decimal_amount(capital, "capital")
    if capital == 0:
        raise ValueError("capital must be positive")
    currency = currency_code(currency)
    day = date.today() if as_of is None else as_of
    db = BrokerDatabase() if database is None else database
    orders = tuple(orders)
    if not orders:
        return CapitalScenario(capital, currency, ())
    tariffs = db.find_tariffs(
        broker, plan, {order.order_type for order in orders}, currency,
        as_of=day, simulation=simulation,
    )
    order_costs = tuple(price_order(order, tariffs[order.order_type]) for order in orders)
    return CapitalScenario(capital, currency, order_costs)
