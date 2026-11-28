"""Core helpers: DB connection, auth & permissions, TOTP, document numbering, journals, discounts, stock."""
import base64
import datetime as dt
import functools
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import struct
import time

from flask import g, has_request_context, request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.abspath(os.environ.get("ERP_DATA_DIR", os.path.join(BASE_DIR, "..", "data")))
DB_PATH = os.path.join(DATA_DIR, "erp.db")
BACKUP_DIR = os.path.join(DATA_DIR, "backups")


class ApiError(Exception):
    def __init__(self, msg, status=400):
        super().__init__(msg)
        self.msg = msg
        self.status = status


# ------------------------------------------------------------------ DB
def connect(path=None):
    con = sqlite3.connect(path or DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=30000")
    return con


def db():
    if "db" not in g:
        g.db = connect()
        if has_request_context() and request.method not in ("GET", "HEAD", "OPTIONS"):
            # Take the write lock BEFORE reading anything (stock, invoice numbers, limits) so that invoices saved at
            # the same moment by several cashiers are processed one after another.
            g.db.execute("BEGIN IMMEDIATE")
    return g.db


def close_db(_exc=None):
    con = g.pop("db", None)
    if con is not None:
        con.close()


def rows(sql, params=()):
    return [dict(r) for r in db().execute(sql, params).fetchall()]


def row(sql, params=()):
    r = db().execute(sql, params).fetchone()
    return dict(r) if r else None


def scalar(sql, params=()):
    r = db().execute(sql, params).fetchone()
    return r[0] if r else None


def execute(sql, params=()):
    return db().execute(sql, params)


def commit():
    db().commit()


def body():
    return request.get_json(silent=True) or {}


def num(v, default=0.0):
    try:
        if v in (None, ""):
            return default
        return float(v)
    except (TypeError, ValueError):
        raise ApiError(f"Invalid number: {v}")


def r2(v):
    return round(float(v or 0) + 0.0, 2)


def today():
    return dt.date.today().isoformat()


def now_str():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def check_date(d):
    try:
        dt.date.fromisoformat(d)
    except Exception:
        raise ApiError(f"Invalid date: {d} (use YYYY-MM-DD)")
    return d


def get_setting(key, default=None):
    v = scalar("SELECT value FROM settings WHERE key=?", (key,))
    return default if v is None else v


def set_setting(key, value):
    execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)))


def client_ip():
    if not has_request_context():
        return None
    return request.headers.get("X-Forwarded-For", "").split(",")[0].strip() or request.remote_addr


def audit(action, ref="", detail=None):
    """Activity log entry. Write requests without a specific audit entry are logged automatically by app.log_writes."""
    uid = g.user["id"] if getattr(g, "user", None) else None
    if has_request_context():
        g._audited = True
    execute("INSERT INTO audit_log(user_id,action,ref,detail,ip) VALUES(?,?,?,?,?)",
            (uid, action, ref, json.dumps(detail, default=str, ensure_ascii=False) if detail is not None else None,
             client_ip()))


# ------------------------------------------------------------------ AUTH
def hash_password(pw, salt=None, iterations=150_000):
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), iterations).hex()
    return f"pbkdf2${iterations}${salt}${h}"


def verify_password(pw, stored):
    try:
        _, it, salt, h = stored.split("$")
        return hmac.compare_digest(hash_password(pw, salt, int(it)).split("$")[3], h)
    except Exception:
        return False


