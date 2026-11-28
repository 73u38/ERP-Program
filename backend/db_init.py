"""Database initialisation: schema, chart of accounts, default settings, roles, users and base master data."""
import os
import sqlite3

from core import BACKUP_DIR, BASE_DIR, DB_PATH, DEFAULT_ROLES, hash_password

# code, name, type, is_header, system_key
COA = [
    ("1-0000", "ASSETS", "ASSET", 1, None),
    ("1-1100", "Petty Cash", "ASSET", 0, None),
    ("1-1110", "Main Cash", "ASSET", 0, None),
    ("1-1210", "Bank — Harbor Bank Current Account", "ASSET", 0, None),
    ("1-1300", "Accounts Receivable", "ASSET", 0, "AR"),
    ("1-1400", "Inventory", "ASSET", 0, "INVENTORY"),
    ("1-1500", "VAT In", "ASSET", 0, "VAT_IN"),
    ("1-1550", "Supplier Returns Receivable", "ASSET", 0, "SUPP_RETURN"),
    ("1-1600", "Prepaid Expenses", "ASSET", 0, None),
    ("1-2000", "FIXED ASSETS", "ASSET", 1, None),
    ("1-2100", "Equipment & Vehicles", "ASSET", 0, None),
    ("1-2900", "Accumulated Depreciation", "ASSET", 0, None),
    ("2-0000", "LIABILITIES", "LIABILITY", 1, None),
    ("2-1100", "Accounts Payable", "LIABILITY", 0, "AP"),
    ("2-1200", "VAT Out", "LIABILITY", 0, "VAT_OUT"),
    ("2-1300", "Accrued Expenses", "LIABILITY", 0, None),
    ("2-1500", "Customer Deposits", "LIABILITY", 0, "CUST_DEPOSIT"),
    ("3-0000", "EQUITY", "EQUITY", 1, None),
    ("3-1000", "Opening Balance Equity", "EQUITY", 0, "OPENING_EQUITY"),
    ("3-2000", "Retained Earnings", "EQUITY", 0, "RETAINED"),
    ("3-3000", "Owner Drawings", "EQUITY", 0, "DRAWINGS"),
    ("4-0000", "REVENUE", "REVENUE", 1, None),
    ("4-1000", "Sales", "REVENUE", 0, "SALES"),
    ("4-2000", "Sales Discounts", "REVENUE", 0, "SALES_DISC"),
    ("4-3000", "Sales Returns", "REVENUE", 0, "SALES_RETURN"),
    ("5-0000", "COST OF GOODS SOLD", "COGS", 1, None),
    ("5-1000", "Cost of Goods Sold", "COGS", 0, "COGS"),
    ("5-2000", "Stock Adjustments", "COGS", 0, "STOCK_ADJ"),
    ("6-0000", "OPERATING EXPENSES", "EXPENSE", 1, None),
    ("6-1000", "Salaries & Wages", "EXPENSE", 0, "SALARY_EXP"),
    ("6-1100", "Rent", "EXPENSE", 0, None),
    ("6-1200", "Electricity & Water", "EXPENSE", 0, None),
    ("6-1300", "Delivery & Transport", "EXPENSE", 0, None),
    ("6-1400", "Telephone & Internet", "EXPENSE", 0, None),
    ("6-1500", "Office Supplies", "EXPENSE", 0, None),
    ("6-1900", "Other Operating Expenses", "EXPENSE", 0, None),
    ("7-1000", "Other Income", "OTHER_INCOME", 0, None),
    ("8-1000", "Bank Charges", "OTHER_EXPENSE", 0, None),
]

