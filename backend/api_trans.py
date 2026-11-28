"""Transactions: sales (POS) & purchase invoices, settlements, cash/bank entries, manual journals, stock opname."""
import datetime as dt

from flask import Blueprint, g, jsonify, request

from core import (ApiError, acc, audit, auth, body, book_account, calc_document, check_date, check_sale_multiples,
                  check_sale_prices, commit, consume_authorization, ensure_open_period, execute, get_setting, has_perm,
                  multiples_message, next_no, num, post_journal, prices_message, r2, row, rows, sales_no,
                  sales_no_preview, scalar, stock_in, stock_out, today, void_journal)

bp = Blueprint("trans", __name__)

DOC = {
    "sales": dict(table="sales", items="sale_items", fk="sale_id", partner="customer_id", ptable="customers",
                  perm=("pos", "sales")),
    "purchases": dict(table="purchases", items="purchase_items", fk="purchase_id", partner="supplier_id",
                      ptable="suppliers", perm=("purchase",)),
}


def _add_days(date, days):
    return (dt.date.fromisoformat(date) + dt.timedelta(days=int(days or 0))).isoformat()


def _pick_salesman(b, customer):
    """Locked salesman of the user > chosen salesman > customer default > '00' (office)."""
    if g.user.get("salesman_id"):
        return int(g.user["salesman_id"])
    if b.get("salesman_id"):
        return int(b["salesman_id"])
    if customer and customer.get("salesman_id"):
        return int(customer["salesman_id"])
    return scalar("SELECT id FROM salesmen WHERE code='00'") or scalar("SELECT id FROM salesmen ORDER BY code LIMIT 1")


@bp.post("/api/calc")
@auth()
def calc_preview():
    b = body()
    return jsonify(calc_document(b.get("items") or [], b.get("cash_disc_pct"), b.get("cash_disc"), b.get("vat_pct")))


@bp.get("/api/sales/next-no")
@auth("pos", "sales")
def sales_next_no():
    a = request.args
    date = check_date(a.get("date") or today())
    cust = row("SELECT * FROM customers WHERE id=?", (a.get("customer_id"),)) if a.get("customer_id") else None
    sid = _pick_salesman({"salesman_id": a.get("salesman_id")}, cust)
    code = scalar("SELECT code FROM salesmen WHERE id=?", (sid,))
    return jsonify(no=sales_no_preview(date, code), salesman_id=sid)


