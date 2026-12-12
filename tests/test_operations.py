import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest

from inventory.db import open_database, write_transaction
from inventory.operations import (
    MAX_VALUE, InventoryError, add_product, adjust_stock, edit_product, get_product, import_sales, record_sale,
)


def test_add_and_edit_product_preserves_initial_stock_and_tracking(db, today):
    with write_transaction(db):
        product_id = add_product(db, "Coffee", " cof-1 ", "10.09", "0", "7", today)
        edit_product(db, product_id, "Dark coffee", "12.50", "8")
    assert dict(get_product(db, product_id)) == {
        "id": product_id, "name": "Dark coffee", "sku": "COF-1", "price_cents": 1250,
        "stock": 0, "lead_days": 8, "tracking_start": today.isoformat(),
    }
    movement = db.execute("SELECT kind, moved_on, quantity_change FROM stock_movement").fetchone()
    assert tuple(movement) == ("INITIAL_STOCK", today.isoformat(), 0)
    with pytest.raises(InventoryError, match="SKU already"), write_transaction(db):
        add_product(db, "Different", "cof-1", "1.00", 4, 2, today)
    assert db.execute("SELECT COUNT(*) FROM product").fetchone()[0] == 1


@pytest.mark.parametrize("field,value", [
    ("name", " "), ("sku", ""), ("price", "0"), ("price", "3.222"),
    ("stock", "-1"), ("stock", "0.5"), ("lead_days", "0"), ("lead_days", "2.5"),
])
def test_invalid_product_rejected(db, today, field, value):
    data = {"name": "Coffee", "sku": "COF-01", "price": "8.99", "stock": 5, "lead_days": 4}
    data[field] = value
    with pytest.raises(InventoryError), write_transaction(db):
        add_product(db, **data, today=today)
    assert db.execute("SELECT COUNT(*) FROM product").fetchone()[0] == 0


def test_inventory_operations_reconcile_and_reject_invalid_changes(db, today):
    with write_transaction(db):
        product_id = add_product(db, "Coffee", "COF", "12", 10, 5, today)
        assert record_sale(db, product_id, 3, today) == 3
        assert adjust_stock(db, product_id, "replenish", 6, today) == 13
        assert adjust_stock(db, product_id, "correct", 11, today) == 11
    for quantity in ("0", "-1", "1.5", "12"):
        with pytest.raises(InventoryError), write_transaction(db):
            record_sale(db, product_id, quantity, today)
    for action, quantity in (("replenish", 0), ("correct", -1), ("correct", 11)):
        with pytest.raises(InventoryError), write_transaction(db):
            adjust_stock(db, product_id, action, quantity, today)
    rows = db.execute("SELECT kind, quantity_change, sale_id FROM stock_movement ORDER BY id").fetchall()
    assert [(row["kind"], row["quantity_change"]) for row in rows] == [
        ("INITIAL_STOCK", 10), ("SALE", -3), ("REPLENISHMENT", 6), ("CORRECTION", -2),
    ]
    sale = db.execute("SELECT * FROM sale").fetchone()
    assert sale["product_id"] == product_id and sale["quantity"] == 3 and sale["sold_on"] == today.isoformat()
    assert rows[1]["sale_id"] == sale["id"]
    assert get_product(db, product_id)["stock"] == sum(row["quantity_change"] for row in rows)


def test_failed_movement_rolls_back_product_sale_and_balance(db, today):
    with write_transaction(db):
        product_id = add_product(db, "Coffee", "COF", "12", 10, 5, today)
    db.execute("""
        CREATE TRIGGER fail_movement BEFORE INSERT ON stock_movement
        BEGIN SELECT RAISE(ABORT, 'test movement failure'); END
    """)
    with pytest.raises(sqlite3.IntegrityError, match="test movement failure"), write_transaction(db):
        record_sale(db, product_id, 5, today)
    with pytest.raises(sqlite3.IntegrityError, match="test movement failure"), write_transaction(db):
        add_product(db, "Filters", "FLT", "5", 0, 2, today)
    with pytest.raises(sqlite3.IntegrityError, match="test movement failure"), write_transaction(db):
        adjust_stock(db, product_id, "replenish", 8, today)
    assert db.execute("SELECT COUNT(*) FROM sale").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM product").fetchone()[0] == 1
    assert db.execute("SELECT COUNT(*) FROM stock_movement").fetchone()[0] == 1
    assert get_product(db, product_id)["stock"] == 10