# Permission catalogue: key, label, group. Used by @auth and by the Roles & Permissions page.
PERMISSIONS = [
    ("dashboard", "Dashboard (sales, cash and receivables summary)", "General"),
    ("cost_view", "See cost of goods / purchase prices / margins", "General"),
    ("pos", "POS — create sales invoices", "Sales"),
    ("sales", "Sales invoice list & reprint, sales returns", "Sales"),
    ("sales_void", "Void sales invoices", "Sales"),
    ("sales_edit", "Edit sales invoices", "Sales"),
    ("calls", "Daily call tasks for salesmen", "Sales"),
    ("purchase", "Purchases & purchase returns", "Purchasing"),
    ("master", "Master data: products, categories, customers, suppliers, salesmen", "Inventory"),
    ("inventory", "Stock & stock opname", "Inventory"),
    ("finance", "Finance: settlements, cash/bank, journals, chart of accounts, periods", "Finance"),
    ("period_open", "Re-open a closed period", "Finance"),
    ("rpt_sales", "Sales report (incl. salesman commission)", "Reports"),
    ("rpt_purchases", "Purchase report", "Reports"),
    ("rpt_stock", "Stock & valuation report, stock card", "Reports"),
    ("rpt_cash", "Cash & bank summary and cash book", "Reports"),
    ("rpt_receivables", "Receivables aging & due report", "Reports"),
    ("rpt_payables", "Payables aging & due report", "Reports"),
    ("rpt_ledger", "General ledger & trial balance", "Reports"),
    ("rpt_pl", "Profit & loss", "Reports"),
    ("rpt_bs", "Balance sheet", "Reports"),
    ("analysis", "Analysis: best sellers, monthly trend, reorder, slow movers", "Reports"),
    ("audit_view", "Activity log", "System"),
    ("system", "System: users, roles, settings, backup", "System"),
]
PERM_KEYS = {p[0] for p in PERMISSIONS}
REPORT_PERMS = [p[0] for p in PERMISSIONS if p[0].startswith("rpt_")]

DEFAULT_ROLES = [
    ("admin", "Administrator", "*"),
    ("supervisor", "Supervisor", "dashboard,cost_view,pos,sales,sales_void,sales_edit,calls,purchase,master,inventory,"
                                 "finance,period_open,audit_view," + ",".join(REPORT_PERMS) + ",analysis"),
    ("cashier", "Cashier / POS", "pos"),
    ("salesman", "Salesman", "pos,calls"),
    ("purchasing", "Purchasing", "dashboard,cost_view,purchase,master,inventory,rpt_purchases,rpt_stock,rpt_payables"),
    ("warehouse", "Warehouse", "inventory,master,rpt_stock"),
    ("accounting", "Accounting / Finance", "dashboard,cost_view,finance,sales,purchase," + ",".join(REPORT_PERMS)),
]

# JSON keys holding cost / margin figures: removed from responses for users without "cost_view".
COST_KEYS = {"cogs", "margin", "margin_pct", "cost", "cost_total", "avg_cost", "value", "est_cost", "total_cost",
             "last_buy", "price_buy", "stock_value", "unit_cost", "gross_profit"}


def strip_cost_response(resp):
    """after_request hook: users WITHOUT the cost_view permission never receive cost / margin figures."""
    u = getattr(g, "user", None)
    if not u or resp.status_code != 200 or not resp.is_json or has_perm(u["role"], "cost_view"):
        return resp

    def clean(o):
        if isinstance(o, dict):
            return {k: clean(v) for k, v in o.items() if k not in COST_KEYS}
        if isinstance(o, list):
            return [clean(x) for x in o]
        return o
    resp.set_data(json.dumps(clean(resp.get_json()), ensure_ascii=False, default=str))
    return resp


def role_perms(role):
    cache = g.setdefault("_role_perms", {})
    if role not in cache:
        r = scalar("SELECT perms FROM roles WHERE code=?", (role,))
        cache[role] = {x.strip() for x in (r or "").split(",") if x.strip()}
    return cache[role]


def has_perm(role, *modules):
    perms = role_perms(role)
    if "*" in perms or not modules:
        return True
    if "reports" in modules:   # "reports" = any report permission
        modules = tuple(m for m in modules if m != "reports") + tuple(REPORT_PERMS)
    return any(m in perms for m in modules)