def doc_create(kind, b, edit_id=None, trusted=False):
    """Create (or, for sales, re-create when editing) an invoice: stock, journal, warnings. `trusted` is used only by the
    demo-data loader to skip the interactive OTP step."""
    d = DOC[kind]
    sales = kind == "sales"
    date = check_date(b.get("date") or today())
    ensure_open_period(date)
    partner = row(f"SELECT * FROM {d['ptable']} WHERE id=? AND active=1", (b.get("partner_id"),))
    if not partner:
        raise ApiError("Customer not found" if sales else "Supplier not found")
    pay = (b.get("payment_type") or "CASH").upper()
    if pay not in ("CASH", "CREDIT"):
        raise ApiError("Payment type must be CASH or CREDIT")
    if sales and partner["code"] == "GENERAL" and pay == "CREDIT":
        raise ApiError("Walk-in customers must pay cash")
    calc = calc_document(b.get("items") or [], b.get("cash_disc_pct"), b.get("cash_disc"), b.get("vat_pct"))

    old = None
    if edit_id:
        old = row("SELECT * FROM sales WHERE id=?", (edit_id,))
        if not old or old["status"] != "POSTED":
            raise ApiError("Invoice not found or already void")
        if g.user.get("salesman_id") and old["salesman_id"] != g.user["salesman_id"]:
            raise ApiError("You can only edit invoices of your own salesman")
        if scalar("SELECT 1 FROM returns WHERE kind='SALES' AND source_id=? AND status='POSTED'", (edit_id,)):
            raise ApiError("This invoice has returns — void the returns first")
        if old["payment_type"] == "CREDIT" and old["paid"] > 0.005 and calc["total"] < old["paid"] - 0.005:
            raise ApiError(f"New total is below the amount already paid ({old['paid']:,.0f})")

    # cash discount needs a supervisor OTP (unless switched off in Settings)
    auth_by = old["cash_disc_auth_by"] if old else None
    if calc["cash_disc"] > 0 and not trusted and get_setting("cash_disc_otp", "1") == "1":
        unchanged = old and r2(old["cash_disc"]) >= calc["cash_disc"] - 0.005
        if not unchanged:
            auth_by = consume_authorization(b.get("auth_token"), "SALES_CASH_DISC" if sales else "PURCHASE_CASH_DISC",
                                            calc["cash_disc_pct"], calc["cash_disc"], partner["code"])

    cash_book_id = None
    if pay == "CASH":
        cash_book_id = b.get("cash_book_id") or (get_setting("pos_cash_book_id") if sales else None)
        if not cash_book_id:
            raise ApiError("Choose a cash/bank book for a cash payment")
        cash_book_id = int(cash_book_id)
        book_account(cash_book_id)
    due = (b.get("due_date") or _add_days(date, partner["term_days"])) if pay == "CREDIT" else None

    if sales:
        salesman_id = _pick_salesman(b, partner)
        if pay == "CREDIT" and partner["credit_limit"] > 0:
            bal = scalar("""SELECT COALESCE(SUM(total-paid),0) FROM sales WHERE customer_id=? AND status='POSTED'
                            AND payment_type='CREDIT' AND id<>?""", (partner["id"], edit_id or 0))
            if bal + calc["total"] > partner["credit_limit"] + 0.005:
                raise ApiError(f"Credit limit exceeded: balance {bal:,.0f} + invoice {calc['total']:,.0f} > "
                               f"limit {partner['credit_limit']:,.0f}")
        lim = row("SELECT daily_sales_limit FROM users WHERE id=?", (g.user["id"],)) or {}
        if (lim.get("daily_sales_limit") or 0) > 0:
            done = scalar("""SELECT COALESCE(SUM(total),0) FROM sales WHERE user_id=? AND date=? AND status='POSTED'
                             AND id<>?""", (g.user["id"], date, edit_id or 0))
            if done + calc["total"] > lim["daily_sales_limit"] + 0.005:
                raise ApiError(f"Daily sales limit reached: today {done:,.0f} + {calc['total']:,.0f} > "
                               f"{lim['daily_sales_limit']:,.0f}")

    # reverse the old invoice when editing
    if old:
        for it in rows("SELECT * FROM sale_items WHERE sale_id=?", (edit_id,)):
            stock_in(it["product_id"], it["qty"], it["cost"], date, "SALES_EDIT", edit_id, old["no"], "Invoice edited")
        void_journal(old["journal_id"])
        execute("DELETE FROM sale_items WHERE sale_id=?", (edit_id,))

    paid = calc["total"] if pay == "CASH" else (old["paid"] if old else 0)
    head = dict(date=date, payment_type=pay, due_date=due, cash_book_id=cash_book_id, gross=calc["gross"],
                line_disc=calc["line_disc"], subtotal=calc["subtotal"], cash_disc_pct=calc["cash_disc_pct"],
                cash_disc=calc["cash_disc"], cash_disc_auth_by=auth_by, dpp=calc["dpp"], vat_pct=calc["vat_pct"],
                vat=calc["vat"], total=calc["total"], paid=paid, note=b.get("note"))
    head[d["partner"]] = partner["id"]
    if sales:
        head.update(salesman_id=salesman_id, tendered=num(b.get("tendered")))
    else:
        head["supplier_inv_no"] = b.get("supplier_inv_no")

    if old:
        no = old["no"]
        head.update(edited_by=g.user["id"], edited_at=dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    edit_count=old["edit_count"] + 1)
        execute(f"UPDATE sales SET {', '.join(k + '=?' for k in head)} WHERE id=?", (*head.values(), edit_id))
        rid = edit_id
    else:
        no = sales_no(date, scalar("SELECT code FROM salesmen WHERE id=?", (salesman_id,))) if sales else next_no("PI", date)
        head.update(no=no, user_id=g.user["id"])
        rid = execute(f"INSERT INTO {d['table']}({', '.join(head)}) VALUES({', '.join('?' * len(head))})",
                      list(head.values())).lastrowid

    total_cost = 0.0
    vat_to_cost = get_setting("purchase_vat_to_cost", "1") == "1"
    for it in calc["items"]:
        if sales:
            cost = stock_out(it["product_id"], it["qty"], date, "SALES", rid, no)
            total_cost += cost * it["qty"]
            execute("""INSERT INTO sale_items(sale_id,product_id,qty,price,disc1,disc2,disc3,net_price,amount,cost,
                                              uom,uom_qty,uom_price,uom_factor) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (rid, it["product_id"], it["qty"], it["price"], it["disc1"], it["disc2"], it["disc3"],
                     it["net_price"], it["amount"], cost, it["uom"], it["uom_qty"], it["uom_price"], it["uom_factor"]))
        else:
            base = (calc["total"] if vat_to_cost else calc["dpp"])
            unit_cost = it["net_price"] * (base / calc["subtotal"]) if calc["subtotal"] else 0
            stock_in(it["product_id"], it["qty"], unit_cost, date, "PURCHASE", rid, no)
            execute("""INSERT INTO purchase_items(purchase_id,product_id,qty,price,disc1,disc2,disc3,net_price,amount,
                                                  unit_cost,uom,uom_qty,uom_price,uom_factor)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (rid, it["product_id"], it["qty"], it["price"], it["disc1"], it["disc2"], it["disc3"],
                     it["net_price"], it["amount"], round(unit_cost, 4), it["uom"], it["uom_qty"], it["uom_price"],
                     it["uom_factor"]))
            execute("UPDATE products SET price_buy=? WHERE id=?", (round(unit_cost, 2), it["product_id"]))

    pname = partner["name"]
    if sales:
        debit_acc = book_account(cash_book_id) if pay == "CASH" else acc("AR")
        lines = [(debit_acc, calc["total"], 0, pname),
                 (acc("SALES_DISC"), calc["line_disc"] + calc["cash_disc"], 0, "Line + cash discounts"),
                 (acc("SALES"), 0, calc["gross"]),
                 (acc("VAT_OUT"), 0, calc["vat"]),
                 (acc("COGS"), r2(total_cost), 0),
                 (acc("INVENTORY"), 0, r2(total_cost))]
        jid = post_journal(date, "SALES", rid, no, f"{pay.title()} sale — {pname}", lines,
                           no=no + (f"-E{head['edit_count']}" if old else ""))
    else:
        credit_acc = book_account(cash_book_id) if pay == "CASH" else acc("AP")
        if vat_to_cost:
            lines = [(acc("INVENTORY"), calc["total"], 0, "Inventory (net of discounts, incl. supplier VAT)"),
                     (credit_acc, 0, calc["total"], pname)]
        else:
            lines = [(acc("INVENTORY"), calc["dpp"], 0), (acc("VAT_IN"), calc["vat"], 0), (credit_acc, 0, calc["total"], pname)]
        jid = post_journal(date, "PURCHASE", rid, no, f"{pay.title()} purchase — {pname}", lines)
    execute(f"UPDATE {d['table']} SET journal_id=? WHERE id=?", (jid, rid))

    warnings = []
    if sales:
        bad = check_sale_multiples(calc["items"])
        if bad:
            warnings.append(multiples_message(bad))
            audit("SALES_QTY_WARN", no, bad)
        badp = check_sale_prices(calc["items"], calc["subtotal"], calc["cash_disc"])
        if badp:
            warnings.append(prices_message(badp, has_perm(g.user["role"], "cost_view")))
            audit("SALES_PRICE_WARN", no, badp)
        if not old:
            import api_calls
            api_calls.close_for_sale(partner["id"], rid, date)
    action = ("SALES_EDIT" if old else "SALES_CREATE") if sales else "PURCHASE_CREATE"
    audit(action, no, {"partner": pname, "payment": pay, "total": calc["total"],
                       "items": [dict(product_id=i["product_id"], qty=i["qty"], price=i["price"]) for i in calc["items"]]})
    return dict(id=rid, no=no, total=calc["total"], warnings=warnings)


