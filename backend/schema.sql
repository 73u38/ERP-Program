-- =====================================================================
--  ERP-Program — database schema (SQLite)
--  Wholesale footwear distributor: shoes, school shoes, sandals.
--  Stock is always kept in PAIRS; invoices may be typed per PAIR or per BOX.
-- =====================================================================
PRAGMA foreign_keys = ON;

-- ---------- SYSTEM ----------
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS roles (
    code      TEXT PRIMARY KEY,
    name      TEXT NOT NULL,
    perms     TEXT NOT NULL DEFAULT '',      -- comma separated permission keys, '*' = everything
    is_system INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS users (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    username          TEXT NOT NULL UNIQUE,
    fullname          TEXT,
    password_hash     TEXT NOT NULL,
    role              TEXT NOT NULL,
    can_authorize     INTEGER NOT NULL DEFAULT 0,  -- may approve cash discounts with an OTP
    otp_secret        TEXT,                        -- base32 TOTP secret (Google / Microsoft Authenticator)
    otp_last_counter  INTEGER DEFAULT 0,           -- replay protection
    active            INTEGER NOT NULL DEFAULT 1,
    salesman_id       INTEGER,                     -- invoices of this user are locked to this salesman
    daily_sales_limit REAL NOT NULL DEFAULT 0,     -- max invoice total per day (0 = unlimited)
    created_at        TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS sessions (
    token      TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS otp_authorizations (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    token        TEXT NOT NULL UNIQUE,
    purpose      TEXT NOT NULL,                  -- SALES_CASH_DISC / PURCHASE_CASH_DISC
    approver_id  INTEGER NOT NULL REFERENCES users(id),
    requested_by INTEGER NOT NULL REFERENCES users(id),
    max_pct      REAL DEFAULT 0,
    max_amount   REAL DEFAULT 0,
    created_at   TEXT NOT NULL,
    expires_at   TEXT NOT NULL,
    used_at      TEXT,
    used_ref     TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER,
    action     TEXT,
    ref        TEXT,
    detail     TEXT,
    ip         TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_audit_created ON audit_log(created_at);

-- ---------- ACCOUNTING ----------
CREATE TABLE IF NOT EXISTS accounts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    code       TEXT NOT NULL UNIQUE,
    name       TEXT NOT NULL,
    type       TEXT NOT NULL CHECK (type IN ('ASSET','LIABILITY','EQUITY','REVENUE','COGS','EXPENSE','OTHER_INCOME','OTHER_EXPENSE')),
    is_header  INTEGER NOT NULL DEFAULT 0,
    system_key TEXT UNIQUE,
    active     INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS periods (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    year      INTEGER NOT NULL,
    month     INTEGER NOT NULL,
    status    TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN','CLOSED')),
    closed_by INTEGER,
    closed_at TEXT,
    UNIQUE (year, month)
);

CREATE TABLE IF NOT EXISTS doc_sequences (
    prefix  TEXT NOT NULL,
    period  TEXT NOT NULL,              -- YYYY-MM, or ALL for permanent counters
    last_no INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (prefix, period)
);

CREATE TABLE IF NOT EXISTS journals (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    no          TEXT NOT NULL,
    date        TEXT NOT NULL,
    period      TEXT NOT NULL,
    source      TEXT NOT NULL,          -- SALES, PURCHASE, AR_PAY, AP_PAY, CASH, MANUAL, OPNAME, RETURN, OPENING
    ref_id      INTEGER,
    ref_no      TEXT,
    description TEXT,
    status      TEXT NOT NULL DEFAULT 'POSTED' CHECK (status IN ('POSTED','VOID')),
    user_id     INTEGER,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_journals_date ON journals(date);

CREATE TABLE IF NOT EXISTS journal_lines (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    journal_id INTEGER NOT NULL REFERENCES journals(id) ON DELETE CASCADE,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    debit      REAL NOT NULL DEFAULT 0,
    credit     REAL NOT NULL DEFAULT 0,
    memo       TEXT
);
CREATE INDEX IF NOT EXISTS ix_jl_account ON journal_lines(account_id);
CREATE INDEX IF NOT EXISTS ix_jl_journal ON journal_lines(journal_id);

CREATE TABLE IF NOT EXISTS cash_books (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    code           TEXT NOT NULL UNIQUE,
    name           TEXT NOT NULL,
    type           TEXT NOT NULL CHECK (type IN ('CASH','BANK')),
    bank_name      TEXT,
    account_no     TEXT,
    account_holder TEXT,
    account_id     INTEGER NOT NULL REFERENCES accounts(id),
    active         INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS cash_trans (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    no                 TEXT NOT NULL UNIQUE,
    date               TEXT NOT NULL,
    kind               TEXT NOT NULL CHECK (kind IN ('IN','OUT','TRANSFER')),
    cash_book_id       INTEGER NOT NULL REFERENCES cash_books(id),
    to_cash_book_id    INTEGER REFERENCES cash_books(id),
    counter_account_id INTEGER REFERENCES accounts(id),
    amount             REAL NOT NULL,
    description        TEXT,
    status             TEXT NOT NULL DEFAULT 'POSTED',
    journal_id         INTEGER,
    user_id            INTEGER,
    created_at         TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ---------- MASTER DATA ----------
CREATE TABLE IF NOT EXISTS categories (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    code TEXT                           -- prefix of auto SKU, e.g. FS / SC / SD
);

CREATE TABLE IF NOT EXISTS products (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    sku         TEXT NOT NULL UNIQUE,
    barcode     TEXT,
    name        TEXT NOT NULL,
    category_id INTEGER REFERENCES categories(id),
    brand       TEXT,
    color       TEXT,
    size        TEXT,
    unit        TEXT NOT NULL DEFAULT 'PR',   -- base unit is always PAIR
    pack_qty    REAL NOT NULL DEFAULT 0,      -- pairs per BOX (0 = sold per pair only)
    sale_step   INTEGER NOT NULL DEFAULT 0,   -- selling multiple in pairs: 0 = auto (6 or 5), 1 = free
    price_buy   REAL NOT NULL DEFAULT 0,
    price_sell  REAL NOT NULL DEFAULT 0,
    min_price   REAL NOT NULL DEFAULT 0,      -- minimum selling price per pair (warning only)
    avg_cost    REAL NOT NULL DEFAULT 0,
    stock_qty   REAL NOT NULL DEFAULT 0,
    min_stock   REAL NOT NULL DEFAULT 0,
    active      INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS ix_products_barcode ON products(barcode);

CREATE TABLE IF NOT EXISTS stock_moves (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    date       TEXT NOT NULL,
    product_id INTEGER NOT NULL REFERENCES products(id),
    qty_in     REAL NOT NULL DEFAULT 0,
    qty_out    REAL NOT NULL DEFAULT 0,
    unit_cost  REAL NOT NULL DEFAULT 0,
    ref_type   TEXT,
    ref_id     INTEGER,
    ref_no     TEXT,
    note       TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_sm_prod_date ON stock_moves(product_id, date);

CREATE TABLE IF NOT EXISTS salesmen (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    code       TEXT NOT NULL UNIQUE,        -- used in the invoice number, e.g. 01
    name       TEXT NOT NULL,
    phone      TEXT,
    area       TEXT,
    commission REAL NOT NULL DEFAULT 0,     -- % of net sales (report only)
    active     INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS customers (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    code         TEXT NOT NULL UNIQUE,
    name         TEXT NOT NULL,
    address      TEXT,
    city         TEXT,
    phone        TEXT,
    term_days    INTEGER NOT NULL DEFAULT 30,
    credit_limit REAL NOT NULL DEFAULT 0,
    disc1        REAL NOT NULL DEFAULT 0,
    disc2        REAL NOT NULL DEFAULT 0,
    disc3        REAL NOT NULL DEFAULT 0,
    salesman_id  INTEGER REFERENCES salesmen(id),
    tax_id       TEXT,
    active       INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS suppliers (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    code      TEXT NOT NULL UNIQUE,
    name      TEXT NOT NULL,
    address   TEXT,
    city      TEXT,
    phone     TEXT,
    term_days INTEGER NOT NULL DEFAULT 30,
    disc1     REAL NOT NULL DEFAULT 0,
    disc2     REAL NOT NULL DEFAULT 0,
    disc3     REAL NOT NULL DEFAULT 0,
    brand     TEXT,                         -- default brand of this supplier's products
    tax_id    TEXT,
    active    INTEGER NOT NULL DEFAULT 1
);

-- ---------- SALES ----------
CREATE TABLE IF NOT EXISTS sales (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    no                TEXT NOT NULL UNIQUE,
    date              TEXT NOT NULL,
    customer_id       INTEGER NOT NULL REFERENCES customers(id),
    salesman_id       INTEGER REFERENCES salesmen(id),
    payment_type      TEXT NOT NULL CHECK (payment_type IN ('CASH','CREDIT')),
    due_date          TEXT,
    cash_book_id      INTEGER REFERENCES cash_books(id),
    gross             REAL NOT NULL DEFAULT 0,
    line_disc         REAL NOT NULL DEFAULT 0,
    subtotal          REAL NOT NULL DEFAULT 0,
    cash_disc_pct     REAL NOT NULL DEFAULT 0,
    cash_disc         REAL NOT NULL DEFAULT 0,
    cash_disc_auth_by INTEGER REFERENCES users(id),
    dpp               REAL NOT NULL DEFAULT 0,      -- tax base
    vat_pct           REAL NOT NULL DEFAULT 0,
    vat               REAL NOT NULL DEFAULT 0,
    total             REAL NOT NULL DEFAULT 0,
    paid              REAL NOT NULL DEFAULT 0,
    tendered          REAL NOT NULL DEFAULT 0,
    status            TEXT NOT NULL DEFAULT 'POSTED' CHECK (status IN ('POSTED','VOID')),
    note              TEXT,
    journal_id        INTEGER,
    user_id           INTEGER,
    edited_by         INTEGER,
    edited_at         TEXT,
    edit_count        INTEGER NOT NULL DEFAULT 0,
    created_at        TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_sales_date ON sales(date);

CREATE TABLE IF NOT EXISTS sale_items (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id    INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
    product_id INTEGER NOT NULL REFERENCES products(id),
    qty        REAL NOT NULL,                -- always pairs
    price      REAL NOT NULL,                -- always per pair
    disc1      REAL NOT NULL DEFAULT 0,
    disc2      REAL NOT NULL DEFAULT 0,
    disc3      REAL NOT NULL DEFAULT 0,
    net_price  REAL NOT NULL DEFAULT 0,
    amount     REAL NOT NULL DEFAULT 0,
    cost       REAL NOT NULL DEFAULT 0,
    uom        TEXT,                         -- unit typed on the invoice: PR / BOX
    uom_qty    REAL,
    uom_price  REAL,
    uom_factor REAL NOT NULL DEFAULT 1       -- pairs per unit at the time of the transaction
);

-- ---------- PURCHASES ----------
CREATE TABLE IF NOT EXISTS purchases (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    no                TEXT NOT NULL UNIQUE,
    supplier_inv_no   TEXT,
    date              TEXT NOT NULL,
    supplier_id       INTEGER NOT NULL REFERENCES suppliers(id),
    payment_type      TEXT NOT NULL CHECK (payment_type IN ('CASH','CREDIT')),
    due_date          TEXT,
    cash_book_id      INTEGER REFERENCES cash_books(id),
    gross             REAL NOT NULL DEFAULT 0,
    line_disc         REAL NOT NULL DEFAULT 0,
    subtotal          REAL NOT NULL DEFAULT 0,
    cash_disc_pct     REAL NOT NULL DEFAULT 0,
    cash_disc         REAL NOT NULL DEFAULT 0,
    cash_disc_auth_by INTEGER REFERENCES users(id),
    dpp               REAL NOT NULL DEFAULT 0,
    vat_pct           REAL NOT NULL DEFAULT 0,
    vat               REAL NOT NULL DEFAULT 0,
    total             REAL NOT NULL DEFAULT 0,
    paid              REAL NOT NULL DEFAULT 0,
    status            TEXT NOT NULL DEFAULT 'POSTED' CHECK (status IN ('POSTED','VOID')),
    note              TEXT,
    journal_id        INTEGER,
    user_id           INTEGER,
    created_at        TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_purchases_date ON purchases(date);

CREATE TABLE IF NOT EXISTS purchase_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    purchase_id INTEGER NOT NULL REFERENCES purchases(id) ON DELETE CASCADE,
    product_id  INTEGER NOT NULL REFERENCES products(id),
    qty         REAL NOT NULL,
    price       REAL NOT NULL,
    disc1       REAL NOT NULL DEFAULT 0,
    disc2       REAL NOT NULL DEFAULT 0,
    disc3       REAL NOT NULL DEFAULT 0,
    net_price   REAL NOT NULL DEFAULT 0,
    amount      REAL NOT NULL DEFAULT 0,
    unit_cost   REAL NOT NULL DEFAULT 0,     -- landed cost per pair after every discount
    uom         TEXT,
    uom_qty     REAL,
    uom_price   REAL,
    uom_factor  REAL NOT NULL DEFAULT 1
);

-- ---------- SETTLEMENTS (customer receipts / supplier payments) ----------
CREATE TABLE IF NOT EXISTS settlements (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    no           TEXT NOT NULL UNIQUE,
    date         TEXT NOT NULL,
    kind         TEXT NOT NULL CHECK (kind IN ('AR','AP')),
    partner_id   INTEGER NOT NULL,
    cash_book_id INTEGER NOT NULL REFERENCES cash_books(id),
    total        REAL NOT NULL DEFAULT 0,
    reference    TEXT,
    note         TEXT,
    status       TEXT NOT NULL DEFAULT 'POSTED',
    journal_id   INTEGER,
    user_id      INTEGER,
    created_at   TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS settlement_lines (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    settlement_id INTEGER NOT NULL REFERENCES settlements(id) ON DELETE CASCADE,
    doc_id        INTEGER NOT NULL,
    doc_no        TEXT,
    amount        REAL NOT NULL
);

-- ---------- STOCK OPNAME (physical count) ----------
CREATE TABLE IF NOT EXISTS stock_opnames (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    no                 TEXT NOT NULL UNIQUE,
    date               TEXT NOT NULL,
    category_id        INTEGER,
    status             TEXT NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT','POSTED')),
    note               TEXT,
    journal_id         INTEGER,
    user_id            INTEGER,
    created_at         TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS stock_opname_lines (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    opname_id   INTEGER NOT NULL REFERENCES stock_opnames(id) ON DELETE CASCADE,
    product_id  INTEGER NOT NULL REFERENCES products(id),
    system_qty  REAL NOT NULL DEFAULT 0,
    counted_qty REAL,
    unit_cost   REAL NOT NULL DEFAULT 0,
    diff_qty    REAL NOT NULL DEFAULT 0,
    diff_value  REAL NOT NULL DEFAULT 0
);

-- ---------- RETURNS ----------
-- A return first becomes a DEPOSIT (customer deposit / supplier return receivable) and is then settled by
-- offsetting a credit invoice of the same partner (NOTE) and/or a cash refund (CASH), possibly in several steps.
CREATE TABLE IF NOT EXISTS returns (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    no         TEXT NOT NULL UNIQUE,
    kind       TEXT NOT NULL CHECK (kind IN ('SALES','PURCHASE')),
    date       TEXT NOT NULL,
    partner_id INTEGER NOT NULL,
    source_id  INTEGER,
    source_no  TEXT,
    total      REAL NOT NULL DEFAULT 0,
    cost_total REAL NOT NULL DEFAULT 0,
    allocated  REAL NOT NULL DEFAULT 0,
    status     TEXT NOT NULL DEFAULT 'POSTED' CHECK (status IN ('POSTED','VOID')),
    note       TEXT,
    journal_id INTEGER,
    user_id    INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS return_items (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    return_id      INTEGER NOT NULL REFERENCES returns(id) ON DELETE CASCADE,
    product_id     INTEGER NOT NULL REFERENCES products(id),
    qty            REAL NOT NULL,
    price          REAL NOT NULL,
    amount         REAL NOT NULL DEFAULT 0,
    cost           REAL NOT NULL DEFAULT 0,
    source_item_id INTEGER
);

CREATE TABLE IF NOT EXISTS return_allocs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    return_id    INTEGER NOT NULL REFERENCES returns(id),
    date         TEXT NOT NULL,
    kind         TEXT NOT NULL CHECK (kind IN ('NOTE','CASH')),
    doc_id       INTEGER,
    doc_no       TEXT,
    cash_book_id INTEGER REFERENCES cash_books(id),
    amount       REAL NOT NULL,
    status       TEXT NOT NULL DEFAULT 'POSTED' CHECK (status IN ('POSTED','VOID')),
    journal_id   INTEGER,
    user_id      INTEGER,
    created_at   TEXT DEFAULT CURRENT_TIMESTAMP
);

-- ---------- DAILY CALL TASKS FOR SALESMEN ----------
CREATE TABLE IF NOT EXISTS prospects (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    city        TEXT,
    phone       TEXT,
    address     TEXT,
    maps_url    TEXT,
    note        TEXT,
    status      TEXT NOT NULL DEFAULT 'NEW',   -- NEW | CONTACTED | REJECTED | CUSTOMER
    customer_id INTEGER,
    created_by  INTEGER,
    created_at  TEXT
);

CREATE TABLE IF NOT EXISTS call_tasks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    date        TEXT NOT NULL,
    salesman_id INTEGER NOT NULL,
    customer_id INTEGER,
    prospect_id INTEGER,
    kind        TEXT NOT NULL,                 -- FOLLOWUP | REORDER | DORMANT | PROSPECT
    reason      TEXT,
    score       REAL NOT NULL DEFAULT 0,
    status      TEXT NOT NULL DEFAULT 'OPEN',  -- OPEN | DONE
    result      TEXT,                          -- ORDER | PROMISED | CALL_AGAIN | NO_ANSWER | NOT_INTERESTED | WRONG_NUMBER | CLOSED
    note        TEXT,
    next_date   TEXT,
    followed    INTEGER NOT NULL DEFAULT 0,
    sale_id     INTEGER,
    done_at     TEXT,
    done_by     INTEGER,
    created_at  TEXT
);
CREATE INDEX IF NOT EXISTS ix_call_tasks_date ON call_tasks(date, salesman_id);
