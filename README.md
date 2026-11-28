# ERP-Program

A compact ERP for a **wholesale footwear distributor** (fashion shoes, school shoes, sports shoes,
sandals, slippers). Flask + raw SQL on the backend, React (Vite, plain JavaScript) on the frontend, SQLite as the
database — and a deterministic generator that fills it with **fictional** demo data so you can click around right away.

> Everything in the demo is invented: *Sunrise Footwear Trading Co.*, its salesmen, customers, suppliers, brands and
> figures. Any resemblance to real businesses is coincidental.

![Dashboard](docs/screenshots/dashboard.jpg)

| Point of Sale | Analysis |
| --- | --- |
| ![POS](docs/screenshots/pos.jpg) | ![Analysis](docs/screenshots/analysis.jpg) |

| Daily call tasks |
| --- |
| ![Call tasks](docs/screenshots/calls.jpg) |

## Features

**Sales**
- Keyboard-first **POS**: barcode / SKU scan, product search (F2), customer search with exact-code match (F3),
  payment (F4), tendered & change (F8), save (F9).
- **3-tier line discounts** (`net = price × (1−d1) × (1−d2) × (1−d3)`), default discounts per customer, plus a
  document-level **cash discount** that must be approved by a supervisor's **TOTP one-time password**
  (Google / Microsoft Authenticator). The approval is a single-use token bound to the approved value — replays are rejected.
- Stock is kept in **pairs**; every line can be typed **per pair or per box** (pairs per box is set per product and
  frozen on the invoice).
- **Warnings, not errors**: quantity not a multiple of 6 (half dozen) / 5 (quarter score), selling below cost or
  below a minimum price. The invoice is still saved; the warning is logged.
- Invoice numbers contain the **salesman code** (`SI/01/2611/0007`, format configurable) and the POS previews the next one.
- Users can be **locked to a salesman** and given a **daily sales limit**; customers have **credit limits**.
- Invoice **edit** (keeps the number, re-books stock and journal) and **void** with reason.
- **Returns** (sales & purchase): from an invoice (cannot return more than was sold) or free; the value becomes a
  deposit that is settled by offsetting a credit invoice and/or a cash refund — in as many steps as needed.
- **Daily call tasks** for salesmen: follow-ups, new prospects, customers who are due to reorder (based on their
  median order interval) and dormant customers, ranked by revenue; results feed tomorrow's list, and a new invoice
  closes the task automatically.

**Purchasing & inventory**
- Purchase invoices with the same discount engine; landed cost (incl. supplier VAT when not VAT-registered) goes into
  **moving-average cost**.
- Auto **SKU** per category prefix and in-store **EAN-13 barcodes** (printable label).
- Stock report with valuation, **stock card** per product, **stock opname** (physical count → adjustment journal).

**Finance**
- Double-entry bookkeeping: every document posts a **balanced journal** (validated), voids reverse it — nothing is deleted.
- Customer receipts / supplier payments against open invoices, cash & bank books (add/close; GL account created
  automatically), transfers, general journals, chart of accounts, **monthly periods** (a closed month rejects changes).

**Reports & analysis**
- Sales (per invoice / day / customer / salesman with commission / product), purchases, stock & valuation, cash
  summary, cash book, receivables & payables **aging**, **due report** grouped per partner, general ledger,
  trial balance, **profit & loss**, **balance sheet**. CSV export everywhere.
- **Analysis**: best sellers vs the previous period, monthly trend vs last year, **reorder suggestions** per supplier
  (sales velocity × lead time, rounded to whole boxes), **slow & dead stock** judged only while the product was in stock.

**System**
- Users, **roles with editable permissions** (checked server-side on every request), per-report permissions.
- Cost prices are a permission of their own (`cost_view`): without it the server strips cost/margin fields from every
  JSON response, and the UI hides the columns.
- **Activity log**: every write request is recorded — including rejected ones — with secrets masked.
- Daily automatic SQLite backup (kept 14 days) + manual backup & download.
- Concurrency-safe writes: each write request takes the SQLite write lock before reading stock / numbers / limits.

## Tech stack

