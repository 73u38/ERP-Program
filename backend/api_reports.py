"""Dashboard and reports: sales, purchases, stock, cash, receivables/payables (aging & due), ledger, trial balance,
profit & loss, balance sheet."""
import datetime as dt

from flask import Blueprint, g, jsonify, request

from core import ApiError, auth, has_perm, r2, row, rows, scalar, today

bp = Blueprint("reports", __name__)

DEBIT_NORMAL = ("ASSET", "COGS", "EXPENSE", "OTHER_EXPENSE")


def _range():
    a = request.args
    t = dt.date.today()
    return a.get("from") or t.replace(day=1).isoformat(), a.get("to") or t.isoformat()


# ------------------------------------------------------------------ DASHBOARD
@bp.get("/api/dashboard")
@auth("dashboard")
def dashboard():
    t = today()
    m1 = t[:8] + "01"
    since = (dt.date.today() - dt.timedelta(days=29)).isoformat()
    sales_today = scalar("SELECT COALESCE(SUM(total),0) FROM sales WHERE date=? AND status='POSTED'", (t,))
    month = row("""SELECT COALESCE(SUM(s.total),0) AS total, COUNT(*) AS invoices FROM sales s
                   WHERE s.date BETWEEN ? AND ? AND s.status='POSTED'""", (m1, t))
    cogs = scalar("""SELECT COALESCE(SUM(i.qty*i.cost),0) FROM sale_items i JOIN sales s ON s.id=i.sale_id
                     WHERE s.date BETWEEN ? AND ? AND s.status='POSTED'""", (m1, t))
    dpp = scalar("SELECT COALESCE(SUM(dpp),0) FROM sales WHERE date BETWEEN ? AND ? AND status='POSTED'", (m1, t))
    ar = row("""SELECT COALESCE(SUM(total-paid),0) AS total,
                       COALESCE(SUM(CASE WHEN COALESCE(due_date,date)<? THEN total-paid ELSE 0 END),0) AS overdue
                FROM sales WHERE status='POSTED' AND payment_type='CREDIT' AND total-paid>0.005""", (t,))
    ap = row("""SELECT COALESCE(SUM(total-paid),0) AS total,
                       COALESCE(SUM(CASE WHEN COALESCE(due_date,date)<=? THEN total-paid ELSE 0 END),0) AS due
                FROM purchases WHERE status='POSTED' AND payment_type='CREDIT' AND total-paid>0.005""",
             ((dt.date.today() + dt.timedelta(days=7)).isoformat(),))
    books = rows("""SELECT b.code, b.name, b.type, COALESCE((SELECT SUM(l.debit-l.credit) FROM journal_lines l
                    JOIN journals j ON j.id=l.journal_id AND j.status='POSTED' WHERE l.account_id=b.account_id),0) AS balance
                    FROM cash_books b WHERE b.active=1 ORDER BY b.type, b.code""")
    daily = rows("""SELECT date, SUM(total) AS total, COUNT(*) AS invoices FROM sales
                    WHERE date>=? AND status='POSTED' GROUP BY date ORDER BY date""", (since,))
    top = rows("""SELECT p.sku, p.name, SUM(i.qty) AS qty, SUM(i.amount) AS amount FROM sale_items i
                  JOIN sales s ON s.id=i.sale_id JOIN products p ON p.id=i.product_id
                  WHERE s.date BETWEEN ? AND ? AND s.status='POSTED' GROUP BY p.id, p.sku, p.name
                  ORDER BY amount DESC LIMIT 8""", (m1, t))
    low = scalar("SELECT COUNT(*) FROM products WHERE active=1 AND min_stock>0 AND stock_qty<min_stock")
    out = dict(sales_today=r2(sales_today), sales_month=r2(month["total"]), invoices_month=month["invoices"],
               gross_profit=r2(dpp - cogs), ar=r2(ar["total"]), ar_overdue=r2(ar["overdue"]), ap=r2(ap["total"]),
               ap_due_7d=r2(ap["due"]), low_stock=low, daily=daily, top=top)
    if has_perm(g.user["role"], "finance", "rpt_cash"):
        out["books"] = books
        out["cash_total"] = r2(sum(b["balance"] for b in books))
    return jsonify(out)


