"""Product, stock, sales and CSV rules. Writes run inside a caller's transaction."""

import csv
import io
import re
from datetime import date


MAX_VALUE = 2_147_483_647
CSV_COLUMNS = ("sale_reference", "sku", "sale_date", "quantity")


class InventoryError(ValueError):
    """A validation error suitable for display to the user."""


def required_text(value, label, limit):
    value = value.strip()
    if not value or len(value) > limit or not value.isprintable():
        raise InventoryError(f"{label} must contain 1 to {limit} printable characters.")
    return value


def whole_number(value, label, minimum=1):
    value = str(value).strip()
    if re.fullmatch(r"[0-9]{1,10}", value):
        number = int(value)
        if minimum <= number <= MAX_VALUE:
            return number
    raise InventoryError(f"{label} must be a whole number from {minimum:,} to {MAX_VALUE:,}.")


def price_in_cents(value):
    value = value.strip()
    if re.fullmatch(r"(?:[0-9]{1,8}(?:\.[0-9]{1,2})?|\.[0-9]{1,2})", value):
        dollars, _, cents = value.partition(".")
        total = int(dollars or "0") * 100 + int(cents.ljust(2, "0"))
        if 0 < total <= MAX_VALUE:
            return total
    raise InventoryError("Selling price must be between 0.01 and 21,474,836.47 with up to two decimal places.")


def get_product(db, product_id):
    return db.execute("SELECT * FROM tracked_product WHERE id = ?", (product_id,)).fetchone()


def product_list(db, search=""):
    return db.execute(
        """SELECT * FROM tracked_product
           WHERE instr(lower(name), lower(?)) > 0 OR instr(lower(sku), lower(?)) > 0
           ORDER BY name COLLATE NOCASE, id""",
        (search, search),
    ).fetchall()


def add_movement(db, product_id, when, change, kind, sale_id=None):
    db.execute(
        """INSERT INTO stock_movement (product_id, moved_on, quantity_change, kind, sale_id)
           VALUES (?, ?, ?, ?, ?)""",
        (product_id, when.isoformat(), change, kind, sale_id),
    )


def add_product(db, name, sku, price, stock, lead_days, today):
    name = required_text(name, "Product name", 100)
    sku = required_text(sku.strip().upper(), "SKU", 40)
    price_cents = price_in_cents(price)
    stock = whole_number(stock, "Opening stock", 0)
    lead_days = whole_number(lead_days, "Supplier lead time")
    if db.execute("SELECT 1 FROM product WHERE sku = ?", (sku,)).fetchone():
        raise InventoryError("That SKU already belongs to a product.")
    product_id = db.execute(
        "INSERT INTO product (name, sku, price_cents, stock, lead_days) VALUES (?, ?, ?, ?, ?)",
        (name, sku, price_cents, stock, lead_days),
    ).lastrowid
    add_movement(db, product_id, today, stock, "INITIAL_STOCK")
    return product_id


def edit_product(db, product_id, name, price, lead_days):
    name = required_text(name, "Product name", 100)
    price_cents = price_in_cents(price)
    lead_days = whole_number(lead_days, "Supplier lead time")
    db.execute(
        "UPDATE product SET name = ?, price_cents = ?, lead_days = ? WHERE id = ?",
        (name, price_cents, lead_days, product_id),
    )


def adjust_stock(db, product_id, action, value, today):
    product = get_product(db, product_id)
    if product is None:
        raise InventoryError("Select an existing product.")
    current = product["stock"]
    if action == "replenish":
        stock = current + whole_number(value, "Quantity received")
        if stock > MAX_VALUE:
            raise InventoryError(f"Stock cannot exceed {MAX_VALUE:,} units.")
        kind = "REPLENISHMENT"
    elif action == "correct":
        stock = whole_number(value, "Counted quantity", 0)
        if stock == current:
            raise InventoryError("The counted quantity already matches the current stock.")
        kind = "CORRECTION"
    else:
        raise InventoryError("Select a valid inventory action.")
    db.execute("UPDATE product SET stock = ? WHERE id = ?", (stock, product_id))
    add_movement(db, product_id, today, stock - current, kind)
    return stock


def record_sale(db, product_id, value, today):
    quantity = whole_number(value, "Sale quantity")
    product = get_product(db, product_id)
    if product is None:
        raise InventoryError("Select an existing product.")
    if quantity > product["stock"]:
        raise InventoryError(f"Only {product['stock']:,} units of {product['name']} are available.")
    sale_id = db.execute(
        "INSERT INTO sale (product_id, sold_on, quantity) VALUES (?, ?, ?)",
        (product_id, today.isoformat(), quantity),
    ).lastrowid
    db.execute("UPDATE product SET stock = stock - ? WHERE id = ?", (quantity, product_id))
    add_movement(db, product_id, today, -quantity, "SALE", sale_id)
    return quantity


def sales_history(db, *, limit, offset=0):
    return db.execute(
        """SELECT sale.*, product.name, product.sku FROM sale JOIN product ON product.id = sale.product_id
           ORDER BY sold_on DESC, sale.id DESC LIMIT ? OFFSET ?""",
        (limit, offset),
    ).fetchall()


def parse_date(value):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise InventoryError("Sale date must use YYYY-MM-DD.")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise InventoryError("Sale date is not a valid calendar date.") from exc


def import_sales(db, content, today):
    try:
        reader = csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
    except UnicodeDecodeError as exc:
        raise InventoryError("Save the CSV as UTF-8 and upload it again.") from exc

    products = {product["sku"]: product for product in product_list(db)}
    references = {row[0] for row in db.execute("SELECT sale_reference FROM sale WHERE sale_reference IS NOT NULL")}
    records = []
    try:
        headers = [column.strip() for column in next(reader, [])]
        if len(headers) != len(CSV_COLUMNS) or set(headers) != set(CSV_COLUMNS):
            raise InventoryError("The CSV must contain exactly these columns: " + ", ".join(CSV_COLUMNS) + ".")
        for row in reader:
            try:
                if len(row) != len(headers):
                    raise InventoryError("Expected four values.")
                fields = dict(zip(headers, row))
                reference = required_text(fields["sale_reference"], "Sale reference", 100)
                if reference in references:
                    raise InventoryError(f"Duplicate sale reference: {reference}.")
                sku = required_text(fields["sku"].strip().upper(), "SKU", 40)
                if sku not in products:
                    raise InventoryError(f"SKU {sku} does not match an existing product.")
                product = products[sku]
                sold_on = parse_date(fields["sale_date"].strip())
                if sold_on > today:
                    raise InventoryError("Sale date cannot be in the future.")
                if sold_on.isoformat() >= product["tracking_start"]:
                    raise InventoryError(f"Sale date for {sku} must be before {product['tracking_start']}.")
                quantity = whole_number(fields["quantity"], "Sale quantity")
            except InventoryError as exc:
                raise InventoryError(f"Line {reader.line_num}: {exc}") from exc
            references.add(reference)
            records.append((product["id"], sold_on.isoformat(), quantity, reference))
    except csv.Error as exc:
        raise InventoryError(f"Line {reader.line_num}: malformed CSV ({exc}).") from exc
    if not records:
        raise InventoryError("The CSV contains no sale records.")
    db.executemany("INSERT INTO sale (product_id, sold_on, quantity, sale_reference) VALUES (?, ?, ?, ?)", records)
    return len(records)