def current_user_from_token(tok):
    if not tok:
        return None
    return row("""SELECT u.id,u.username,u.fullname,u.role,u.can_authorize,u.salesman_id,u.daily_sales_limit,
                         (u.otp_secret IS NOT NULL) AS otp_enabled
                  FROM sessions s JOIN users u ON u.id=s.user_id
                  WHERE s.token=? AND s.expires_at>? AND u.active=1""", (tok, now_str()))


def auth(*modules):
    """Decorator: login required; when modules are given the role needs at least one of them."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*a, **kw):
            tok = request.headers.get("Authorization", "").replace("Bearer ", "").strip() or request.args.get("token", "")
            user = current_user_from_token(tok)
            if not user:
                raise ApiError("Session expired, please log in again", 401)
            g.user = user
            if modules and not has_perm(user["role"], *modules):
                raise ApiError("Access denied for your role", 403)
            g.token = tok
            return fn(*a, **kw)
        return wrapper
    return deco


# ------------------------------------------------------------------ OTP (TOTP, RFC 6238)
def new_otp_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def totp_at(secret, counter, digits=6):
    s = secret.upper()
    key = base64.b32decode(s + "=" * ((8 - len(s) % 8) % 8))
    h = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    code = (struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code).zfill(digits)


def verify_totp(secret, code, last_counter=0, window=1):
    """Return the matching counter (for replay protection) or None."""
    code = (code or "").strip().replace(" ", "")
    if not secret or len(code) != 6 or not code.isdigit():
        return None
    now_c = int(time.time() // 30)
    for c in range(now_c - window, now_c + window + 1):
        if c > (last_counter or 0) and hmac.compare_digest(totp_at(secret, c), code):
            return c
    return None


def otp_uri(username, secret):
    from urllib.parse import quote
    issuer = (get_setting("company_name", "ERP-Program") or "ERP").replace(":", "")
    return (f"otpauth://totp/{quote(issuer)}:{quote(username)}?secret={secret}"
            f"&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period=30")


def consume_authorization(token, purpose, pct, amount, ref_no):
    """Validate a single-use OTP authorization token for a cash discount."""
    if not token:
        raise ApiError("A cash discount must be authorized with a supervisor OTP")
    a = row("SELECT * FROM otp_authorizations WHERE token=? AND purpose=?", (token, purpose))
    if not a:
        raise ApiError("Invalid authorization token")
    if a["used_at"]:
        raise ApiError("Authorization token already used")
    if a["expires_at"] < now_str():
        raise ApiError("Authorization token expired, request a new OTP")
    if a["requested_by"] != g.user["id"]:
        raise ApiError("Authorization token belongs to another user")
    ok_amount = amount <= (a["max_amount"] or 0) + 0.01
    ok_pct = pct > 0 and pct <= (a["max_pct"] or 0) + 1e-9
    if not (ok_amount or ok_pct):
        raise ApiError("Cash discount exceeds the authorized value")
    execute("UPDATE otp_authorizations SET used_at=?, used_ref=? WHERE id=?", (now_str(), ref_no, a["id"]))
    return a["approver_id"]


# ------------------------------------------------------------------ PERIODS & NUMBERING
def ensure_open_period(date):
    check_date(date)
    y, m = int(date[:4]), int(date[5:7])
    p = row("SELECT * FROM periods WHERE year=? AND month=?", (y, m))
    if not p:
        execute("INSERT INTO periods(year,month,status) VALUES(?,?, 'OPEN')", (y, m))
    elif p["status"] == "CLOSED":
        raise ApiError(f"Period {m:02d}/{y} is CLOSED. Re-open the period first.")


def next_no(prefix, date):
    """Monthly document number, e.g. PI/2611/0001 (resets every month)."""
    period = date[:7]
    cur = scalar("SELECT last_no FROM doc_sequences WHERE prefix=? AND period=?", (prefix, period))
    n = 1 if cur is None else cur + 1
    if cur is None:
        execute("INSERT INTO doc_sequences(prefix,period,last_no) VALUES(?,?,?)", (prefix, period, n))
    else:
        execute("UPDATE doc_sequences SET last_no=? WHERE prefix=? AND period=?", (n, prefix, period))
    return f"{prefix}/{date[2:4]}{date[5:7]}/{n:04d}"


def _sales_no_setup(date, salesman_code):
    fmt = get_setting("sales_no_format", "SI/{SALES}/{YYMM}/{NO}") or "SI/{SALES}/{YYMM}/{NO}"
    digits = int(get_setting("sales_no_digits", "4") or 4)
    code = (salesman_code or "00").strip()
    key = "SI:" + code if "{SALES}" in fmt else "SI"
    period = date[:7] if ("{MM}" in fmt or "{YYMM}" in fmt) else "ALL-SI"
    make = lambda n: (fmt.replace("{SALES}", code).replace("{YYMM}", date[2:4] + date[5:7])  # noqa: E731
                      .replace("{YYYY}", date[:4]).replace("{YY}", date[2:4]).replace("{MM}", date[5:7])
                      .replace("{NO}", str(n).zfill(digits)))
    return key, period, make


def sales_no(date, salesman_code):
    """Sales invoice number containing the salesman code (format in Settings), numbered per salesman."""
    key, period, make = _sales_no_setup(date, salesman_code)
    while True:
        cur = scalar("SELECT last_no FROM doc_sequences WHERE prefix=? AND period=?", (key, period))
        n = 1 if cur is None else cur + 1
        if cur is None:
            execute("INSERT INTO doc_sequences(prefix,period,last_no) VALUES(?,?,?)", (key, period, n))
        else:
            execute("UPDATE doc_sequences SET last_no=? WHERE prefix=? AND period=?", (n, key, period))
        no = make(n)
        if not scalar("SELECT 1 FROM sales WHERE no=?", (no,)):
            return no


def sales_no_preview(date, salesman_code):
    """The number the next invoice WILL get (nothing is reserved). Shown in the POS."""
    key, period, make = _sales_no_setup(date, salesman_code)
    n = (scalar("SELECT last_no FROM doc_sequences WHERE prefix=? AND period=?", (key, period)) or 0) + 1
    while scalar("SELECT 1 FROM sales WHERE no=?", (make(n),)):
        n += 1
    return make(n)


def next_seq(key):
    """Permanent counter (never resets)."""
    cur = scalar("SELECT last_no FROM doc_sequences WHERE prefix=? AND period='ALL'", (key,))
    n = 1 if cur is None else cur + 1
    if cur is None:
        execute("INSERT INTO doc_sequences(prefix,period,last_no) VALUES(?, 'ALL', ?)", (key, n))
    else:
        execute("UPDATE doc_sequences SET last_no=? WHERE prefix=? AND period='ALL'", (n, key))
    return n


# ------------------------------------------------------------------ ACCOUNTING
def acc(key):
    i = scalar("SELECT id FROM accounts WHERE system_key=?", (key,))
    if not i:
        raise ApiError(f"System account {key} is not configured")
    return i


def book_account(cash_book_id):
    b = row("SELECT * FROM cash_books WHERE id=? AND active=1", (cash_book_id,))
    if not b:
        raise ApiError("Cash/bank book not found or inactive")
    return b["account_id"]


def post_journal(date, source, ref_id, ref_no, description, lines, no=None):
    """lines: list of (account_id, debit, credit[, memo]). Validates balance & open period. Returns the journal id."""
    ensure_open_period(date)
    merged = []
    for a_id, d, c, *memo in lines:
        d, c = r2(d), r2(c)
        if abs(d) < 0.005 and abs(c) < 0.005:
            continue
        if d < 0:
            d, c = 0, c - d
        if c < 0:
            c, d = 0, d - c
        merged.append((a_id, d, c, memo[0] if memo else None))
    if not merged:
        raise ApiError("Empty journal")
    td = r2(sum(m[1] for m in merged))
    tc = r2(sum(m[2] for m in merged))
    if abs(td - tc) > 0.01:
        raise ApiError(f"Journal is not balanced (Dr {td:,.2f} / Cr {tc:,.2f})")
    for m in merged:
        a = row("SELECT is_header FROM accounts WHERE id=?", (m[0],))
        if not a:
            raise ApiError("Account not found")
        if a["is_header"]:
            raise ApiError("Cannot post to a header account")
    uid = g.user["id"] if getattr(g, "user", None) else None
    cur = execute("""INSERT INTO journals(no,date,period,source,ref_id,ref_no,description,user_id)
                     VALUES(?,?,?,?,?,?,?,?)""",
                  (no or ref_no or next_no("JV", date), date, date[:7], source, ref_id, ref_no, description, uid))
    jid = cur.lastrowid
    for a_id, d, c, memo in merged:
        execute("INSERT INTO journal_lines(journal_id,account_id,debit,credit,memo) VALUES(?,?,?,?,?)",
                (jid, a_id, d, c, memo))
    return jid


def void_journal(jid):
    if jid:
        j = row("SELECT date FROM journals WHERE id=?", (jid,))
        if j:
            ensure_open_period(j["date"])
        execute("UPDATE journals SET status='VOID' WHERE id=?", (jid,))


# ------------------------------------------------------------------ UNITS, DISCOUNTS, WARNINGS
UOM_ALIAS = {"PR": "PR", "PAIR": "PR", "PAIRS": "PR", "": "PR", "BOX": "BOX", "CTN": "BOX", "CARTON": "BOX",
             "DZ": "DZ", "DOZEN": "DZ", "SCORE": "SCORE"}
UOM_FIXED = {"PR": 1, "DZ": 12, "SCORE": 20}


def uom_factor(product_id, uom):
    """Pairs per invoice unit. BOX = pairs per box from the product master."""
    u = UOM_ALIAS.get(str(uom or "").strip().upper())
    if u is None:
        raise ApiError(f"Unknown unit '{uom}' (use PR or BOX)")
    if u in UOM_FIXED:
        return u, UOM_FIXED[u]
    p = row("SELECT name, pack_qty FROM products WHERE id=?", (product_id,))
    if not p:
        raise ApiError("Product not found")
    if not p["pack_qty"] or p["pack_qty"] <= 0:
        raise ApiError(f"Pairs per box for '{p['name']}' is not set in the product master — set it, or sell per pair")
    return u, float(p["pack_qty"])


def sale_step(p):
    """Selling multiple in pairs: 6 (half dozen) or 5 (quarter score); 1 = free. Only used for WARNINGS."""
    st = int(p.get("sale_step") or 0)
    if st > 0:
        return st
    pack = float(p.get("pack_qty") or 0)
    return 5 if pack > 0 and pack % 5 == 0 and pack % 6 != 0 else 6


def check_sale_multiples(items):
    """Products whose total pairs on the invoice are not a multiple of their selling step (warning, not an error)."""
    if get_setting("sales_qty_multiple", "1") != "1":
        return []
    tot = {}
    for it in items:
        tot[int(it["product_id"])] = tot.get(int(it["product_id"]), 0) + float(it["qty"])
    bad = []
    for pid, q in tot.items():
        p = row("SELECT id, name, pack_qty, sale_step FROM products WHERE id=?", (pid,))
        step = sale_step(p) if p else 1
        if step > 1 and (q <= 0 or abs(q / step - round(q / step)) > 1e-9):
            bad.append({"product_id": pid, "name": p["name"], "qty": q, "step": step})
    return bad


def multiples_message(bad):
    parts = []
    for b in bad:
        lo = b["step"] * int(b["qty"] // b["step"])
        sug = f"{lo} or {lo + b['step']}" if lo > 0 else f"{b['step']}"
        parts.append(f"{b['name']} {b['qty']:g} pairs (should be a multiple of {b['step']}, e.g. {sug})")
    return "Quantity warning: " + "; ".join(parts) + "."


def check_sale_prices(items, subtotal=0, cash_disc=0):
    """Selling below cost (average cost) or below the minimum price = WARNING only."""
    if get_setting("sales_price_warn", "1") != "1":
        return []
    f = (subtotal - cash_disc) / subtotal if subtotal and subtotal > 0 and cash_disc else 1
    ids = list({int(i["product_id"]) for i in items})
    if not ids:
        return []
    prods = {p["id"]: p for p in rows(f"SELECT id, sku, name, avg_cost, min_price FROM products "
                                      f"WHERE id IN ({','.join('?' * len(ids))})", ids)}
    bad, seen = [], set()
    for it in items:
        p = prods.get(int(it["product_id"]))
        if not p:
            continue
        net = r2(float(it.get("net_price") or 0) * f)
        reasons = []
        if (p["avg_cost"] or 0) > 0 and net < r2(p["avg_cost"]) - 0.005:
            reasons.append("below cost")
        if (p["min_price"] or 0) > 0 and net < p["min_price"] - 0.005:
            reasons.append("below minimum price")
        if reasons and (p["id"], net) not in seen:
            seen.add((p["id"], net))
            bad.append(dict(product_id=p["id"], sku=p["sku"], name=p["name"], net=net, avg_cost=r2(p["avg_cost"] or 0),
                            min_price=r2(p["min_price"] or 0), reasons=reasons))
    return bad


def prices_message(bad, show_cost=True):
    parts = []
    for b in bad:
        x = f"{b['name']} net {b['net']:,.0f}/pair " + " & ".join(b["reasons"])
        if show_cost:
            x += f" (cost {b['avg_cost']:,.0f}" + (f", minimum {b['min_price']:,.0f}" if b["min_price"] else "") + ")"
        parts.append(x)
    return "Price warning: " + "; ".join(parts) + "."


def calc_document(items, cash_disc_pct=0, cash_disc_amount=0, vat_pct=0):
    """3-tier line discount + document cash discount + VAT.
    net = price x (1-d1) x (1-d2) x (1-d3). A line may be typed per BOX (qty & price per box): money is computed from
    the box figures (no rounding drift), then qty is converted to PAIRS and price to per-pair for stock/costing."""
    out, gross, sub = [], 0.0, 0.0
    for it in items:
        qty = num(it.get("qty"))
        price = num(it.get("price"))
        if qty <= 0:
            raise ApiError("Quantity must be greater than 0")
        if price < 0:
            raise ApiError("Price cannot be negative")
        ds = []
        for k in ("disc1", "disc2", "disc3"):
            d = num(it.get(k))
            if d < 0 or d > 100:
                raise ApiError("Discount must be between 0 and 100%")
            ds.append(d)
        uom, factor = uom_factor(int(it["product_id"]), it.get("uom")) if it.get("uom") else ("PR", 1.0)
        net_uom = price * (1 - ds[0] / 100) * (1 - ds[1] / 100) * (1 - ds[2] / 100)
        amount = r2(net_uom * qty)
        gross += qty * price
        sub += amount
        out.append(dict(product_id=int(it["product_id"]), qty=qty * factor, price=price / factor,
                        disc1=ds[0], disc2=ds[1], disc3=ds[2], net_price=round(net_uom / factor, 4), amount=amount,
                        uom=uom, uom_qty=qty, uom_price=price, uom_factor=factor))
    if not out:
        raise ApiError("No items yet")
    gross, sub = r2(gross), r2(sub)
    cash_disc_pct = num(cash_disc_pct)
    if cash_disc_pct < 0 or cash_disc_pct > 100:
        raise ApiError("Cash discount must be between 0 and 100%")
    cash_disc = r2(sub * cash_disc_pct / 100) if cash_disc_pct > 0 else r2(num(cash_disc_amount))
    if cash_disc < 0 or cash_disc > sub:
        raise ApiError("Invalid cash discount")
    dpp = r2(sub - cash_disc)
    vat_pct = num(vat_pct)
    vat = r2(dpp * vat_pct / 100)
    return dict(items=out, gross=gross, line_disc=r2(gross - sub), subtotal=sub, cash_disc_pct=cash_disc_pct,
                cash_disc=cash_disc, dpp=dpp, vat_pct=vat_pct, vat=vat, total=r2(dpp + vat))


# ------------------------------------------------------------------ STOCK (moving average cost)
def stock_in(product_id, qty, unit_cost, date, ref_type, ref_id, ref_no, note=None):
    p = row("SELECT stock_qty, avg_cost FROM products WHERE id=?", (product_id,))
    if not p:
        raise ApiError("Product not found")
    oq, oa = p["stock_qty"], p["avg_cost"]
    nq = oq + qty
    if oq <= 0:
        na = unit_cost
    elif nq > 0:
        na = (oq * oa + qty * unit_cost) / nq
    else:
        na = oa
    execute("UPDATE products SET stock_qty=?, avg_cost=? WHERE id=?", (nq, round(na, 4), product_id))
    execute("""INSERT INTO stock_moves(date,product_id,qty_in,qty_out,unit_cost,ref_type,ref_id,ref_no,note)
               VALUES(?,?,?,?,?,?,?,?,?)""", (date, product_id, qty, 0, unit_cost, ref_type, ref_id, ref_no, note))


def stock_out(product_id, qty, date, ref_type, ref_id, ref_no, note=None, force=False, unit_cost=None):
    p = row("SELECT name, stock_qty, avg_cost FROM products WHERE id=?", (product_id,))
    if not p:
        raise ApiError("Product not found")
    allow_neg = get_setting("allow_negative_stock", "0") == "1"
    if not force and not allow_neg and p["stock_qty"] + 1e-9 < qty:
        raise ApiError(f"Not enough stock for '{p['name']}' (available {p['stock_qty']:g})")
    cost = p["avg_cost"] if unit_cost is None else unit_cost
    nq = p["stock_qty"] - qty
    na = p["avg_cost"]
    if unit_cost is not None and nq > 0:   # e.g. voiding a purchase: take out its original value
        na = max(0.0, (p["stock_qty"] * p["avg_cost"] - qty * unit_cost) / nq)
    execute("UPDATE products SET stock_qty=?, avg_cost=? WHERE id=?", (nq, round(na, 4), product_id))
    execute("""INSERT INTO stock_moves(date,product_id,qty_in,qty_out,unit_cost,ref_type,ref_id,ref_no,note)
               VALUES(?,?,?,?,?,?,?,?,?)""", (date, product_id, 0, qty, cost, ref_type, ref_id, ref_no, note))
    return cost


# ------------------------------------------------------------------ AUTO SKU & EAN-13 BARCODE
def ean13_check(d12):
    s = sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(d12))
    return str((10 - s % 10) % 10)


def gen_sku(category_id=None):
    prefix = scalar("SELECT code FROM categories WHERE id=?", (category_id,)) if category_id else None
    prefix = (prefix or get_setting("sku_default_prefix", "ITM") or "ITM").strip().upper()
    while True:
        sku = f"{prefix}-{next_seq('SKU:' + prefix):05d}"
        if not scalar("SELECT 1 FROM products WHERE sku=?", (sku,)):
            return sku


def gen_barcode():
    """Internal EAN-13: prefix 200 (200-299 is reserved for in-store use) + sequence + check digit."""
    pfx = "".join(ch for ch in (get_setting("barcode_prefix", "200") or "200") if ch.isdigit())[:7] or "200"
    width = 12 - len(pfx)
    while True:
        d12 = pfx + str(next_seq("BARCODE")).zfill(width)
        if len(d12) > 12:
            raise ApiError("Barcode numbers exhausted, change the barcode prefix in Settings")
        code = d12 + ean13_check(d12)
        if not scalar("SELECT 1 FROM products WHERE barcode=?", (code,)):
            return code