@bp.post("/api/<any(sales,purchases):kind>")
@auth()
def doc_post(kind):
    if not has_perm(g.user["role"], *DOC[kind]["perm"]):
        raise ApiError("Access denied for your role", 403)
    res = doc_create(kind, body())
    commit()
    return jsonify(res)


@bp.put("/api/sales/<int:rid>")
@auth("sales_edit")
def sales_edit(rid):
    res = doc_create("sales", body(), edit_id=rid)
    commit()
    return jsonify(res)


def _doc_list(kind):
    d = DOC[kind]
    a = request.args
    where, params = ["1=1"], []
    if a.get("from"):
        where.append("x.date>=?")
        params.append(a["from"])
    if a.get("to"):
        where.append("x.date<=?")
        params.append(a["to"])
    if a.get("status"):
        where.append("x.status=?")
        params.append(a["status"])
    if a.get("partner_id"):
        where.append(f"x.{d['partner']}=?")
        params.append(int(a["partner_id"]))
    if a.get("payment_type"):
        where.append("x.payment_type=?")
        params.append(a["payment_type"])
    if a.get("open") == "1":
        where.append("x.status='POSTED' AND x.payment_type='CREDIT' AND x.total-x.paid>0.005")
    if a.get("q"):
        where.append("(x.no LIKE ? OR p.name LIKE ? OR p.code LIKE ?)")
        params += [f"%{a['q']}%"] * 3
    extra = ", s.code AS salesman_code, s.name AS salesman_name" if kind == "sales" else ""
    join = "LEFT JOIN salesmen s ON s.id=x.salesman_id" if kind == "sales" else ""
    if kind == "sales" and a.get("salesman_id"):
        where.append("x.salesman_id=?")
        params.append(int(a["salesman_id"]))
    if kind == "sales" and g.user.get("salesman_id") and not has_perm(g.user["role"], "sales"):
        where.append("x.salesman_id=?")
        params.append(g.user["salesman_id"])
    limit = min(int(a.get("limit") or 500), 5000)
    return rows(f"""SELECT x.*, p.code AS partner_code, p.name AS partner_name, x.total-x.paid AS balance,
                           u.username {extra}
                    FROM {d['table']} x JOIN {d['ptable']} p ON p.id=x.{d['partner']}
                    LEFT JOIN users u ON u.id=x.user_id {join}
                    WHERE {' AND '.join(where)} ORDER BY x.date DESC, x.id DESC LIMIT {limit}""", params)


