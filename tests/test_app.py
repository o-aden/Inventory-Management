import io
import sqlite3
from pathlib import Path

import pytest

from inventory import create_app
from inventory import db as database
from inventory.analysis import forecasts
from inventory.db import open_database, write_transaction
from inventory.demo import EXAMPLE_SKU
from inventory.operations import add_product, get_product, import_sales, product_list


def test_browser_workflows_persist_after_application_restart(app, client, form, db):
    for url in ("/", "/products", "/products/new", "/sales", "/sales/import", "/analysis", "/restocking"):
        assert client.get(url).status_code == 200
    assert client.post("/products/new", data={"csrf_token": "☃"}).status_code == 400
    valid = {"name": "Test Tea", "sku": "TEA", "price": "8.25", "stock": "12", "lead_days": "6"}
    created = form("/products/new", **valid)
    assert created.status_code == 303 and created.location == "/products/1"
    assert form("/products/new", **valid).status_code == 400
    assert b'Test Tea' in client.get("/products?q=tea").data
    assert b'No matching products' in client.get("/products?q=nonexistent").data
    edited = form("/products/1/edit", name="Tea tin", sku="IGNORE", price="9.01", stock="100", lead_days="7")
    assert edited.status_code == 303
    assert get_product(db, 1)["sku"] == "TEA" and get_product(db, 1)["stock"] == 12
    assert form("/products/1/stock", action="replenish", quantity="2").status_code == 303
    assert form("/products/1/stock", action="correct", quantity="8").status_code == 303
    assert form("/sales", product_id="1", quantity="9").status_code == 400
    assert form("/sales", product_id="1", quantity="8").status_code == 303
    csv = io.BytesIO(b"sale_reference,sku,sale_date,quantity\nold,TEA,2026-12-09,4\n")
    assert form("/sales/import", csv_file=(csv, "history.csv")).status_code == 303

    restarted = create_app(app.config).test_client()
    assert b"Tea tin" in restarted.get("/products?q=tea&status=Out+of+Stock").data
    dashboard = restarted.get("/").get_data(as_text=True)
    assert "Tea tin" in dashboard and "1 out of stock" in dashboard
    assert "Tea tin" in restarted.get("/sales").get_data(as_text=True)
    history = restarted.get("/analysis?product_id=1&days=7").get_data(as_text=True)
    assert '"stock": [0]' in history
    assert 'Current calculated reorder point' in history
    assert "Correction" in history and "Replenishment" in history
    restocking = restarted.get("/restocking").get_data(as_text=True)
    assert "1 product is at or below" in restocking
    assert "Out of Stock" in restocking and "84 units" in restocking
    assert get_product(db, 1)["stock"] == 0
    assert restarted.get("/products/999").status_code == 404
    assert restarted.get("/sales/example.csv").status_code == 404


def test_empty_database_is_explicit_and_reinitialization_preserves_data(app, tmp_path, today):
    path = tmp_path / "separate.sqlite"
    isolated = create_app({**app.config, "DATABASE": path})
    response = isolated.test_client().get("/")
    assert response.status_code == 503
    assert b"Initialize the selected database" in response.data
    with pytest.raises(sqlite3.OperationalError), open_database(path, existing=True):
        pytest.fail("Opening an existing database must fail when the file is missing.")
    assert not path.exists()
    runner = isolated.test_cli_runner()
    assert runner.invoke(args=["init-db"]).exit_code == 0
    with open_database(path, existing=True) as db, write_transaction(db):
        add_product(db, "Keep", "KEEP", "1", 2, 3, today)
    assert runner.invoke(args=["init-db"]).exit_code == 0
    assert b"Keep" in isolated.test_client().get("/products").data


def test_failed_initialization_rolls_back_schema_and_marker(tmp_path, monkeypatch):
    schema = tmp_path / "invalid.sql"
    schema.write_text("CREATE TABLE partial (id INTEGER); CREATE TABLE broken (;", encoding="utf-8")
    monkeypatch.setattr(database, "SCHEMA", schema)
    with open_database(tmp_path / "failed.sqlite") as connection:
        with pytest.raises(sqlite3.OperationalError):
            database.initialize(connection)
        assert not connection.in_transaction
        assert database.database_id(connection) == 0
        assert connection.execute("SELECT name FROM sqlite_schema").fetchall() == []


