"""Sales & purchase returns.

A return is first recorded as a DEPOSIT (customer deposit for sales returns, supplier-return receivable for purchase
returns) and then settled — in one or several steps — by offsetting a credit invoice of the same partner and/or by a
cash/bank refund.
"""
from flask import Blueprint, g, jsonify, request

from core import (ApiError, acc, audit, auth, body, book_account, check_date, commit, ensure_open_period, execute,
                  has_perm, next_no, num, post_journal, r2, row, rows, scalar, stock_in, stock_out, today, void_journal)

bp = Blueprint("returns", __name__)

K = {
    "SALES": dict(doc="sales", items="sale_items", fk="sale_id", partner="customer_id", ptable="customers",
                  perm="sales", prefix="SR"),
    "PURCHASE": dict(doc="purchases", items="purchase_items", fk="purchase_id", partner="supplier_id",
                     ptable="suppliers", perm="purchase", prefix="PR"),
}


def _k(kind):
    kind = (kind or "").upper()
    if kind not in K:
        raise ApiError("Return kind must be SALES or PURCHASE")
    if not has_perm(g.user["role"], K[kind]["perm"]):
        raise ApiError("Access denied for your role", 403)
    return kind, K[kind]


def _returned_qty(kind, source_item_id, exclude_return=0):
    return scalar("""SELECT COALESCE(SUM(ri.qty),0) FROM return_items ri JOIN returns r ON r.id=ri.return_id
                     WHERE r.kind=? AND r.status='POSTED' AND ri.source_item_id=? AND r.id<>?""",
                  (kind, source_item_id, exclude_return)) or 0


@bp.get("/api/returns")
@auth("sales", "purchase")
def returns_list():
    kind, k = _k(request.args.get("kind"))
    return jsonify(rows(f"""SELECT r.*, p.code AS partner_code, p.name AS partner_name, r.total-r.allocated AS remaining,
                                   u.username
                            FROM returns r JOIN {k['ptable']} p ON p.id=r.partner_id LEFT JOIN users u ON u.id=r.user_id
                            WHERE r.kind=? ORDER BY r.date DESC, r.id DESC LIMIT 1000""", (kind,)))


@bp.get("/api/returns/<int:rid>")
@auth("sales", "purchase")
def returns_get(rid):
    r = row("SELECT * FROM returns WHERE id=?", (rid,))
    if not r:
        raise ApiError("Return not found", 404)
    _, k = _k(r["kind"])
    r["partner"] = row(f"SELECT id, code, name FROM {k['ptable']} WHERE id=?", (r["partner_id"],))
    r["items"] = rows("""SELECT ri.*, p.sku, p.name FROM return_items ri JOIN products p ON p.id=ri.product_id
                         WHERE ri.return_id=?""", (rid,))
    r["allocs"] = rows("""SELECT a.*, cb.name AS cash_book FROM return_allocs a LEFT JOIN cash_books cb ON cb.id=a.cash_book_id
                          WHERE a.return_id=? ORDER BY a.id""", (rid,))
    return jsonify(r)


@bp.get("/api/returns/source/<kind>/<int:doc_id>")
@auth("sales", "purchase")
def returns_source(kind, doc_id):
    """Lines of the source invoice with the quantity still returnable and the value per pair."""
    kind, k = _k(kind)
    d = row(f"SELECT * FROM {k['doc']} WHERE id=? AND status='POSTED'", (doc_id,))
    if not d:
        raise ApiError("Invoice not found", 404)
    factor = (d["subtotal"] - d["cash_disc"]) / d["subtotal"] if d["subtotal"] else 1
    out = []
    for it in rows(f"""SELECT i.*, p.sku, p.name FROM {k['items']} i JOIN products p ON p.id=i.product_id
                       WHERE i.{k['fk']}=?""", (doc_id,)):
        left = it["qty"] - _returned_qty(kind, it["id"])
        value = it["unit_cost"] if kind == "PURCHASE" else it["net_price"] * factor
        out.append(dict(source_item_id=it["id"], product_id=it["product_id"], sku=it["sku"], name=it["name"],
                        qty_sold=it["qty"], qty_left=left, price=r2(value)))
    return jsonify(dict(id=d["id"], no=d["no"], date=d["date"], partner_id=d[k["partner"]], items=out))