@bp.get("/api/sales")
@auth("pos", "sales", "reports")
def sales_list():
    return jsonify(_doc_list("sales"))


@bp.get("/api/purchases")
@auth("purchase", "reports")
def purchases_list():
    return jsonify(_doc_list("purchases"))


@bp.get("/api/<any(sales,purchases):kind>/<int:rid>")
@auth()
def doc_get(kind, rid):
    d = DOC[kind]
    if not has_perm(g.user["role"], *d["perm"], "reports"):
        raise ApiError("Access denied for your role", 403)
    h = row(f"""SELECT x.*, p.code AS partner_code, p.name AS partner_name, p.address AS partner_address,
                       p.city AS partner_city, u.username, cb.name AS cash_book_name
                FROM {d['table']} x JOIN {d['ptable']} p ON p.id=x.{d['partner']}
                LEFT JOIN users u ON u.id=x.user_id LEFT JOIN cash_books cb ON cb.id=x.cash_book_id WHERE x.id=?""", (rid,))
    if not h:
        raise ApiError("Invoice not found", 404)
    if kind == "sales":
        h["salesman"] = row("SELECT code, name FROM salesmen WHERE id=?", (h["salesman_id"],))
    h["items"] = rows(f"""SELECT i.*, pr.sku, pr.name, pr.pack_qty, pr.barcode FROM {d['items']} i
                          JOIN products pr ON pr.id=i.product_id WHERE i.{d['fk']}=? ORDER BY i.id""", (rid,))
    kind_code = "AR" if kind == "sales" else "AP"
    h["payments"] = rows("""SELECT s.no, s.date, l.amount, s.reference, cb.name AS cash_book FROM settlement_lines l
                            JOIN settlements s ON s.id=l.settlement_id AND s.status='POSTED' AND s.kind=?
                            JOIN cash_books cb ON cb.id=s.cash_book_id WHERE l.doc_id=? ORDER BY s.date""", (kind_code, rid))
    h["returns"] = rows("""SELECT a.date, r.no, a.amount FROM return_allocs a JOIN returns r ON r.id=a.return_id
                           WHERE a.kind='NOTE' AND a.doc_id=? AND a.status='POSTED' AND r.kind=?""",
                        (rid, "SALES" if kind == "sales" else "PURCHASE"))
    h["company"] = dict(name=get_setting("company_name"), address=get_setting("company_address"),
                        phone=get_setting("company_phone"))
    return jsonify(h)


