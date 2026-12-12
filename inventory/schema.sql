CREATE TABLE product (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 100),
    sku TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK (length(trim(sku)) BETWEEN 1 AND 40),
    price_cents INTEGER NOT NULL CHECK (price_cents > 0),
    stock INTEGER NOT NULL CHECK (stock >= 0),
    lead_days INTEGER NOT NULL CHECK (lead_days > 0)
) STRICT;

CREATE TABLE sale (
    id INTEGER PRIMARY KEY,
    product_id INTEGER NOT NULL REFERENCES product(id),
    sold_on TEXT NOT NULL CHECK (length(sold_on) = 10),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    sale_reference TEXT UNIQUE CHECK (length(trim(sale_reference)) BETWEEN 1 AND 100)
) STRICT;

CREATE TABLE stock_movement (
    id INTEGER PRIMARY KEY,
    product_id INTEGER NOT NULL REFERENCES product(id),
    moved_on TEXT NOT NULL CHECK (length(moved_on) = 10),
    quantity_change INTEGER NOT NULL,
    kind TEXT NOT NULL,
    sale_id INTEGER UNIQUE REFERENCES sale(id),
    CHECK (
        (kind = 'INITIAL_STOCK' AND quantity_change >= 0 AND sale_id IS NULL) OR
        (kind = 'SALE' AND quantity_change < 0 AND sale_id IS NOT NULL) OR
        (kind = 'REPLENISHMENT' AND quantity_change > 0 AND sale_id IS NULL) OR
        (kind = 'CORRECTION' AND quantity_change != 0 AND sale_id IS NULL)
    )
) STRICT;

CREATE UNIQUE INDEX one_initial_stock ON stock_movement(product_id)
WHERE kind = 'INITIAL_STOCK';
CREATE INDEX movements_by_product_and_date ON stock_movement(product_id, moved_on);
CREATE INDEX sales_by_product_and_date ON sale(product_id, sold_on);
CREATE INDEX sales_by_date ON sale(sold_on DESC, id DESC);

CREATE VIEW tracked_product AS
SELECT product.*, stock_movement.moved_on AS tracking_start
FROM product JOIN stock_movement ON stock_movement.product_id = product.id
WHERE stock_movement.kind = 'INITIAL_STOCK';
