"""Flask views and form handling."""

import secrets
import sqlite3
from datetime import date
from pathlib import Path

from flask import (
    Blueprint, Response, abort, current_app, flash, g, redirect, render_template, request, session, url_for,
)

from . import analysis, operations as inventory
from .db import DEMO_DATABASE_ID, MAIN_DATABASE_ID, database_id, get_db, write_transaction
from .demo import EXAMPLE_SKU, example_csv


main = Blueprint("main", __name__)
SALES_PER_PAGE = 25
STATUS_ORDER = {"Out of Stock": 0, "Reorder Needed": 1, "Low Stock": 2, "Healthy": 3}


@main.before_request
def prepare_request():
    g.today = current_app.config["TODAY"]()
    if request.method == "POST":
        expected = session.get("csrf_token", "").encode()
        submitted = request.form.get("csrf_token", "").encode()
        if not expected or not secrets.compare_digest(expected, submitted):
            abort(400, "This form has expired. Open the page again before submitting.")

    database = Path(current_app.config["DATABASE"])
    identity = database_id(get_db()) if database.exists() else None
    if identity not in {MAIN_DATABASE_ID, DEMO_DATABASE_ID}:
        abort(503, "Initialize the selected database with the setup command in the README, then refresh.")
    g.is_demo = identity == DEMO_DATABASE_ID


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def formatted_date(value, year=True):
    if isinstance(value, str):
        value = date.fromisoformat(value)
    label = f"{value:%b} {value.day}"
    return f"{label}, {value.year}" if year else label


@main.app_context_processor
def template_context():
    return {"csrf_token": csrf_token, "today": getattr(g, "today", None), "status_order": STATUS_ORDER}


@main.app_template_filter("day")
def day_filter(value, year=True):
    return formatted_date(value, year)


@main.app_template_filter("number")
def number_filter(value):
    return f"{value:,}"


@main.app_template_filter("money")
def money_filter(cents):
    return f"{cents // 100:,}.{cents % 100:02d}"


@main.app_template_filter("estimate")
def estimate_filter(value, precision=1):
    if value is None:
        return "Unavailable"
    if 0 < value < 10 ** -precision:
        return f"<{10 ** -precision:.{precision}f}"
    return f"{value:,.{precision}f}".rstrip("0").rstrip(".")


@main.app_errorhandler(400)
@main.app_errorhandler(404)
@main.app_errorhandler(413)
@main.app_errorhandler(503)
def http_error(error):
    messages = {
        404: ("Page unavailable", "The requested page or product could not be found."),
        413: ("Upload too large", "The upload request exceeds 2 MiB. Choose a smaller CSV file."),
        503: ("Database unavailable", error.description),
    }
    title, message = messages.get(error.code, ("Form could not be submitted", error.description))
    return render_template("error.html", title=title, message=message), error.code


@main.errorhandler(sqlite3.OperationalError)
def database_error(error):
    current_app.logger.error("Inventory database operation failed: %s", error)
    message = "Check that the database exists and that the application can read and write it."
    return render_template("error.html", title="Database unavailable", message=message), 503


def product_or_404(product_id):
    product = inventory.get_product(get_db(), product_id)
    if product is None:
        abort(404)
    return product


def chart_data(balances, reorder_point=None):
    return {
        "labels": [formatted_date(day, year=False) for day, _ in balances],
        "stock": [stock for _, stock in balances],
        "reorderPoint": reorder_point,
    }


@main.get("/")
def dashboard():
    db = get_db()
    products = inventory.product_list(db)
    forecasts = analysis.forecasts(db, products, g.today)
    attention = [product for product in products if forecasts[product["id"]].status != "Healthy"]
    attention.sort(key=lambda product: (
        STATUS_ORDER[forecasts[product["id"]].status], product["stock"], product["name"].casefold(),
    ))
    focus = max(products, key=lambda product: forecasts[product["id"]].units_sold, default=None)
    balances = analysis.daily_balances(db, focus, g.today, 30) if focus else []
    return render_template(
        "dashboard.html", products=products, forecasts=forecasts, attention=attention,
        stock=sum(product["stock"] for product in products),
        reorder_count=sum(forecast.reorder_eligible for forecast in forecasts.values()),
        low_count=sum(forecast.status == "Low Stock" for forecast in forecasts.values()),
        out_count=sum(forecast.status == "Out of Stock" for forecast in forecasts.values()),
        focus=focus, chart=chart_data(balances), sales=inventory.sales_history(db, limit=5),
    )


@main.get("/products")
def products():
    search = request.args.get("q", "").strip()[:100]
    status = request.args.get("status", "")
    db = get_db()
    items = inventory.product_list(db, search)
    forecasts = analysis.forecasts(db, items, g.today)
    if status in STATUS_ORDER:
        items = [product for product in items if forecasts[product["id"]].status == status]
    return render_template("products.html", products=items, forecasts=forecasts, search=search, status=status)