@bp.post("/api/<any(sales,purchases):kind>/<int:rid>/void")
@auth()
def doc_void(kind, rid):
    d = DOC[kind]
    if not has_perm(g.user["role"], "sales_void" if kind == "sales" else "purchase"):
        raise ApiError("Access denied for your role", 403)
    h = row(f"SELECT * FROM {d['table']} WHERE id=?", (rid,))
    if not h or h["status"] != "POSTED":
        raise ApiError("Invoice not found or already void")
    if h["payment_type"] == "CREDIT" and h["paid"] > 0.005:
        raise ApiError("This invoice has payments / return offsets — void those first")
    if scalar("SELECT 1 FROM returns WHERE kind=? AND source_id=? AND status='POSTED'",
              ("SALES" if kind == "sales" else "PURCHASE", rid)):
        raise ApiError("This invoice has returns — void the returns first")
    reason = (body().get("reason") or "").strip()
    if not reason:
        raise ApiError("A reason is required to void an invoice")
    ensure_open_period(h["date"])
    for it in rows(f"SELECT * FROM {d['items']} WHERE {d['fk']}=?", (rid,)):
        if kind == "sales":
            stock_in(it["product_id"], it["qty"], it["cost"], h["date"], "SALES_VOID", rid, h["no"], reason)
        else:
            stock_out(it["product_id"], it["qty"], h["date"], "PURCHASE_VOID", rid, h["no"], reason,
                      unit_cost=it["unit_cost"])
    void_journal(h["journal_id"])
    execute(f"UPDATE {d['table']} SET status='VOID', note=COALESCE(note,'') || ? WHERE id=?",
            (f" [VOID: {reason}]", rid))
    audit("SALES_VOID" if kind == "sales" else "PURCHASE_VOID", h["no"], {"reason": reason, "total": h["total"]})
    commit()
    return jsonify(ok=True)


# ------------------------------------------------------------------ SETTLEMENTS
@bp.get("/api/open-docs")
@auth("finance", "sales", "purchase")
def open_docs():
    kind = request.args.get("kind", "AR")
    table, fk = ("sales", "customer_id") if kind == "AR" else ("purchases", "supplier_id")
    return jsonify(rows(f"""SELECT id, no, date, due_date, total, paid, total-paid AS balance FROM {table}
                            WHERE {fk}=? AND status='POSTED' AND payment_type='CREDIT' AND total-paid>0.005
                            ORDER BY date, id""", (request.args.get("partner_id"),)))


@bp.get("/api/settlements")
@auth("finance")
def settlements_list():
    a = request.args
    where, params = ["1=1"], []
    if a.get("kind"):
        where.append("s.kind=?")
        params.append(a["kind"])
    if a.get("from"):
        where.append("s.date>=?")
        params.append(a["from"])
    if a.get("to"):
        where.append("s.date<=?")
        params.append(a["to"])
    data = rows(f"""SELECT s.*, cb.name AS cash_book,
                           CASE s.kind WHEN 'AR' THEN (SELECT name FROM customers WHERE id=s.partner_id)
                                ELSE (SELECT name FROM suppliers WHERE id=s.partner_id) END AS partner_name,
                           (SELECT GROUP_CONCAT(doc_no, ', ') FROM settlement_lines WHERE settlement_id=s.id) AS docs
                    FROM settlements s JOIN cash_books cb ON cb.id=s.cash_book_id
                    WHERE {' AND '.join(where)} ORDER BY s.date DESC, s.id DESC LIMIT 1000""", params)
    return jsonify(data)


def settlement_create(b):
    kind = b.get("kind")
    if kind not in ("AR", "AP"):
        raise ApiError("Kind must be AR (customer receipt) or AP (supplier payment)")
    date = check_date(b.get("date") or today())
    table, fk, ptable = ("sales", "customer_id", "customers") if kind == "AR" else ("purchases", "supplier_id", "suppliers")
    partner = row(f"SELECT * FROM {ptable} WHERE id=?", (b.get("partner_id"),))
    if not partner:
        raise ApiError("Partner not found")
    book_acc = book_account(int(b.get("cash_book_id") or 0))
    lines, total = [], 0.0
    for ln in b.get("lines") or []:
        amt = r2(num(ln.get("amount")))
        if amt <= 0:
            continue
        doc = row(f"SELECT * FROM {table} WHERE id=? AND {fk}=? AND status='POSTED' AND payment_type='CREDIT'",
                  (ln.get("doc_id"), partner["id"]))
        if not doc:
            raise ApiError("Invoice not found for this partner")
        if amt > r2(doc["total"] - doc["paid"]) + 0.005:
            raise ApiError(f"Payment for {doc['no']} exceeds its balance ({doc['total'] - doc['paid']:,.2f})")
        lines.append((doc, amt))
        total += amt
    if not lines:
        raise ApiError("Enter at least one invoice amount")
    no = next_no("RC" if kind == "AR" else "PY", date)
    sid = execute("""INSERT INTO settlements(no,date,kind,partner_id,cash_book_id,total,reference,note,user_id)
                     VALUES(?,?,?,?,?,?,?,?,?)""", (no, date, kind, partner["id"], int(b["cash_book_id"]), r2(total),
                                                   b.get("reference"), b.get("note"), g.user["id"])).lastrowid
    for doc, amt in lines:
        execute("INSERT INTO settlement_lines(settlement_id,doc_id,doc_no,amount) VALUES(?,?,?,?)", (sid, doc["id"], doc["no"], amt))
        execute(f"UPDATE {table} SET paid=paid+? WHERE id=?", (amt, doc["id"]))
    if kind == "AR":
        jl = [(book_acc, total, 0, partner["name"]), (acc("AR"), 0, total)]
    else:
        jl = [(acc("AP"), total, 0, partner["name"]), (book_acc, 0, total)]
    jid = post_journal(date, "AR_PAY" if kind == "AR" else "AP_PAY", sid, no,
                       ("Receipt from " if kind == "AR" else "Payment to ") + partner["name"], jl)
    execute("UPDATE settlements SET journal_id=? WHERE id=?", (jid, sid))
    audit("SETTLEMENT_" + kind, no, {"partner": partner["name"], "total": total, "docs": [d["no"] for d, _ in lines]})
    return dict(id=sid, no=no, total=r2(total))


