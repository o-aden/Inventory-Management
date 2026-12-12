"""Daily inventory balances and shared demand-based inventory calculations."""

from dataclasses import dataclass
from datetime import date, timedelta


OBSERVATION_DAYS = 30
LIMITED_HISTORY_DAYS = 7
ADDITIONAL_COVERAGE_DAYS = 14
LOW_STOCK_UNITS = 5
HISTORY_RANGES = (7, 30, 60)


@dataclass(frozen=True)
class Forecast:
    observed_days: int
    units_sold: int
    average_daily_sales: float
    days_remaining: float | None
    reorder_point: int | None
    reorder_eligible: bool
    target_stock: int | None
    suggested_order: int | None
    days_to_reorder: float | None
    status: str

    @property
    def limited_history(self):
        return self.units_sold > 0 and self.observed_days < LIMITED_HISTORY_DAYS


def calculate_forecast(stock, lead_days, observed_days, units_sold):
    if not units_sold:
        status = "Out of Stock" if stock == 0 else "Low Stock" if stock <= LOW_STOCK_UNITS else "Healthy"
        return Forecast(observed_days, 0, 0.0, 0.0 if stock == 0 else None,
                        None, False, None, None, None, status)

    average = units_sold / observed_days
    # Ceiling with integer arithmetic avoids rounding a near-integer float.
    reorder_point = (units_sold * lead_days + observed_days - 1) // observed_days
    target = (units_sold * (lead_days + ADDITIONAL_COVERAGE_DAYS) + observed_days - 1) // observed_days
    eligible = stock <= reorder_point
    status = "Out of Stock" if stock == 0 else "Reorder Needed" if eligible else "Healthy"
    return Forecast(
        observed_days, units_sold, average, stock / average, reorder_point, eligible, target,
        max(1, target - stock) if eligible else 0,
        max(0, (stock - reorder_point) / average), status,
    )


def forecasts(db, products, today):
    cutoff = today - timedelta(days=OBSERVATION_DAYS - 1)
    recent = dict(db.execute(
        """SELECT product_id, SUM(quantity) FROM sale
           WHERE sold_on BETWEEN ? AND ? GROUP BY product_id""",
        (cutoff.isoformat(), today.isoformat()),
    ))
    earliest_imports = dict(db.execute(
        "SELECT product_id, MIN(sold_on) FROM sale WHERE sale_reference IS NOT NULL GROUP BY product_id"
    ))
    result = {}
    for product in products:
        product_id = product["id"]
        known_start = min(product["tracking_start"], earliest_imports.get(product_id, product["tracking_start"]))
        start = max(cutoff, date.fromisoformat(known_start))
        days = max(1, (today - start).days + 1)
        # All sales follow the tracking or historical-import date rules. None can
        # fall before known_start, so the calendar cutoff suffices for the sum.
        result[product_id] = calculate_forecast(product["stock"], product["lead_days"], days,
                                                recent.get(product_id, 0))
    return result


def daily_balances(db, product, end, days):
    start = max(date.fromisoformat(product["tracking_start"]), end - timedelta(days=days - 1))
    product_id = product["id"]
    opening_balance = db.execute(
        """SELECT COALESCE(SUM(quantity_change), 0) FROM stock_movement
           WHERE product_id = ? AND moved_on < ?""",
        (product_id, start.isoformat()),
    ).fetchone()[0]
    changes = dict(db.execute(
        """SELECT moved_on, SUM(quantity_change) FROM stock_movement
           WHERE product_id = ? AND moved_on BETWEEN ? AND ? GROUP BY moved_on""",
        (product_id, start.isoformat(), end.isoformat()),
    ))
    balances = []
    balance = opening_balance
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        balance += changes.get(day.isoformat(), 0)
        balances.append((day, balance))
    return balances


def recent_movements(db, product_id, first_day, last_day, limit=20):
    return db.execute(
        """SELECT * FROM stock_movement WHERE product_id = ? AND moved_on BETWEEN ? AND ?
           ORDER BY moved_on DESC, id DESC LIMIT ?""",
        (product_id, first_day.isoformat(), last_day.isoformat(), limit),
    ).fetchall()