def test_replenishment_checks_cumulative_stock_limit(db, today):
    with write_transaction(db):
        product_id = add_product(db, "Coffee", "COF", "12", MAX_VALUE - 1, 5, today)
        assert adjust_stock(db, product_id, "replenish", 1, today) == MAX_VALUE
    with pytest.raises(InventoryError, match="Stock cannot exceed"), write_transaction(db):
        adjust_stock(db, product_id, "replenish", 1, today)
    assert get_product(db, product_id)["stock"] == MAX_VALUE
    assert db.execute("SELECT COUNT(*) FROM stock_movement").fetchone()[0] == 2


def test_overlapping_sales_cannot_oversell(app, db, today):
    with write_transaction(db):
        product_id = add_product(db, "Coffee", "COF", "10", 5, 3, today)
    start = Barrier(2, timeout=5)

    def submit():
        with open_database(app.config["DATABASE"], existing=True) as connection:
            start.wait()
            try:
                with write_transaction(connection):
                    record_sale(connection, product_id, 4, today)
            except InventoryError:
                return "rejected"
            return "recorded"

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(submit)
        second = pool.submit(submit)
        assert sorted([first.result(), second.result()]) == ["recorded", "rejected"]
    assert get_product(db, product_id)["stock"] == 1
    assert db.execute("SELECT COUNT(*) FROM sale").fetchone()[0] == 1


HEADER = "sale_reference,sku,sale_date,quantity\n"


def test_historical_import_persists_without_stock_or_movement_changes(db, today):
    with write_transaction(db):
        product_id = add_product(db, "Tea", "TEA", "8", 10, 3, today)
        csv = ("\ufeff" + HEADER + 'first,tea,2026-12-08,2\n"second, quoted",TEA,2026-12-10,5\n').encode()
        assert import_sales(db, csv, today) == 2
    assert get_product(db, product_id)["stock"] == 10
    assert db.execute("SELECT COUNT(*) FROM stock_movement").fetchone()[0] == 1
    assert db.execute("SELECT SUM(quantity) FROM sale").fetchone()[0] == 7
    with pytest.raises(InventoryError, match="Duplicate sale reference"), write_transaction(db):
        import_sales(db, (HEADER + "new,TEA,2026-12-07,1\nfirst,TEA,2026-12-08,2\n").encode(), today)
    assert db.execute("SELECT COUNT(*) FROM sale").fetchone()[0] == 2


@pytest.mark.parametrize("csv,error", [
    (b"", "exactly these columns"),
    (b"sku,sale_date,quantity\nTEA,2026-12-07,2\n", "exactly these columns"),
    (HEADER.encode(), "no sale records"),
    ((HEADER + "first,TEA,2026-12-08,2\nfirst,TEA,2026-12-07,1\n").encode(), "Duplicate"),
    ((HEADER + "first,TEA,2026-12-08,2\nother,TEA,2026-12-10,1\n").encode(), "must be before"),
    ((HEADER + "first,TEA,2026-12-08,2\nother,TEA,2026-12-12,1\n").encode(), "future"),
    ((HEADER + "first,TEA,2026-12-08,2\nother,TEA,2026-11-31,1\n").encode(), "valid calendar date"),
    ((HEADER + "first,TEA,2026-12-08,2\nother,TEA,20261208,1\n").encode(), "YYYY-MM-DD"),
    ((HEADER + "first,TEA,2026-12-08,2\nother,TEA,2026-12-07,0\n").encode(), "whole number"),
    ((HEADER + "first,TEA,2026-12-08,2\nother,XYZ,2026-12-07,2\n").encode(), "does not match"),
    ((HEADER + 'first,TEA,2026-12-08,2\n"unclosed,TEA,2026-12-07,2\n').encode(), "malformed CSV"),
    ((HEADER + "first,TEA,2026-12-08,2\nother,TEA,2026-12-07\n").encode(), "four values"),
    ((HEADER + "first,TEA,2026-12-08,2\n,TEA,2026-12-07,1\n").encode(), "Sale reference"),
])
def test_invalid_csv_is_all_or_nothing(db, today, csv, error):
    with write_transaction(db):
        product_id = add_product(db, "Tea", "TEA", "8", 10, 3, today - timedelta(days=1))
    with pytest.raises(InventoryError, match=error), write_transaction(db):
        import_sales(db, csv, today)
    assert db.execute("SELECT COUNT(*) FROM sale").fetchone()[0] == 0
    assert get_product(db, product_id)["stock"] == 10
    assert db.execute("SELECT COUNT(*) FROM stock_movement").fetchone()[0] == 1