@bp.post("/api/settlements")
@auth("finance")
def settlements_post():
    res = settlement_create(body())
    commit()
    return jsonify(res)


@bp.post("/api/settlements/<int:sid>/void")
@auth("finance")
def settlements_void(sid):
    s = row("SELECT * FROM settlements WHERE id=?", (sid,))
    if not s or s["status"] != "POSTED":
        raise ApiError("Settlement not found or already void")
    table = "sales" if s["kind"] == "AR" else "purchases"
    for ln in rows("SELECT * FROM settlement_lines WHERE settlement_id=?", (sid,)):
        execute(f"UPDATE {table} SET paid=paid-? WHERE id=?", (ln["amount"], ln["doc_id"]))
    void_journal(s["journal_id"])
    execute("UPDATE settlements SET status='VOID' WHERE id=?", (sid,))
    audit("SETTLEMENT_VOID", s["no"], {"total": s["total"]})
    commit()
    return jsonify(ok=True)


# ------------------------------------------------------------------ CASH / BANK ENTRIES
@bp.get("/api/cash")
@auth("finance")
def cash_list():
    a = request.args
    where, params = ["1=1"], []
    if a.get("cash_book_id"):
        where.append("(t.cash_book_id=? OR t.to_cash_book_id=?)")
        params += [int(a["cash_book_id"])] * 2
    if a.get("from"):
        where.append("t.date>=?")
        params.append(a["from"])
    if a.get("to"):
        where.append("t.date<=?")
        params.append(a["to"])
    return jsonify(rows(f"""SELECT t.*, b.name AS cash_book, tb.name AS to_cash_book, a.code AS account_code,
                                   a.name AS account_name
                            FROM cash_trans t JOIN cash_books b ON b.id=t.cash_book_id
                            LEFT JOIN cash_books tb ON tb.id=t.to_cash_book_id
                            LEFT JOIN accounts a ON a.id=t.counter_account_id
                            WHERE {' AND '.join(where)} ORDER BY t.date DESC, t.id DESC LIMIT 1000""", params))


def cash_create(b):
    kind = b.get("kind")
    if kind not in ("IN", "OUT", "TRANSFER"):
        raise ApiError("Kind must be IN, OUT or TRANSFER")
    date = check_date(b.get("date") or today())
    amount = r2(num(b.get("amount")))
    if amount <= 0:
        raise ApiError("Amount must be greater than 0")
    book_acc = book_account(int(b.get("cash_book_id") or 0))
    desc = (b.get("description") or "").strip() or {"IN": "Cash in", "OUT": "Cash out", "TRANSFER": "Transfer"}[kind]
    to_id = counter = None
    if kind == "TRANSFER":
        to_id = int(b.get("to_cash_book_id") or 0)
        if to_id == int(b["cash_book_id"]):
            raise ApiError("Choose a different destination book")
        lines = [(book_account(to_id), amount, 0), (book_acc, 0, amount)]
    else:
        counter = int(b.get("counter_account_id") or 0)
        if not scalar("SELECT 1 FROM accounts WHERE id=? AND is_header=0", (counter,)):
            raise ApiError("Choose the counter account")
        lines = [(book_acc, amount, 0), (counter, 0, amount)] if kind == "IN" else [(counter, amount, 0), (book_acc, 0, amount)]
    no = next_no({"IN": "CI", "OUT": "CO", "TRANSFER": "CT"}[kind], date)
    tid = execute("""INSERT INTO cash_trans(no,date,kind,cash_book_id,to_cash_book_id,counter_account_id,amount,description,user_id)
                     VALUES(?,?,?,?,?,?,?,?,?)""", (no, date, kind, int(b["cash_book_id"]), to_id, counter, amount, desc,
                                                   g.user["id"])).lastrowid
    jid = post_journal(date, "CASH", tid, no, desc, lines)
    execute("UPDATE cash_trans SET journal_id=? WHERE id=?", (jid, tid))
    audit("CASH_" + kind, no, {"amount": amount, "description": desc})
    return dict(id=tid, no=no)