| Layer | |
| --- | --- |
| Backend | Python 3.10+, Flask 3, raw SQL (no ORM), `waitress` (optional) |
| Database | SQLite (WAL) — schema in [`backend/schema.sql`](backend/schema.sql) |
| Frontend | React 18, React Router 6 (hash routing), Vite 5, plain JavaScript & CSS — no UI library, charts and EAN-13 barcodes are hand-written SVG |
| Tests | Plain Python scripts using Flask's test client |

```
backend/
  app.py           Flask app, error handling, activity log, daily backup, serves frontend/dist
  core.py          DB helpers, auth & permissions, TOTP, numbering, journals, discount maths, stock (avg cost)
  db_init.py       chart of accounts, settings, roles, demo users
  demo_data.py     fictional demo data generator (deterministic)
  api_system.py    login, users, roles, settings, OTP, periods, activity log, backups
  api_master.py    categories, products, salesmen, customers, suppliers, accounts, cash books
  api_trans.py     sales & purchase invoices, settlements, cash/bank, journals, stock opname
  api_returns.py   sales & purchase returns
  api_reports.py   dashboard & reports
  api_analysis.py  best sellers, monthly trend, reorder, slow movers
  api_calls.py     daily call tasks & prospects
frontend/src/
  App.jsx          auth context, role-based menu, routes
  pages/           Dashboard, TradeForm (POS & purchase), Invoices, Returns, Master, Inventory, Finance,
                   Reports, Analysis, Calls, System
  components/      table, modal, combobox, forms, charts, barcode
tests/             test_flow, test_returns, test_roles, test_demo
```

## Getting started

Requirements: Python 3.10+ and Node.js 18+.

```bash
# 1. backend (http://127.0.0.1:5000)
python -m venv venv
venv/Scripts/activate            # Windows  (macOS/Linux: source venv/bin/activate)
pip install -r requirements.txt
cd backend
python app.py --demo             # first run creates data/erp.db with ~13 months of fictional data

# 2. frontend dev server (http://localhost:5173, proxies /api to :5000)
cd frontend
npm install
npm run dev
```

Production-style: `cd frontend && npm run build`, then `python backend/app.py` serves the built app on port 5000.
Environment variables: `PORT`, `ERP_HOST` (default `127.0.0.1`), `ERP_DATA_DIR` (default `./data`).
To start over, stop the server and delete the `data/` folder; `python app.py` without `--demo` creates an empty company.

### Demo logins

| User | Password | Role |
| --- | --- | --- |
| `admin` | `admin123` | Administrator — everything |
| `supervisor` | `super123` | Supervisor — approves cash discounts with OTP |
| `cashier` | `cashier123` | Cashier — POS only, no cost prices |
| `sales01` | `sales123` | Salesman 01 — POS + own call tasks, locked salesman, daily limit |

To try the **OTP-approved cash discount**, add the supervisor's demo secret `JBSWY3DPEHPK3PXP` to an authenticator
app (time-based, 6 digits), enter a cash discount in the POS and approve it as `supervisor`. These are demo
credentials only — change every password (System → Users) before using the program for anything real.

## Tests

```bash
python tests/test_flow.py      # purchase → POS (discounts, boxes, warnings, OTP) → payments → opname → books balance → edit/void → periods
python tests/test_returns.py   # returns: from invoice / free, offset + refund in steps, void order
python tests/test_roles.py     # roles, cost hiding, locked salesman, daily limit, credit limit
python tests/test_demo.py      # demo data: ledger = sub-ledgers, every report & analysis endpoint, call tasks
cd frontend && npm run build   # frontend build
```

Each test runs against its own temporary database.

## Accounting notes

- Sale: Dr Cash/AR, Dr Sales Discounts / Cr Sales (gross), Cr VAT Out; Dr COGS / Cr Inventory at average cost.
- Purchase: Dr Inventory (net of discounts, incl. supplier VAT by default) / Cr Cash/AP.
- Sales return: Dr Sales Returns / Cr Customer Deposits, Dr Inventory / Cr COGS; settling it offsets AR or pays cash.
- The balance sheet adds current-year earnings and prior-year retained earnings computed from the ledger;
  `test_demo.py` checks that inventory in the ledger equals stock × cost and AR equals the aging report.

## License

[MIT](LICENSE)