# key, default value, description (shown on the Settings page)
SETTINGS = [
    ("company_name", "Sunrise Footwear Trading Co.", "Company name (printed on invoices)"),
    ("company_address", "18 Harbor Avenue, Makassar", "Company address"),
    ("company_phone", "+62 411 000 000", "Company phone"),
    ("currency", "IDR", "Currency code shown in the UI"),
    ("sales_no_format", "SI/{SALES}/{YYMM}/{NO}", "Sales invoice number format: {SALES} salesman code, {YYYY} {YY} {MM} {YYMM}, {NO}"),
    ("sales_no_digits", "4", "Digits of the running number"),
    ("vat_pct", "0", "Default VAT % on new sales invoices"),
    ("allow_negative_stock", "0", "1 = allow selling more than the stock on hand"),
    ("sales_qty_multiple", "1", "1 = warn when pairs per product are not a multiple of 6 / 5"),
    ("sales_price_warn", "1", "1 = warn when selling below cost or below the minimum price"),
    ("pos_cash_book_id", "", "Cash book that receives CASH sales from the POS"),
    ("cash_disc_otp", "1", "1 = cash discounts need a supervisor OTP"),
    ("purchase_vat_to_cost", "1", "1 = supplier VAT is added to inventory cost (company not VAT-registered)"),
    ("session_hours", "12", "Login session length in hours"),
    ("sku_default_prefix", "ITM", "SKU prefix when the category has no code"),
    ("barcode_prefix", "200", "EAN-13 prefix for in-store barcodes (200-299)"),
    ("markup_pct", "40", "Default markup % for the selling price of new products"),
    ("call_daily_per_sales", "10", "Daily call tasks per salesman"),
    ("call_dormant_days", "60", "A customer is 'dormant' after this many days without an order"),
    ("call_cooldown_days", "7", "Do not call the same customer again within this many days"),
]
SETTING_DESC = {k: d for k, _, d in SETTINGS}

CATEGORIES = [("Fashion Shoes", "FS"), ("School Shoes", "SC"), ("Sports Shoes", "SP"), ("Sandals", "SD"),
              ("Slippers", "SL")]


def init_db(demo=False, path=None):
    path = path or DB_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    os.makedirs(BACKUP_DIR, exist_ok=True)
    fresh = not os.path.exists(path)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA journal_mode=WAL")
        with open(os.path.join(BASE_DIR, "schema.sql"), encoding="utf-8") as f:
            con.executescript(f.read())
        seed_base(con)
        con.commit()
    finally:
        con.close()
    if demo and fresh:
        import demo_data
        demo_data.load(path)
    return fresh


def seed_base(con):
    for code, name, typ, hdr, key in COA:
        con.execute("INSERT OR IGNORE INTO accounts(code,name,type,is_header,system_key) VALUES(?,?,?,?,?)",
                    (code, name, typ, hdr, key))
    for k, v, _ in SETTINGS:
        con.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
    for code, name, perms in DEFAULT_ROLES:
        con.execute("INSERT OR IGNORE INTO roles(code,name,perms,is_system) VALUES(?,?,?,?)",
                    (code, name, perms, 1 if code == "admin" else 0))
    for name, code in CATEGORIES:
        con.execute("INSERT OR IGNORE INTO categories(name,code) VALUES(?,?)", (name, code))
    books = [("CASH", "Main Cash", "CASH", "1-1110", None), ("PETTY", "Petty Cash", "CASH", "1-1100", None),
             ("BANK1", "Harbor Bank Current Account", "BANK", "1-1210", "Harbor Bank")]
    for code, name, typ, acode, bank in books:
        aid = con.execute("SELECT id FROM accounts WHERE code=?", (acode,)).fetchone()[0]
        con.execute("INSERT OR IGNORE INTO cash_books(code,name,type,bank_name,account_id) VALUES(?,?,?,?,?)",
                    (code, name, typ, bank, aid))
    cash_id = con.execute("SELECT id FROM cash_books WHERE code='CASH'").fetchone()[0]
    con.execute("UPDATE settings SET value=? WHERE key='pos_cash_book_id' AND (value IS NULL OR value='')", (str(cash_id),))
    con.execute("INSERT OR IGNORE INTO salesmen(code,name,area) VALUES('00','Office / Walk-in','Head office')")
    con.execute("INSERT OR IGNORE INTO customers(code,name,city,term_days) VALUES('GENERAL','Walk-in Customer','-',0)")
    if not con.execute("SELECT 1 FROM users").fetchone():
        # Demo logins (documented in README). Change them in System > Users after the first login.
        for u, full, pw, role, can_auth in (("admin", "Administrator", "admin123", "admin", 1),
                                            ("supervisor", "Store Supervisor", "super123", "supervisor", 1),
                                            ("cashier", "Front Cashier", "cashier123", "cashier", 0)):
            con.execute("INSERT INTO users(username,fullname,password_hash,role,can_authorize) VALUES(?,?,?,?,?)",
                        (u, full, hash_password(pw), role, can_auth))