@bp.post("/api/cash")
@auth("finance")
def cash_post():
    res = cash_create(body())
    commit()
    return jsonify(res)


@bp.post("/api/cash/<int:tid>/void")
@auth("finance")
def cash_void(tid):
    t = row("SELECT * FROM cash_trans WHERE id=?", (tid,))
    if not t or t["status"] != "POSTED":
        raise ApiError("Entry not found or already void")
    void_journal(t["journal_id"])
    execute("UPDATE cash_trans SET status='VOID' WHERE id=?", (tid,))
    audit("CASH_VOID", t["no"], {"amount": t["amount"]})
    commit()
    return jsonify(ok=True)


# ------------------------------------------------------------------ JOURNALS
@bp.get("/api/journals")
@auth("finance")
def journals_list():
    a = request.args
    where, params = ["1=1"], []
    if a.get("from"):
        where.append("j.date>=?")
        params.append(a["from"])
    if a.get("to"):
        where.append("j.date<=?")
        params.append(a["to"])
    if a.get("source"):
        where.append("j.source=?")
        params.append(a["source"])
    if a.get("q"):
        where.append("(j.no LIKE ? OR j.description LIKE ?)")
        params += [f"%{a['q']}%"] * 2
    js = rows(f"""SELECT j.*, u.username FROM journals j LEFT JOIN users u ON u.id=j.user_id
                  WHERE {' AND '.join(where)} ORDER BY j.date DESC, j.id DESC LIMIT 300""", params)
    if js:
        ids = [j["id"] for j in js]
        lines = rows(f"""SELECT l.*, a.code, a.name FROM journal_lines l JOIN accounts a ON a.id=l.account_id
                         WHERE l.journal_id IN ({','.join('?' * len(ids))}) ORDER BY l.id""", ids)
        by = {}
        for ln in lines:
            by.setdefault(ln["journal_id"], []).append(ln)
        for j in js:
            j["lines"] = by.get(j["id"], [])
    return jsonify(js)


@bp.post("/api/journals")
@auth("finance")
def journals_post():
    b = body()
    date = check_date(b.get("date") or today())
    lines = [(int(ln["account_id"]), num(ln.get("debit")), num(ln.get("credit")), ln.get("memo"))
             for ln in b.get("lines") or [] if ln.get("account_id")]
    if len(lines) < 2:
        raise ApiError("A journal needs at least two lines")
    no = next_no("JV", date)
    jid = post_journal(date, "MANUAL", None, no, b.get("description") or "General journal", lines, no=no)
    audit("JOURNAL_CREATE", no, {"description": b.get("description")})
    commit()
    return jsonify(id=jid, no=no)


@bp.post("/api/journals/<int:jid>/void")
@auth("finance")
def journals_void(jid):
    j = row("SELECT * FROM journals WHERE id=?", (jid,))
    if not j or j["status"] != "POSTED":
        raise ApiError("Journal not found or already void")
    if j["source"] != "MANUAL":
        raise ApiError("Only manual journals can be voided here — void the source document instead")
    void_journal(jid)
    audit("JOURNAL_VOID", j["no"])
    commit()
    return jsonify(ok=True)


# ------------------------------------------------------------------ STOCK OPNAME
@bp.get("/api/opnames")
@auth("inventory")
def opnames_list():
    return jsonify(rows("""SELECT o.*, c.name AS category, u.username,
                                  (SELECT COUNT(*) FROM stock_opname_lines l WHERE l.opname_id=o.id) AS lines,
                                  (SELECT COALESCE(SUM(diff_value),0) FROM stock_opname_lines l WHERE l.opname_id=o.id) AS diff_value
                           FROM stock_opnames o LEFT JOIN categories c ON c.id=o.category_id
                           LEFT JOIN users u ON u.id=o.user_id ORDER BY o.id DESC"""))


