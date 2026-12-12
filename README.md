# Inventory Management and Tracking

This project was developed for COSC3506 Software Engineering at Algoma University. It is an inventory management system designed for small businesses.

The application allows users to manage products, record sales, track stock over time and estimate when products need to be restocked. It was built using Python, Flask and SQLite.

## Quick Start on Windows

1. Install **Python 3.12** if you need Python. Select **Add Python to PATH** if the installer offers it. The launcher reuses a compatible project `.venv` and can use other compatible Python installations. [Download Python for Windows](https://www.python.org/downloads/windows/)
2. On the GitHub repository page, choose **Code → Download ZIP**. Extract the entire archive to a writable folder and open the extracted project folder.
3. Double-click **Start.bat** and choose an option. First launch sets up the virtual environment, dependencies and database. Installing dependencies may require internet access.

   1. Launch Demonstration
   2. Launch Normal Inventory
   3. Reset Demonstration Data
   4. Exit

The browser opens at [http://127.0.0.1:5000](http://127.0.0.1:5000/). Keep the launcher open while using the app and press **Ctrl+C** to stop it. If Windows asks whether to terminate the batch job, press **Y**.

To reset the demo, stop the server, open **Start.bat**, choose **3**, and confirm with **Y** and **Enter**. This replaces only the demo records. Choose **1** to launch the refreshed demo.

### Python and SQLite compatibility

- **Recommended version** is Python 3.12.
- **Minimum versions** are Python 3.10 and SQLite 3.37.0 as loaded by Python's built-in `sqlite3` module. The schema uses `STRICT` tables. A separate SQLite command-line installation is unnecessary. [SQLite STRICT tables](https://www.sqlite.org/stricttables.html)
- **Verified on Windows** with Python 3.12.10 and SQLite 3.49.1, and with Python 3.13.11 and SQLite 3.50.4.
- **Other versions** of Python 3.10 or newer are expected to work if they meet the SQLite minimum and can install the pinned dependencies.

## Manual Windows PowerShell setup

Open PowerShell in the project folder. The commands below use the Windows `py` launcher to select Python 3.12. Substitute the version flag for your installed compatible version.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The virtual environment can be used directly, so PowerShell activation and execution-policy changes are unnecessary. Package installation may require internet access. Bootstrap, Bootstrap Icons, Chart.js, and the Inter font are bundled with their licenses in [inventory/static/vendor](inventory/static/vendor) for offline use after setup.

### Start with an empty database

```powershell
Remove-Item Env:INVENTORY_DB -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe -m flask --app inventory init-db
.\.venv\Scripts\python.exe -m flask --app inventory run --host 127.0.0.1
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000). The default database is `instance/inventory.sqlite`. Running `init-db` again preserves its records. Stop the server with **Ctrl+C**.

### Run the demonstration

```powershell
.\.venv\Scripts\python.exe -m flask --app inventory seed-demo
$env:INVENTORY_DB = Join-Path $PWD.Path 'instance\demo.sqlite'
.\.venv\Scripts\python.exe -m flask --app inventory run --host 127.0.0.1
```

`seed-demo` creates ten grocery products with up to 60 days of sample activity. The app labels this database **Demo data**. To reopen it, run only the last two commands.

To replace the demo records with fresh sample data, stop the server and run the following command. Reset checks the demo marker and only targets `instance/demo.sqlite`.

```powershell
.\.venv\Scripts\python.exe -m flask --app inventory seed-demo --reset
```

### Manual setup on macOS or Linux

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
unset INVENTORY_DB
.venv/bin/python -m flask --app inventory init-db
.venv/bin/python -m flask --app inventory run --host 127.0.0.1
```

For the demo, run `.venv/bin/python -m flask --app inventory seed-demo` once, then run `export INVENTORY_DB="$PWD/instance/demo.sqlite"` before starting the server. Press **Ctrl+C** to stop. To reset the demo, run `.venv/bin/python -m flask --app inventory seed-demo --reset` while the server is stopped. Use the interpreter command for your installed compatible Python version.

## Using the application

1. **Products** — Add products with an opening count and search by name or SKU. Edit product details or use **Add stock** for deliveries and **Correct stock count** for a count adjustment. The SKU cannot be changed.
2. **Sales** — Select an in-stock product and record a quantity sold. Review the sales history or use **Import historical CSV**.
3. **Dashboard** — Review product and stock totals, reorder eligibility, stock alerts, and recent sales.
4. **Inventory Analysis** — Choose a product and a 7-, 30-, or 60-day range. Select **Coffee** in the demo to see sales, replenishments and a correction. Expand the daily balance table to see exact counts.
5. **Restocking** — See how much to order and when. **Milk** needs restocking, **Olive Oil** is out of stock with demand, **Sugar** is out of stock without recent demand, and **Pasta** has low stock without recent demand.

### Historical CSV

Use UTF-8 with this header and a unique reference for each sale. The example date below is illustrative. Use dates strictly earlier than the tracking start listed for each product.

```csv
sale_reference,sku,sale_date,quantity
prior-001,TEA-009,2026-12-01,3
```

- An import requires at least one row. Dates use `YYYY-MM-DD`, quantities are positive whole units, and each SKU must exist. A duplicate reference or invalid row rejects the entire file.
- The upload request, including the CSV and form data, is limited to 2 MiB.
- Imported sales contribute to sales history and forecasting. Opening stock already reflects them, so imports preserve the current balance and create no movements.
- In the demo, **Tea** has limited sales history. Open **Sales → Import historical CSV → Download demo CSV** for five earlier sales with valid dates. Upload the file to extend Tea's sales history. A repeat upload is rejected as a duplicate.
- Imported sales are assumed complete from the earliest imported sale through the start of inventory tracking. Days within the known observation period without sales records count as zero. Missing sales reduce forecast accuracy.

### Forecast and reorder rules

| Measure | Calculation |
| --- | --- |
| Observation window | From the later of the known history start and today minus 29 days, through today inclusive. Known history starts at the earlier of opening stock and the earliest imported sale. |
| Average sales per day | Manual and imported units sold in the window divided by all observed calendar days. |
| Estimated days left | Current stock divided by average daily sales. Zero stock displays zero days. |
| Reorder point | Round up average daily sales × supplier lead time. Stock at or below the result is eligible to reorder. |
| Target stock | Round up average daily sales × (supplier lead time + 14 days). |
| Suggested order | At least one unit, or target stock minus current stock if larger, for an eligible product. Other products with recorded demand have a suggested order of zero. |
| Estimated time to reorder | The greater of zero and (stock minus reorder point) ÷ average daily sales. |

Demand-based estimates require recent recorded sales. Positive demand with fewer than seven observed days carries a limited-history warning. Status precedence is **Out of Stock**, **Reorder Needed**, **Low Stock** (1–5 units when demand is unavailable), then **Healthy**. An out-of-stock product can still be reorder-eligible. Healthy with no recent demand means stock exceeds the fixed fallback threshold.

Historical points are daily closing balances beginning at tracking start, with the latest point showing current stock for today. The dashed line in Inventory Analysis shows the **current calculated reorder point** when demand is available. Estimates depend on recorded sales and the current supplier lead time. Stock shortages and incomplete sales records can understate demand.

## Run the tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

The suite creates isolated databases and checks product and stock rules, concurrency and rollback, CSV validation, forecast calculations, daily balances, persistence, main routes, and demo reset safeguards.

## Technical reference

### Architecture and modules

Flask handles requests and renders Jinja templates. SQLite stores inventory data. Bootstrap and local CSS style the pages, and Chart.js draws the stock chart. POST forms use a session token and redirect after successful submissions.

| Module | Responsibility |
| --- | --- |
| `inventory/__init__.py` | `create_app` sets local defaults and registers routes and CLI commands. |
| `inventory/db.py`, `schema.sql` | Defines the tables, opens databases and manages transactions. Setup commits the schema and marker together. Writes use `BEGIN IMMEDIATE`. Opening a missing database through the app gives a setup message. |
| `inventory/operations.py` | Validates products, updates stock, records sales and imports CSV files. |
| `inventory/analysis.py` | Rebuilds daily stock balances and calculates demand, forecasts and reorder recommendations. |
| `inventory/routes.py` | Flask endpoints, form handling, chart payloads, template formatting, and user feedback. |
| `inventory/demo.py` | Dedicated demo setup and reset, repeatable sales and movement simulation, and generation of the matching CSV download. |
| `inventory/templates/`, `inventory/static/`, `tests/` | Jinja pages and shared components, frontend assets, and automated tests. |

`product`, `sale`, and `stock_movement` records are SQLite rows. There are no ORM model classes.

### SQLite tables

| Table | Columns and constraints |
| --- | --- |
| `product` | `id` integer primary key, `name`, `sku` (unique), `price_cents` (positive integer), `stock` (non-negative integer), `lead_days` (positive integer). A product has many sales and movements. |
| `sale` | `id` integer primary key, `product_id` foreign key to `product.id`, `sold_on` local ISO date, `quantity` (positive integer), `sale_reference` (unique when present and NULL for a manual sale). |
| `stock_movement` | `id` integer primary key, `product_id` foreign key to `product.id`, `moved_on` local ISO date, signed `quantity_change`, `kind`, `sale_id` nullable unique foreign key to `sale.id`. Only manual sale movements have a sale ID. Movement type determines the permitted sign, and an index permits at most one initial movement per product. |

Each stock change and its matching movement commit together. Manual sales also save the sale in that transaction. The `tracked_product` view gets the tracking start date from the initial movement, including when opening stock is zero.

Application validation bounds prices, quantities, lead times, and the resulting stock after replenishment. Existing databases remain compatible with the current application.

### Flask routes

| Path | Methods | Purpose |
| --- | --- | --- |
| `/` | GET | Dashboard and recent sales. |
| `/products` | GET | Search products and filter by stock status. |
| `/products/new` | GET, POST | Open the form or add a product and its opening stock. |
| `/products/<product_id>` | GET | View product details and stock controls. |
| `/products/<product_id>/edit` | GET, POST | View or update product details. |
| `/products/<product_id>/stock` | POST | Replenish or correct stock. |
| `/sales` | GET, POST | Page through sales or record a manual sale. |
| `/sales/import` | GET, POST | Explain the import rules or validate and import a CSV. |
| `/sales/example.csv` | GET | Download the date-matched demo example from the demo workspace. |
| `/analysis` | GET | Show daily balances, ledger entries, and estimates for a product and period. |
| `/restocking` | GET | List demand-based recommendations and inventory status. |
| `/static/<filename>` | GET | Serve local frontend assets. |

### Operating assumptions

The app is for one user on localhost and has no accounts. Sales and stock movements use the computer's local date. Sales history shows current product names. Git ignores both database files.