# ------------------------------------------------------------------ SALES & PURCHASES
@bp.get("/api/reports/sales")
@auth("rpt_sales")
def rpt_sales():
    f, t = _range()
    group = request.args.get("group", "invoice")
    where = "s.date BETWEEN ? AND ? AND s.status='POSTED'"
    params = [f, t]
    if request.args.get("salesman_id"):
        where += " AND s.salesman_id=?"
        params.append(int(request.args["salesman_id"]))
    if request.args.get("customer_id"):
        where += " AND s.customer_id=?"
        params.append(int(request.args["customer_id"]))
    cost = "(SELECT COALESCE(SUM(i.qty*i.cost),0) FROM sale_items i WHERE i.sale_id=s.id)"
    if group == "product":
        data = rows(f"""SELECT p.sku, p.name, p.brand, SUM(i.qty) AS qty, SUM(i.amount) AS amount,
                               SUM(i.qty*i.cost) AS cogs, SUM(i.amount)-SUM(i.qty*i.cost) AS margin
                        FROM sale_items i JOIN sales s ON s.id=i.sale_id JOIN products p ON p.id=i.product_id
                        WHERE {where} GROUP BY p.id, p.sku, p.name, p.brand ORDER BY amount DESC""", params)
    else:
        key = {"day": "s.date", "customer": "c.code || ' ' || c.name", "salesman": "sm.code || ' ' || sm.name",
               "invoice": "s.no"}.get(group, "s.no")
        extra = ", s.date AS date, c.name AS customer, sm.code AS salesman, s.payment_type" if group == "invoice" else ""
        data = rows(f"""SELECT {key} AS label {extra}, COUNT(*) AS invoices, SUM(s.gross) AS gross,
                               SUM(s.line_disc+s.cash_disc) AS discount, SUM(s.dpp) AS net, SUM(s.vat) AS vat,
                               SUM(s.total) AS total, SUM({cost}) AS cogs, SUM(s.dpp)-SUM({cost}) AS margin,
                               MAX(sm.commission) AS commission_pct
                        FROM sales s JOIN customers c ON c.id=s.customer_id LEFT JOIN salesmen sm ON sm.id=s.salesman_id
                        WHERE {where} GROUP BY {key} {', s.id, s.date, c.name, sm.code, s.payment_type' if group == 'invoice' else ''}
                        ORDER BY {'s.date, s.no' if group == 'invoice' else 'label'}""", params)
        for d in data:
            if group == "salesman":
                d["commission"] = r2((d["net"] or 0) * (d["commission_pct"] or 0) / 100)
            d.pop("commission_pct", None)
    return jsonify(dict(rows=data, total=r2(sum(d.get("total") or d.get("amount") or 0 for d in data))))


@bp.get("/api/reports/purchases")
@auth("rpt_purchases")
def rpt_purchases():
    f, t = _range()
    group = request.args.get("group", "invoice")
    where, params = "x.date BETWEEN ? AND ? AND x.status='POSTED'", [f, t]
    if group == "product":
        data = rows(f"""SELECT p.sku, p.name, SUM(i.qty) AS qty, SUM(i.amount) AS amount,
                               SUM(i.qty*i.unit_cost) AS total_cost
                        FROM purchase_items i JOIN purchases x ON x.id=i.purchase_id JOIN products p ON p.id=i.product_id
                        WHERE {where} GROUP BY p.id, p.sku, p.name ORDER BY amount DESC""", params)
    elif group == "supplier":
        data = rows(f"""SELECT s.code || ' ' || s.name AS label, COUNT(*) AS invoices, SUM(x.gross) AS gross,
                               SUM(x.line_disc+x.cash_disc) AS discount, SUM(x.vat) AS vat, SUM(x.total) AS total,
                               SUM(x.total-x.paid) AS balance
                        FROM purchases x JOIN suppliers s ON s.id=x.supplier_id WHERE {where}
                        GROUP BY s.id, s.code, s.name ORDER BY total DESC""", params)
    else:
        data = rows(f"""SELECT x.no AS label, x.date, s.name AS supplier, x.supplier_inv_no, x.payment_type,
                               x.gross, x.line_disc+x.cash_disc AS discount, x.vat, x.total, x.total-x.paid AS balance
                        FROM purchases x JOIN suppliers s ON s.id=x.supplier_id WHERE {where} ORDER BY x.date, x.no""",
                    params)
    return jsonify(dict(rows=data, total=r2(sum(d.get("total") or d.get("amount") or 0 for d in data))))


