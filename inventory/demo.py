"""Deterministic sample inventory and a matching historical sales example."""

import csv
import io
import random
import sqlite3
from datetime import timedelta
from pathlib import Path

import click
from flask import current_app
from flask.cli import with_appcontext

from .db import DEMO_DATABASE_ID, database_id, initialize, open_database, write_transaction
from .operations import CSV_COLUMNS, add_product, adjust_stock, record_sale


EXAMPLE_SKU = "TEA-009"

# Name, SKU, price, opening stock, lead time, tracking age, sales interval, sale size.
DEMO_PRODUCTS = (
    ("Coffee", "COF-008", "14.99", 88, 7, 59, 2, 6),
    ("Milk", "MLK-006", "5.49", 52, 12, 59, 3, 3),
    ("Olive Oil", "OIL-003", "17.99", 33, 10, 59, 3, 2),
    ("Rice (5 kg)", "RIC-001", "19.99", 28, 14, 59, 12, 1),
    ("Cereal", "CRL-007", "5.99", 30, 5, 59, 5, 2),
    ("Flour", "FLR-005", "6.99", 44, 4, 59, 6, 2),
    ("Bottled Water (24 Pack)", "WTR-010", "4.49", 44, 3, 59, 4, 2),
    ("Pasta", "PST-002", "2.49", 4, 9, 59, 0, 0),
    ("Sugar", "SGR-004", "3.49", 0, 7, 59, 0, 0),
    ("Tea", EXAMPLE_SKU, "4.99", 26, 8, 4, 2, 3),
)


def example_csv(tracking_start):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(CSV_COLUMNS)
    for days_before, quantity in ((16, 3), (12, 4), (8, 5), (5, 3), (1, 4)):
        sold_on = tracking_start - timedelta(days=days_before)
        writer.writerow((f"DEMO-TEA-{sold_on:%Y%m%d}", EXAMPLE_SKU, sold_on.isoformat(), quantity))
    return output.getvalue()


def seed(db, today):
    rng = random.Random(3506)
    for name, sku, price, opening, lead_days, age, interval, sale_size in DEMO_PRODUCTS:
        start = today - timedelta(days=age)
        product_id = add_product(db, name, sku, price, opening, lead_days, start)
        stock = opening
        for offset in range(1, age + 1):
            when = start + timedelta(days=offset)
            if sku == "COF-008" and offset in (17, 35, 50):
                stock = adjust_stock(db, product_id, "replenish", 54, when)
            if interval and offset % interval == 0 and stock:
                quantity = min(stock, sale_size + rng.randrange(0, 2))
                record_sale(db, product_id, quantity, when)
                stock -= quantity
        if sku == "OIL-003" and stock > 0:
            adjust_stock(db, product_id, "correct", 0, today)
        if sku == "COF-008":
            adjust_stock(db, product_id, "correct", stock + 2, today)
        if sku == "MLK-006":
            adjust_stock(db, product_id, "replenish", 5, today)


def prepare_demo(path, today, *, reset=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not reset:
        # An exclusive create refuses any existing file, including a symlink.
        try:
            path.touch(exist_ok=False)
        except FileExistsError as exc:
            raise ValueError("A file already exists at the demo path. Use seed-demo --reset for a marked demo database.") from exc
    elif path.is_symlink() or not path.is_file():
        raise ValueError("No existing demo database to reset. Run seed-demo to create it.")

    with open_database(path, existing=True) as db:
        if not reset:
            initialize(db, DEMO_DATABASE_ID)
        with write_transaction(db):
            if database_id(db) != DEMO_DATABASE_ID:
                raise ValueError("The designated file is not a marked demo database. It was left untouched.")
            if reset:
                db.execute("DELETE FROM stock_movement")
                db.execute("DELETE FROM sale")
                db.execute("DELETE FROM product")
            seed(db, today)


@click.command("seed-demo")
@click.option("--reset", is_flag=True, help="Recreate only the existing, marked demonstration database.")
@with_appcontext
def seed_demo_command(reset):
    """Create or explicitly reset the dedicated demo database."""
    path = current_app.config["DEMO_DATABASE"]
    try:
        prepare_demo(path, current_app.config["TODAY"](), reset=reset)
    except (ValueError, OSError, sqlite3.Error) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Simulated inventory ready at {path}")
    click.echo("Download the matching example CSV from Sales > Import historical CSV.")