@bp.post("/api/opnames")
@auth("inventory")
def opnames_create():
    b = body()
    date = check_date(b.get("date") or today())
    cid = int(b["category_id"]) if b.get("category_id") else None
    no = next_no("SO", date)
    oid = execute("INSERT INTO stock_opnames(no,date,category_id,note,user_id) VALUES(?,?,?,?,?)",
                  (no, date, cid, b.get("note"), g.user["id"])).lastrowid
    prods = rows("SELECT id, stock_qty, avg_cost FROM products WHERE active=1" + (" AND category_id=?" if cid else "") +
                 " ORDER BY name", (cid,) if cid else ())
    for p in prods:
        execute("INSERT INTO stock_opname_lines(opname_id,product_id,system_qty,unit_cost) VALUES(?,?,?,?)",
                (oid, p["id"], p["stock_qty"], p["avg_cost"]))
    audit("OPNAME_CREATE", no, {"products": len(prods)})
    commit()
    return jsonify(id=oid, no=no)


@bp.get("/api/opnames/<int:oid>")
@auth("inventory")
def opname_get(oid):
    o = row("SELECT * FROM stock_opnames WHERE id=?", (oid,))
    if not o:
        raise ApiError("Stock opname not found", 404)
    o["lines"] = rows("""SELECT l.*, p.sku, p.name, p.barcode FROM stock_opname_lines l JOIN products p ON p.id=l.product_id
                         WHERE l.opname_id=? ORDER BY p.name""", (oid,))
    return jsonify(o)


@bp.put("/api/opnames/<int:oid>")
@auth("inventory")
def opname_save(oid):
    o = row("SELECT * FROM stock_opnames WHERE id=?", (oid,))
    if not o or o["status"] != "DRAFT":
        raise ApiError("Only a DRAFT stock opname can be changed")
    for ln in body().get("lines") or []:
        c = ln.get("counted_qty")
        execute("UPDATE stock_opname_lines SET counted_qty=? WHERE id=? AND opname_id=?",
                (None if c in (None, "") else num(c), ln["id"], oid))
    commit()
    return jsonify(ok=True)


def opname_apply(oid):
    o = row("SELECT * FROM stock_opnames WHERE id=?", (oid,))
    if not o or o["status"] != "DRAFT":
        raise ApiError("Stock opname not found or already posted")
    ensure_open_period(o["date"])
    gain = loss = 0.0
    for ln in rows("""SELECT l.*, p.stock_qty, p.avg_cost FROM stock_opname_lines l JOIN products p ON p.id=l.product_id
                      WHERE l.opname_id=? AND l.counted_qty IS NOT NULL""", (oid,)):
        diff = ln["counted_qty"] - ln["stock_qty"]
        if abs(diff) < 1e-9:
            execute("UPDATE stock_opname_lines SET diff_qty=0, diff_value=0 WHERE id=?", (ln["id"],))
            continue
        cost = ln["avg_cost"] or ln["unit_cost"]
        if diff > 0:
            stock_in(ln["product_id"], diff, cost, o["date"], "OPNAME", oid, o["no"])
            gain += diff * cost
        else:
            stock_out(ln["product_id"], -diff, o["date"], "OPNAME", oid, o["no"], force=True)
            loss += -diff * cost
        execute("UPDATE stock_opname_lines SET diff_qty=?, diff_value=?, unit_cost=? WHERE id=?",
                (diff, r2(diff * cost), cost, ln["id"]))
    jid = None
    net = r2(gain - loss)
    if abs(net) > 0.005:   # negative amounts are flipped to the other side by post_journal
        jid = post_journal(o["date"], "OPNAME", oid, o["no"], "Stock opname adjustment",
                           [(acc("INVENTORY"), net, 0), (acc("STOCK_ADJ"), 0, net)])
    execute("UPDATE stock_opnames SET status='POSTED', journal_id=? WHERE id=?", (jid, oid))
    audit("OPNAME_POST", o["no"], {"gain": r2(gain), "loss": r2(loss)})
    return dict(ok=True, gain=r2(gain), loss=r2(loss))


@bp.post("/api/opnames/<int:oid>/post")
@auth("inventory")
def opname_post(oid):
    res = opname_apply(oid)
    commit()
    return jsonify(res)