def return_create(b):
    kind, k = _k(b.get("kind"))
    date = check_date(b.get("date") or today())
    ensure_open_period(date)
    partner = row(f"SELECT * FROM {k['ptable']} WHERE id=?", (b.get("partner_id"),))
    if not partner:
        raise ApiError("Partner not found")
    src = None
    if b.get("source_id"):
        src = row(f"SELECT * FROM {k['doc']} WHERE id=? AND status='POSTED'", (b["source_id"],))
        if not src or src[k["partner"]] != partner["id"]:
            raise ApiError("The source invoice does not belong to this partner")
    lines = []
    for it in b.get("items") or []:
        qty = num(it.get("qty"))
        if qty <= 0:
            continue
        price = r2(num(it.get("price")))
        if price < 0:
            raise ApiError("Return value cannot be negative")
        pid = int(it["product_id"])
        cost = None
        sid = it.get("source_item_id")
        if sid:
            si = row(f"SELECT * FROM {k['items']} WHERE id=? AND {k['fk']}=?", (sid, src["id"] if src else 0))
            if not si:
                raise ApiError("The line does not belong to the source invoice")
            left = si["qty"] - _returned_qty(kind, si["id"])
            if qty > left + 1e-9:
                name = scalar("SELECT name FROM products WHERE id=?", (pid,))
                raise ApiError(f"Returned quantity for '{name}' exceeds what is left ({left:g})")
            cost = si["cost"] if kind == "SALES" else si["unit_cost"]
        if cost is None:
            cost = scalar("SELECT avg_cost FROM products WHERE id=?", (pid,)) or 0
        lines.append(dict(product_id=pid, qty=qty, price=price, amount=r2(qty * price), cost=cost, source_item_id=sid))
    if not lines:
        raise ApiError("Enter at least one item to return")
    total = r2(sum(x["amount"] for x in lines))
    cost_total = r2(sum(x["qty"] * x["cost"] for x in lines))
    no = next_no(k["prefix"], date)
    rid = execute("""INSERT INTO returns(no,kind,date,partner_id,source_id,source_no,total,cost_total,note,user_id)
                     VALUES(?,?,?,?,?,?,?,?,?,?)""", (no, kind, date, partner["id"], src["id"] if src else None,
                                                     src["no"] if src else None, total, cost_total, b.get("note"),
                                                     g.user["id"])).lastrowid
    for x in lines:
        execute("""INSERT INTO return_items(return_id,product_id,qty,price,amount,cost,source_item_id)
                   VALUES(?,?,?,?,?,?,?)""", (rid, x["product_id"], x["qty"], x["price"], x["amount"], x["cost"],
                                             x["source_item_id"]))
        if kind == "SALES":
            stock_in(x["product_id"], x["qty"], x["cost"], date, "SALES_RETURN", rid, no)
        else:
            stock_out(x["product_id"], x["qty"], date, "PURCHASE_RETURN", rid, no, unit_cost=x["price"])
    if kind == "SALES":
        jl = [(acc("SALES_RETURN"), total, 0, partner["name"]), (acc("CUST_DEPOSIT"), 0, total),
              (acc("INVENTORY"), cost_total, 0), (acc("COGS"), 0, cost_total)]
    else:
        jl = [(acc("SUPP_RETURN"), total, 0, partner["name"]), (acc("INVENTORY"), 0, total)]
    jid = post_journal(date, "RETURN", rid, no, f"{kind.title()} return — {partner['name']}", jl)
    execute("UPDATE returns SET journal_id=? WHERE id=?", (jid, rid))
    audit(kind + "_RETURN", no, {"partner": partner["name"], "total": total, "source": src["no"] if src else None})
    return dict(id=rid, no=no, total=total)


@bp.post("/api/returns")
@auth("sales", "purchase")
def returns_post():
    res = return_create(body())
    commit()
    return jsonify(res)