def test_csv_upload_limit_includes_multipart_form_data(app, form, db):
    csv = io.BytesIO(b"a" * app.config["MAX_CONTENT_LENGTH"])
    response = form("/sales/import", csv_file=(csv, "history.csv"))
    assert response.status_code == 413
    assert b"The upload request exceeds 2 MiB" in response.data
    assert db.execute("SELECT COUNT(*) FROM sale").fetchone()[0] == 0


def test_demo_setup_download_and_safe_reset(app, db, today):
    with write_transaction(db):
        add_product(db, "Real inventory", "REAL", "5", 12, 4, today)
    runner = app.test_cli_runner()
    path = Path(app.config["DEMO_DATABASE"])
    missing = runner.invoke(args=["seed-demo", "--reset"])
    assert missing.exit_code != 0 and not path.exists()

    with open_database(path) as genuine:
        db.backup(genuine)
    refused = runner.invoke(args=["seed-demo", "--reset"])
    assert refused.exit_code != 0 and "not a marked demo database" in refused.output
    refused = runner.invoke(args=["seed-demo"])
    assert refused.exit_code != 0 and "already exists" in refused.output
    with open_database(path, existing=True) as genuine:
        assert get_product(genuine, 1)["sku"] == "REAL"

    demo_path = path.with_name("clean-demo.sqlite")
    app.config["DEMO_DATABASE"] = demo_path
    seeded = runner.invoke(args=["seed-demo"])
    assert seeded.exit_code == 0, seeded.output
    assert runner.invoke(args=["seed-demo"]).exit_code != 0
    demo_app = create_app({**app.config, "DATABASE": demo_path})
    client = demo_app.test_client()
    assert b"Demo data" in client.get("/").data
    download = client.get("/sales/example.csv")
    assert download.status_code == 200
    assert "demo-historical-sales.csv" in download.headers["Content-Disposition"]

    with open_database(demo_path, existing=True) as sample:
        products = product_list(sample)
        assert {(p["name"], p["sku"], p["price_cents"]) for p in products} == {
            ("Rice (5 kg)", "RIC-001", 1999), ("Cereal", "CRL-007", 599), ("Coffee", "COF-008", 1499),
            ("Tea", "TEA-009", 499), ("Milk", "MLK-006", 549), ("Flour", "FLR-005", 699),
            ("Sugar", "SGR-004", 349), ("Bottled Water (24 Pack)", "WTR-010", 449),
            ("Pasta", "PST-002", 249), ("Olive Oil", "OIL-003", 1799),
        }
        by_id = forecasts(sample, products, today)
        by_name = {p["name"]: by_id[p["id"]] for p in products}
        assert by_name["Coffee"].status == "Healthy"
        assert by_name["Tea"].limited_history
        assert by_name["Milk"].status == "Reorder Needed"
        assert by_name["Olive Oil"].status == "Out of Stock" and by_name["Olive Oil"].reorder_eligible
        assert by_name["Sugar"].status == "Out of Stock" and by_name["Sugar"].units_sold == 0
        assert by_name["Pasta"].status == "Low Stock" and by_name["Pasta"].units_sold == 0
        assert by_name["Milk"].suggested_order != by_name["Olive Oil"].suggested_order
        assert sample.execute("PRAGMA foreign_key_check").fetchall() == []
        assert sample.execute(
            """SELECT p.id FROM product p JOIN stock_movement m ON m.product_id = p.id
               GROUP BY p.id HAVING SUM(m.quantity_change) <> p.stock"""
        ).fetchall() == []
        example = next(product for product in products if product["sku"] == EXAMPLE_SKU)
        assert download.data.count(b",TEA-009,") == 5
        with write_transaction(sample):
            assert import_sales(sample, download.data, today) == 5
        assert get_product(sample, example["id"])["stock"] == example["stock"]

    reset = runner.invoke(args=["seed-demo", "--reset"])
    assert reset.exit_code == 0, reset.output
    with open_database(demo_path, existing=True) as sample:
        assert sample.execute("SELECT COUNT(*) FROM sale WHERE sale_reference IS NOT NULL").fetchone()[0] == 0
    assert get_product(db, 1)["stock"] == 12