# ------------------------------------------------------------------ STOCK
@bp.get("/api/reports/stock")
@auth("rpt_stock", "inventory")
def rpt_stock():
    a = request.args
    where, params = ["p.active=1"], []
    for w in (a.get("q") or "").split():
        where.append("(p.sku LIKE ? OR p.name LIKE ? OR p.brand LIKE ?)")
        params += [f"%{w}%"] * 3
    if a.get("category_id"):
        where.append("p.category_id=?")
        params.append(int(a["category_id"]))
    st = a.get("stock")
    if st == "in":
        where.append("p.stock_qty>0")
    elif st == "zero":
        where.append("p.stock_qty=0")
    elif st == "negative":
        where.append("p.stock_qty<0")
    elif st == "low":
        where.append("p.min_stock>0 AND p.stock_qty<p.min_stock")
    data = rows(f"""SELECT p.id, p.sku, p.name, p.brand, c.name AS category, p.pack_qty, p.stock_qty, p.min_stock,
                           p.avg_cost, p.stock_qty*p.avg_cost AS value, p.price_sell
                    FROM products p LEFT JOIN categories c ON c.id=p.category_id
                    WHERE {' AND '.join(where)} ORDER BY p.name""", params)
    for d in data:
        d["boxes"] = r2(d["stock_qty"] / d["pack_qty"]) if d["pack_qty"] else None
    return jsonify(dict(rows=data, qty=sum(d["stock_qty"] for d in data), value=r2(sum(d["value"] for d in data))))


@bp.get("/api/reports/stock-card")
@auth("rpt_stock", "inventory")
def rpt_stock_card():
    pid = request.args.get("product_id")
    p = row("SELECT id, sku, name, stock_qty, avg_cost FROM products WHERE id=?", (pid,))
    if not p:
        raise ApiError("Choose a product")
    f, t = _range()
    opening = scalar("SELECT COALESCE(SUM(qty_in-qty_out),0) FROM stock_moves WHERE product_id=? AND date<?", (pid, f))
    moves = rows("""SELECT date, ref_type, ref_no, qty_in, qty_out, unit_cost, note FROM stock_moves
                    WHERE product_id=? AND date BETWEEN ? AND ? ORDER BY date, id""", (pid, f, t))
    bal = opening
    for m in moves:
        bal += m["qty_in"] - m["qty_out"]
        m["balance"] = bal
    return jsonify(dict(product=p, opening=opening, moves=moves, closing=bal))


# ------------------------------------------------------------------ CASH
def _acc_balance(account_id, before=None, upto=None):
    q = """SELECT COALESCE(SUM(l.debit-l.credit),0) FROM journal_lines l JOIN journals j ON j.id=l.journal_id
           WHERE j.status='POSTED' AND l.account_id=?"""
    p = [account_id]
    if before:
        q += " AND j.date<?"
        p.append(before)
    if upto:
        q += " AND j.date<=?"
        p.append(upto)
    return scalar(q, p) or 0


@bp.get("/api/reports/cash-summary")
@auth("rpt_cash")
def rpt_cash_summary():
    f, t = _range()
    out = []
    for b in rows("SELECT * FROM cash_books WHERE active=1 ORDER BY type, code"):
        mv = row("""SELECT COALESCE(SUM(l.debit),0) AS cash_in, COALESCE(SUM(l.credit),0) AS cash_out
                    FROM journal_lines l JOIN journals j ON j.id=l.journal_id
                    WHERE j.status='POSTED' AND l.account_id=? AND j.date BETWEEN ? AND ?""", (b["account_id"], f, t))
        op = _acc_balance(b["account_id"], before=f)
        out.append(dict(id=b["id"], code=b["code"], name=b["name"], type=b["type"], opening=r2(op),
                        cash_in=r2(mv["cash_in"]), cash_out=r2(mv["cash_out"]),
                        closing=r2(op + mv["cash_in"] - mv["cash_out"])))
    return jsonify(out)


@bp.get("/api/reports/cashbook")
@auth("rpt_cash")
def rpt_cashbook():
    b = row("SELECT * FROM cash_books WHERE id=?", (request.args.get("cash_book_id"),))
    if not b:
        raise ApiError("Choose a cash/bank book")
    f, t = _range()
    return jsonify(_ledger(b["account_id"], f, t, title=b["name"]))


def _ledger(account_id, f, t, title=None):
    opening = _acc_balance(account_id, before=f)
    lines = rows("""SELECT j.date, j.no, j.source, j.description, l.memo, l.debit, l.credit
                    FROM journal_lines l JOIN journals j ON j.id=l.journal_id
                    WHERE j.status='POSTED' AND l.account_id=? AND j.date BETWEEN ? AND ? ORDER BY j.date, j.id""",
                 (account_id, f, t))
    bal = opening
    for ln in lines:
        bal += ln["debit"] - ln["credit"]
        ln["balance"] = r2(bal)
    return dict(title=title, opening=r2(opening), lines=lines, closing=r2(bal),
                debit=r2(sum(x["debit"] for x in lines)), credit=r2(sum(x["credit"] for x in lines)))