def return_settle(rid, b):
    r = row("SELECT * FROM returns WHERE id=?", (rid,))
    if not r or r["status"] != "POSTED":
        raise ApiError("Return not found or void")
    kind, k = _k(r["kind"])
    date = check_date(b.get("date") or today())
    remaining = r2(r["total"] - r["allocated"])
    done = []
    for a in b.get("allocs") or []:
        amt = r2(num(a.get("amount")))
        if amt <= 0:
            continue
        if amt > remaining + 0.005:
            raise ApiError(f"Amount exceeds the unused return value ({remaining:,.2f})")
        if a.get("kind") == "NOTE":
            d = row(f"""SELECT * FROM {k['doc']} WHERE id=? AND {k['partner']}=? AND status='POSTED'
                        AND payment_type='CREDIT'""", (a.get("doc_id"), r["partner_id"]))
            if not d:
                raise ApiError("Credit invoice of the same partner not found")
            if amt > r2(d["total"] - d["paid"]) + 0.005:
                raise ApiError(f"Amount exceeds the balance of {d['no']}")
            execute(f"UPDATE {k['doc']} SET paid=paid+? WHERE id=?", (amt, d["id"]))
            jl = ([(acc("CUST_DEPOSIT"), amt, 0), (acc("AR"), 0, amt)] if kind == "SALES"
                  else [(acc("AP"), amt, 0), (acc("SUPP_RETURN"), 0, amt)])
            doc_id, doc_no, cb = d["id"], d["no"], None
        elif a.get("kind") == "CASH":
            cb = int(a.get("cash_book_id") or 0)
            ba = book_account(cb)
            jl = ([(acc("CUST_DEPOSIT"), amt, 0), (ba, 0, amt)] if kind == "SALES"
                  else [(ba, amt, 0), (acc("SUPP_RETURN"), 0, amt)])
            doc_id = doc_no = None
        else:
            raise ApiError("Settlement kind must be NOTE or CASH")
        aid = execute("""INSERT INTO return_allocs(return_id,date,kind,doc_id,doc_no,cash_book_id,amount,user_id)
                         VALUES(?,?,?,?,?,?,?,?)""", (rid, date, a["kind"], doc_id, doc_no, cb, amt, g.user["id"])).lastrowid
        jid = post_journal(date, "RETURN", rid, r["no"] + f"-A{aid}",
                           f"Return {r['no']} " + (f"offset against {doc_no}" if doc_no else "refunded"), jl)
        execute("UPDATE return_allocs SET journal_id=? WHERE id=?", (jid, aid))
        execute("UPDATE returns SET allocated=allocated+? WHERE id=?", (amt, rid))
        remaining = r2(remaining - amt)
        done.append(dict(kind=a["kind"], doc_no=doc_no, amount=amt))
    if not done:
        raise ApiError("Enter at least one amount")
    audit("RETURN_SETTLE", r["no"], done)
    return dict(ok=True, remaining=remaining)


@bp.post("/api/returns/<int:rid>/settle")
@auth("sales", "purchase")
def returns_settle(rid):
    res = return_settle(rid, body())
    commit()
    return jsonify(res)


@bp.post("/api/returns/allocs/<int:aid>/void")
@auth("sales", "purchase")
def allocs_void(aid):
    a = row("SELECT * FROM return_allocs WHERE id=?", (aid,))
    if not a or a["status"] != "POSTED":
        raise ApiError("Settlement not found or already void")
    r = row("SELECT * FROM returns WHERE id=?", (a["return_id"],))
    _, k = _k(r["kind"])
    if a["kind"] == "NOTE":
        execute(f"UPDATE {k['doc']} SET paid=paid-? WHERE id=?", (a["amount"], a["doc_id"]))
    void_journal(a["journal_id"])
    execute("UPDATE return_allocs SET status='VOID' WHERE id=?", (aid,))
    execute("UPDATE returns SET allocated=allocated-? WHERE id=?", (a["amount"], r["id"]))
    audit("RETURN_SETTLE_VOID", r["no"], {"amount": a["amount"], "doc_no": a["doc_no"]})
    commit()
    return jsonify(ok=True)


@bp.post("/api/returns/<int:rid>/void")
@auth("sales", "purchase")
def returns_void(rid):
    r = row("SELECT * FROM returns WHERE id=?", (rid,))
    if not r or r["status"] != "POSTED":
        raise ApiError("Return not found or already void")
    kind, k = _k(r["kind"])
    if kind == "SALES" and not has_perm(g.user["role"], "sales_void"):
        raise ApiError("Voiding a sales return needs the 'void sales invoices' permission", 403)
    if r["allocated"] > 0.005:
        raise ApiError("Void the settlements of this return first")
    ensure_open_period(r["date"])
    for it in rows("SELECT * FROM return_items WHERE return_id=?", (rid,)):
        if kind == "SALES":
            stock_out(it["product_id"], it["qty"], r["date"], "SALES_RETURN_VOID", rid, r["no"], force=True,
                      unit_cost=it["cost"])
        else:
            stock_in(it["product_id"], it["qty"], it["price"], r["date"], "PURCHASE_RETURN_VOID", rid, r["no"])
    void_journal(r["journal_id"])
    execute("UPDATE returns SET status='VOID' WHERE id=?", (rid,))
    audit(kind + "_RETURN_VOID", r["no"], {"total": r["total"]})
    commit()
    return jsonify(ok=True)