@main.route("/products/new", methods=["GET", "POST"])
@main.route("/products/<int:product_id>/edit", methods=["GET", "POST"])
def product_form(product_id=None):
    product = product_or_404(product_id) if product_id is not None else None
    error = None
    if request.method == "POST":
        fields = request.form
        name, price, lead_days = (fields.get(field, "") for field in ("name", "price", "lead_days"))
        try:
            db = get_db()
            with write_transaction(db):
                if product is None:
                    product_id = inventory.add_product(db, name, fields.get("sku", ""), price,
                                                       fields.get("stock", ""), lead_days, g.today)
                else:
                    inventory.edit_product(db, product_id, name, price, lead_days)
        except inventory.InventoryError as exc:
            error = str(exc)
        else:
            flash("Product added." if product is None else "Product details updated.", "success")
            return redirect(url_for("main.product_detail", product_id=product_id), code=303)
    else:
        fields = {"name": product["name"], "sku": product["sku"],
                  "price": money_filter(product["price_cents"]).replace(",", ""),
                  "lead_days": product["lead_days"]} if product else {}
    return render_template("product_form.html", product=product, fields=fields, error=error), 400 if error else 200


def render_product(product_id, error=None, action=None):
    db = get_db()
    product = product_or_404(product_id)
    forecast = analysis.forecasts(db, [product], g.today)[product_id]
    return render_template("product_detail.html", product=product, forecast=forecast,
                           error=error, action=action), 400 if error else 200


@main.get("/products/<int:product_id>")
def product_detail(product_id):
    return render_product(product_id)


@main.post("/products/<int:product_id>/stock")
def adjust_stock(product_id):
    product_or_404(product_id)
    action = request.form.get("action")
    try:
        db = get_db()
        with write_transaction(db):
            stock = inventory.adjust_stock(db, product_id, action, request.form.get("quantity", ""), g.today)
    except inventory.InventoryError as exc:
        return render_product(product_id, str(exc), action)
    flash(f"Stock {'replenished' if action == 'replenish' else 'corrected'}. {stock:,} units on hand.", "success")
    return redirect(url_for("main.product_detail", product_id=product_id), code=303)


@main.route("/sales", methods=["GET", "POST"])
def sales():
    db = get_db()
    page = max(1, min(request.args.get("page", 1, type=int), 10_000_000))
    error = None
    selected = request.values.get("product_id", "", type=int)
    if request.method == "POST":
        try:
            selected = inventory.whole_number(request.form.get("product_id", ""), "Product selection")
            with write_transaction(db):
                quantity = inventory.record_sale(db, selected, request.form.get("quantity", ""), g.today)
        except inventory.InventoryError as exc:
            error = str(exc)
        else:
            flash(f"Sale recorded. {quantity:,} {'unit' if quantity == 1 else 'units'} deducted from stock.", "success")
            return redirect(url_for("main.sales"), code=303)
    records = inventory.sales_history(db, limit=SALES_PER_PAGE + 1, offset=(page - 1) * SALES_PER_PAGE)
    return render_template(
        "sales.html", products=inventory.product_list(db), selected=selected, sales=records[:SALES_PER_PAGE],
        page=page, more=len(records) > SALES_PER_PAGE, error=error,
    ), 400 if error else 200


@main.route("/sales/import", methods=["GET", "POST"])
def import_history():
    error = None
    if request.method == "POST":
        upload = request.files.get("csv_file")
        try:
            if not upload or not upload.filename:
                raise inventory.InventoryError("Choose a CSV file to upload.")
            content = upload.read()
            db = get_db()
            with write_transaction(db):
                count = inventory.import_sales(db, content, g.today)
        except inventory.InventoryError as exc:
            error = str(exc)
        else:
            flash(f"Imported {count:,} historical {'sale' if count == 1 else 'sales'}. Current stock was preserved.", "success")
            return redirect(url_for("main.sales"), code=303)
    return render_template("import.html", error=error), 400 if error else 200


@main.get("/sales/example.csv")
def download_example():
    if not g.is_demo:
        abort(404)
    product = get_db().execute("SELECT tracking_start FROM tracked_product WHERE sku = ?", (EXAMPLE_SKU,)).fetchone()
    if product is None:
        abort(404)
    return Response(
        example_csv(date.fromisoformat(product["tracking_start"])),
        mimetype="text/csv",
        headers={"Content-Disposition": 'attachment; filename="demo-historical-sales.csv"'},
    )


@main.get("/analysis")
def inventory_analysis():
    db = get_db()
    products = inventory.product_list(db)
    forecasts = analysis.forecasts(db, products, g.today)
    product_id = request.args.get("product_id", type=int)
    days = request.args.get("days", 30, type=int)
    if days not in analysis.HISTORY_RANGES:
        days = 30
    selected = (product_or_404(product_id) if product_id is not None else
                max(products, key=lambda item: forecasts[item["id"]].units_sold, default=None))
    forecast = forecasts[selected["id"]] if selected else None
    balances = analysis.daily_balances(db, selected, g.today, days) if selected else []
    movements = analysis.recent_movements(db, selected["id"], balances[0][0], g.today) if balances else []
    return render_template(
        "analysis.html", products=products, selected=selected, forecast=forecast, balances=balances,
        chart=chart_data(balances, forecast.reorder_point if forecast else None),
        movements=movements, days=days, ranges=analysis.HISTORY_RANGES,
    )


@main.get("/restocking")
def restocking():
    db = get_db()
    products = inventory.product_list(db)
    forecasts = analysis.forecasts(db, products, g.today)
    products.sort(key=lambda item: (
        not forecasts[item["id"]].reorder_eligible, STATUS_ORDER[forecasts[item["id"]].status],
        item["stock"], item["name"].casefold(),
    ))
    return render_template("restocking.html", products=products, forecasts=forecasts,
                           reorder_count=sum(forecast.reorder_eligible for forecast in forecasts.values()))