# ------------------------------------------------------------------ RECEIVABLES / PAYABLES
def _open_docs(kind, as_of):
    table, ptable, fk = ("sales", "customers", "customer_id") if kind == "AR" else ("purchases", "suppliers", "supplier_id")
    extra = ", sm.code AS salesman_code" if kind == "AR" else ""
    join = "LEFT JOIN salesmen sm ON sm.id=x.salesman_id" if kind == "AR" else ""
    return rows(f"""SELECT x.id, x.no, x.date, COALESCE(x.due_date, x.date) AS due_date, x.total, x.paid,
                           x.total-x.paid AS balance, p.id AS partner_id, p.code AS partner_code, p.name AS partner_name,
                           p.city {extra}
                    FROM {table} x JOIN {ptable} p ON p.id=x.{fk} {join}
                    WHERE x.status='POSTED' AND x.payment_type='CREDIT' AND x.total-x.paid>0.005 AND x.date<=?
                    ORDER BY p.code, x.date""", (as_of,))


def _kind_perm():
    kind = request.args.get("kind", "AR").upper()
    if kind not in ("AR", "AP"):
        raise ApiError("kind must be AR or AP")
    if not has_perm(g.user["role"], "rpt_receivables" if kind == "AR" else "rpt_payables"):
        raise ApiError("Access denied for your role", 403)
    return kind


@bp.get("/api/reports/aging")
@auth()
def rpt_aging():
    kind = _kind_perm()
    as_of = request.args.get("as_of") or today()
    ref = dt.date.fromisoformat(as_of)
    parts = {}
    for d in _open_docs(kind, as_of):
        late = (ref - dt.date.fromisoformat(d["due_date"])).days
        b = "current" if late <= 0 else "d1_30" if late <= 30 else "d31_60" if late <= 60 else "d61_90" if late <= 90 else "d90"
        p = parts.setdefault(d["partner_id"], dict(code=d["partner_code"], name=d["partner_name"], city=d["city"],
                                                   current=0, d1_30=0, d31_60=0, d61_90=0, d90=0, total=0, docs=0))
        p[b] = r2(p[b] + d["balance"])
        p["total"] = r2(p["total"] + d["balance"])
        p["docs"] += 1
    data = sorted(parts.values(), key=lambda x: -x["total"])
    totals = {k: r2(sum(p[k] for p in data)) for k in ("current", "d1_30", "d31_60", "d61_90", "d90", "total")}
    return jsonify(dict(rows=data, totals=totals, as_of=as_of))


@bp.get("/api/reports/due")
@auth()
def rpt_due():
    """Invoices falling due in [from, to] (default today .. +30 days) plus everything already overdue,
    one group per customer / supplier."""
    kind = _kind_perm()
    a = request.args
    t = dt.date.today()
    f = a.get("from") or t.isoformat()
    to = a.get("to") or (t + dt.timedelta(days=30)).isoformat()
    only_overdue = a.get("overdue") == "1"
    groups = {}
    for d in _open_docs(kind, t.isoformat()):
        days = (dt.date.fromisoformat(d["due_date"]) - t).days
        overdue = days < 0
        if only_overdue and not overdue:
            continue
        if not overdue and not (f <= d["due_date"] <= to):
            continue
        if a.get("partner_id") and str(d["partner_id"]) != a["partner_id"]:
            continue
        d["days"] = days
        d["status"] = (f"Overdue {-days} day(s)" if overdue else "Due today" if days == 0 else f"Due in {days} day(s)")
        gr = groups.setdefault(d["partner_id"], dict(partner_id=d["partner_id"], code=d["partner_code"],
                                                     name=d["partner_name"], city=d["city"], docs=[], balance=0,
                                                     overdue=0, nearest=d["due_date"], latest=0))
        gr["docs"].append(d)
        gr["balance"] = r2(gr["balance"] + d["balance"])
        if days <= 0:
            gr["overdue"] = r2(gr["overdue"] + d["balance"])
        gr["nearest"] = min(gr["nearest"], d["due_date"])
        gr["latest"] = max(gr["latest"], -days)
    data = sorted(groups.values(), key=lambda x: x["code"])
    for gr in data:
        gr["docs"].sort(key=lambda d: d["due_date"])
    return jsonify(dict(partners=data, balance=r2(sum(x["balance"] for x in data)),
                        overdue=r2(sum(x["overdue"] for x in data)), **{"from": f, "to": to}))


