from datetime import timedelta

import pytest

from inventory.analysis import calculate_forecast, daily_balances, forecasts
from inventory.db import write_transaction
from inventory.operations import add_product, adjust_stock, get_product, import_sales, record_sale


def test_history_starts_at_tracking_and_carries_stock_into_range(db, today):
    start = today - timedelta(days=8)
    with write_transaction(db):
        product_id = add_product(db, "Coffee", "COF", "12", 15, 4, start)
        record_sale(db, product_id, 2, start + timedelta(days=1))
        adjust_stock(db, product_id, "replenish", 6, today - timedelta(days=4))
        record_sale(db, product_id, 3, today - timedelta(days=4))
        adjust_stock(db, product_id, "correct", 14, today - timedelta(days=1))
    product = get_product(db, product_id)
    full = daily_balances(db, product, today, 60)
    assert full[0] == (start, 15)
    assert [units for _, units in full] == [15, 13, 13, 13, 16, 16, 16, 14, 14]
    assert daily_balances(db, product, today, 7) == full[2:]
    assert full[-1] == (today, product["stock"])
    assert daily_balances(db, product, start - timedelta(days=1), 7) == []


def test_forecast_uses_both_sale_sources_and_inclusive_30_day_window(db, today):
    cutoff = today - timedelta(days=29)
    start = today - timedelta(days=10)
    with write_transaction(db):
        product_id = add_product(db, "Coffee", "COF", "12", 32, 7, start)
        historical = ("sale_reference,sku,sale_date,quantity\n"
                      f"older,COF,{cutoff - timedelta(days=1)},100\n"
                      f"first-in-window,COF,{cutoff},18\n")
        import_sales(db, historical.encode(), today)
        record_sale(db, product_id, 12, today)
    product = get_product(db, product_id)
    forecast = forecasts(db, [product], today)[product_id]
    assert forecast.observed_days == 30
    assert forecast.units_sold == 30
    assert forecast.average_daily_sales == 1
    assert forecast.days_remaining == 20
    assert forecast.reorder_point == 7
    assert forecast.target_stock == 21
    assert forecast.suggested_order == 0
    assert forecast.days_to_reorder == 13
    assert forecast.status == "Healthy"


def test_short_observation_period_includes_days_without_sales_and_expands_on_import(db, today):
    with write_transaction(db):
        product_id = add_product(db, "Tea", "TEA", "12", 4, 3, today - timedelta(days=2))
        record_sale(db, product_id, 1, today - timedelta(days=1))
    product = get_product(db, product_id)
    forecast = forecasts(db, [product], today)[product_id]
    assert forecast.observed_days == 3
    assert forecast.average_daily_sales == pytest.approx(1 / 3)
    assert forecast.days_remaining == 9
    assert forecast.limited_history and forecast.reorder_point == 1
    with write_transaction(db):
        historical = f"sale_reference,sku,sale_date,quantity\npast,TEA,{today - timedelta(days=7)},3\n"
        import_sales(db, historical.encode(), today)
    updated = forecasts(db, [product], today)[product_id]
    assert updated.observed_days == 8 and not updated.limited_history
    assert updated.average_daily_sales == 0.5
    assert updated.days_remaining == 6
    assert updated.reorder_point == 2


def test_reorder_uses_exact_rate_and_one_unit_minimum():
    slow = calculate_forecast(stock=1, lead_days=1, observed_days=30, units_sold=1)
    assert slow.reorder_point == slow.target_stock == 1
    assert slow.reorder_eligible and slow.suggested_order == 1
    assert slow.days_to_reorder == 0 and slow.status == "Reorder Needed"
    faster = calculate_forecast(stock=7, lead_days=4, observed_days=12, units_sold=20)
    assert faster.average_daily_sales == pytest.approx(20 / 12)
    assert faster.reorder_point == 7 and faster.target_stock == 30
    assert faster.suggested_order == 23 and faster.days_remaining == pytest.approx(4.2)


@pytest.mark.parametrize("stock,units,status,eligible,days,quantity", [
    (0, 6, "Out of Stock", True, 0, 42),
    (0, 0, "Out of Stock", False, 0, None),
    (5, 0, "Low Stock", False, None, None),
    (6, 0, "Healthy", False, None, None),
    (1, 1, "Reorder Needed", True, 3, 6),
    (4, 1, "Healthy", False, 12, 0),
])
def test_stock_status_precedence_and_independent_reorder_eligibility(stock, units, status, eligible, days, quantity):
    forecast = calculate_forecast(stock, lead_days=7, observed_days=3, units_sold=units)
    assert forecast.status == status and forecast.reorder_eligible is eligible
    assert forecast.days_remaining == days and forecast.suggested_order == quantity
    if not units:
        assert forecast.reorder_point is None and forecast.days_to_reorder is None