# ------------------------------------------------------------------ GENERAL LEDGER & STATEMENTS
@bp.get("/api/reports/ledger")
@auth("rpt_ledger")
def rpt_ledger():
    a = row("SELECT * FROM accounts WHERE id=?", (request.args.get("account_id"),))
    if not a:
        raise ApiError("Choose an account")
    f, t = _range()
    return jsonify(_ledger(a["id"], f, t, title=f"{a['code']} {a['name']}"))


def _balances(f=None, t=None):
    q = """SELECT a.id, a.code, a.name, a.type, a.system_key, COALESCE(SUM(l.debit),0) AS debit,
                  COALESCE(SUM(l.credit),0) AS credit
           FROM accounts a LEFT JOIN journal_lines l ON l.account_id=a.id
           LEFT JOIN journals j ON j.id=l.journal_id
           WHERE a.is_header=0 AND (l.id IS NULL OR (j.status='POSTED'"""
    p = []
    if f:
        q += " AND j.date>=?"
        p.append(f)
    if t:
        q += " AND j.date<=?"
        p.append(t)
    q += ")) GROUP BY a.id, a.code, a.name, a.type, a.system_key ORDER BY a.code"
    out = rows(q, p)
    for r in out:
        r["balance"] = r2(r["debit"] - r["credit"]) if r["type"] in DEBIT_NORMAL else r2(r["credit"] - r["debit"])
    return out


@bp.get("/api/reports/trial-balance")
@auth("rpt_ledger")
def rpt_trial_balance():
    _, t = _range()
    data = [r for r in _balances(None, t) if abs(r["debit"]) > 0.005 or abs(r["credit"]) > 0.005]
    for r in data:
        net = r["debit"] - r["credit"]
        r["dr"], r["cr"] = (r2(net), 0) if net >= 0 else (0, r2(-net))
    return jsonify(dict(rows=data, debit=r2(sum(r["dr"] for r in data)), credit=r2(sum(r["cr"] for r in data)), as_of=t))


def _pl(f, t):
    bals = _balances(f, t)
    sec = {k: [r for r in bals if r["type"] == k and abs(r["balance"]) > 0.005]
           for k in ("REVENUE", "COGS", "EXPENSE", "OTHER_INCOME", "OTHER_EXPENSE")}
    tot = {k: r2(sum(r["balance"] for r in v)) for k, v in sec.items()}
    gross = r2(tot["REVENUE"] - tot["COGS"])
    operating = r2(gross - tot["EXPENSE"])
    net = r2(operating + tot["OTHER_INCOME"] - tot["OTHER_EXPENSE"])
    return dict(sections=sec, totals=tot, gross_profit=gross, operating_profit=operating, net_profit=net)


@bp.get("/api/reports/pl")
@auth("rpt_pl")
def rpt_pl():
    f, t = _range()
    out = _pl(f, t)
    out.update({"from": f, "to": t})
    return jsonify(out)


@bp.get("/api/reports/bs")
@auth("rpt_bs")
def rpt_bs():
    as_of = request.args.get("as_of") or today()
    bals = _balances(None, as_of)
    assets = [r for r in bals if r["type"] == "ASSET" and abs(r["balance"]) > 0.005]
    liab = [r for r in bals if r["type"] == "LIABILITY" and abs(r["balance"]) > 0.005]
    equity = [r for r in bals if r["type"] == "EQUITY" and abs(r["balance"]) > 0.005]
    year_start = as_of[:4] + "-01-01"
    earn_before = _pl(None, (dt.date.fromisoformat(year_start) - dt.timedelta(days=1)).isoformat())["net_profit"]
    earn_year = _pl(year_start, as_of)["net_profit"]
    if abs(earn_before) > 0.005:
        equity.append(dict(code="", name="Retained earnings (prior years)", balance=earn_before))
    equity.append(dict(code="", name="Current year earnings", balance=earn_year))
    ta = r2(sum(r["balance"] for r in assets))
    tl = r2(sum(r["balance"] for r in liab))
    te = r2(sum(r["balance"] for r in equity))
    return jsonify(dict(as_of=as_of, assets=assets, liabilities=liab, equity=equity, total_assets=ta,
                        total_liabilities=tl, total_equity=te, balanced=abs(ta - tl - te) < 0.05))
