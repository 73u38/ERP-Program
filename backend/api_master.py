"""Master data: categories, products, salesmen, customers, suppliers, chart of accounts, cash/bank books."""
import csv
import io

from flask import Blueprint, g, jsonify, request

from core import (ApiError, audit, auth, body, commit, execute, gen_barcode, gen_sku, get_setting, has_perm, next_seq,
                  num, row, rows, scalar)

bp = Blueprint("master", __name__)


def _save(table, fields, rid, b, unique_msg="Code already in use"):
    """Generic insert/update with an audit entry listing the changed columns (old -> new)."""
    vals = [b.get(f) for f in fields]
    if rid:
        old = row(f"SELECT * FROM {table} WHERE id=?", (rid,))
        if not old:
            raise ApiError("Data not found", 404)
        dup = "code" in fields and scalar(f"SELECT 1 FROM {table} WHERE code=? AND id<>?", (b.get("code"), rid))
        if dup:
            raise ApiError(unique_msg)
        execute(f"UPDATE {table} SET {', '.join(f + '=?' for f in fields)} WHERE id=?", (*vals, rid))
        diff = {f: [old.get(f), b.get(f)] for f in fields if str(old.get(f) or "") != str(b.get(f) or "")}
        audit(f"{table.upper()}_UPDATE", str(b.get("code") or b.get("sku") or b.get("name") or rid), diff)
        return rid
    if "code" in fields and scalar(f"SELECT 1 FROM {table} WHERE code=?", (b.get("code"),)):
        raise ApiError(unique_msg)
    cur = execute(f"INSERT INTO {table}({', '.join(fields)}) VALUES({', '.join('?' * len(fields))})", vals)
    audit(f"{table.upper()}_CREATE", str(b.get("code") or b.get("sku") or b.get("name") or cur.lastrowid),
          {f: b.get(f) for f in fields})
    return cur.lastrowid


def _active(b):
    return 0 if b.get("active") in (0, False, "0") else 1


# ------------------------------------------------------------------ CATEGORIES
@bp.get("/api/categories")
@auth()
def categories():
    return jsonify(rows("""SELECT c.*, (SELECT COUNT(*) FROM products p WHERE p.category_id=c.id) AS products
                           FROM categories c ORDER BY c.name"""))


@bp.post("/api/categories")
@bp.put("/api/categories/<int:rid>")
@auth("master")
def categories_save(rid=None):
    b = body()
    if not (b.get("name") or "").strip():
        raise ApiError("Category name is required")
    b["code"] = (b.get("code") or "").strip().upper() or None
    rid = _save("categories", ["name", "code"], rid, b)
    commit()
    return jsonify(id=rid)


@bp.delete("/api/categories/<int:rid>")
@auth("master")
def categories_delete(rid):
    if scalar("SELECT 1 FROM products WHERE category_id=?", (rid,)):
        raise ApiError("The category still has products")
    execute("DELETE FROM categories WHERE id=?", (rid,))
    audit("CATEGORIES_DELETE", str(rid))
    commit()
    return jsonify(ok=True)


# ------------------------------------------------------------------ PRODUCTS
PRODUCT_FIELDS = ["sku", "barcode", "name", "category_id", "brand", "color", "size", "pack_qty", "sale_step",
                  "price_buy", "price_sell", "min_price", "min_stock", "active"]


def _hide_cost(data):
    if has_perm(g.user["role"], "cost_view"):
        return data
    for p in data:
        for k in ("price_buy", "avg_cost"):
            p.pop(k, None)
    return data


@bp.get("/api/products")
@auth()
def products():
    a = request.args
    where, params = ["1=1"], []
    if a.get("active", "1") == "1":
        where.append("p.active=1")
    for w in (a.get("q") or "").split():
        where.append("(p.sku LIKE ? OR p.name LIKE ? OR p.barcode LIKE ? OR p.brand LIKE ? OR p.color LIKE ?)")
        params += [f"%{w}%"] * 5
    if a.get("category_id"):
        where.append("p.category_id=?")
        params.append(int(a["category_id"]))
    sql = f"""SELECT p.*, c.name AS category FROM products p LEFT JOIN categories c ON c.id=p.category_id
              WHERE {' AND '.join(where)} ORDER BY p.name"""
    total = scalar(f"SELECT COUNT(*) FROM products p WHERE {' AND '.join(where)}", params)
    limit, offset = min(int(a.get("limit") or 500), 2000), int(a.get("offset") or 0)
    return jsonify(rows=_hide_cost(rows(sql + f" LIMIT {limit} OFFSET {offset}", params)), total=total)


@bp.get("/api/products/lookup")
@auth()
def products_lookup():
    """Exact barcode / SKU match (POS scanner)."""
    code = (request.args.get("code") or "").strip()
    p = row("""SELECT p.*, c.name AS category FROM products p LEFT JOIN categories c ON c.id=p.category_id
               WHERE p.active=1 AND (p.barcode=? OR upper(p.sku)=upper(?))""", (code, code))
    if not p:
        raise ApiError(f"No product with barcode / SKU '{code}'", 404)
    return jsonify(_hide_cost([p])[0])


@bp.get("/api/products/<int:rid>")
@auth()
def product_get(rid):
    p = row("SELECT p.*, c.name AS category FROM products p LEFT JOIN categories c ON c.id=p.category_id WHERE p.id=?",
            (rid,))
    if not p:
        raise ApiError("Product not found", 404)
    return jsonify(_hide_cost([p])[0])


@bp.post("/api/products")
@bp.put("/api/products/<int:rid>")
@auth("master")
def products_save(rid=None):
    b = body()
    if not (b.get("name") or "").strip():
        raise ApiError("Product name is required")
    b["category_id"] = int(b["category_id"]) if b.get("category_id") else None
    for k in ("pack_qty", "price_buy", "price_sell", "min_price", "min_stock"):
        b[k] = num(b.get(k))
    b["sale_step"] = int(num(b.get("sale_step")))
    b["active"] = _active(b)
    if rid and not has_perm(g.user["role"], "cost_view"):
        b["price_buy"] = scalar("SELECT price_buy FROM products WHERE id=?", (rid,))
    b["sku"] = (b.get("sku") or "").strip().upper() or (None if rid else gen_sku(b["category_id"]))
    if rid and not b["sku"]:
        b["sku"] = scalar("SELECT sku FROM products WHERE id=?", (rid,))
    b["barcode"] = (b.get("barcode") or "").strip() or (None if rid else gen_barcode())
    if b["barcode"] and scalar("SELECT 1 FROM products WHERE barcode=? AND id<>?", (b["barcode"], rid or 0)):
        raise ApiError("Barcode already used by another product")
    if scalar("SELECT 1 FROM products WHERE sku=? AND id<>?", (b["sku"], rid or 0)):
        raise ApiError("SKU already in use")
    rid = _save("products", PRODUCT_FIELDS, rid, b)
    commit()
    return jsonify(id=rid, sku=b["sku"], barcode=b["barcode"])


@bp.post("/api/products/import")
@auth("master")
def products_import():
    """CSV import: sku,name,category,brand,color,size,pack_qty,price_buy,price_sell (header row required)."""
    f = request.files.get("file")
    text = f.read().decode("utf-8-sig") if f else (body().get("csv") or "")
    cats = {r["name"].lower(): r["id"] for r in rows("SELECT id, name FROM categories")}
    added = updated = 0
    for r in csv.DictReader(io.StringIO(text)):
        name = (r.get("name") or "").strip()
        if not name:
            continue
        cid = cats.get((r.get("category") or "").strip().lower())
        sku = (r.get("sku") or "").strip().upper()
        vals = (name, cid, r.get("brand"), r.get("color"), r.get("size"), num(r.get("pack_qty")), num(r.get("price_buy")),
                num(r.get("price_sell")))
        if sku and scalar("SELECT 1 FROM products WHERE sku=?", (sku,)):
            execute("""UPDATE products SET name=?,category_id=?,brand=?,color=?,size=?,pack_qty=?,price_buy=?,price_sell=?
                       WHERE sku=?""", (*vals, sku))
            updated += 1
        else:
            execute("""INSERT INTO products(name,category_id,brand,color,size,pack_qty,price_buy,price_sell,sku,barcode)
                       VALUES(?,?,?,?,?,?,?,?,?,?)""", (*vals, sku or gen_sku(cid), gen_barcode()))
            added += 1
    audit("PRODUCTS_IMPORT", "", {"added": added, "updated": updated})
    commit()
    return jsonify(added=added, updated=updated)


@bp.get("/api/brands")
@auth()
def brands():
    return jsonify([r["brand"] for r in rows("""SELECT DISTINCT brand FROM products WHERE brand IS NOT NULL AND brand<>''
                                                UNION SELECT DISTINCT brand FROM suppliers WHERE brand IS NOT NULL AND brand<>''
                                                ORDER BY 1""")])


# ------------------------------------------------------------------ SALESMEN
@bp.get("/api/salesmen")
@auth()
def salesmen():
    return jsonify(rows("SELECT * FROM salesmen ORDER BY code"))


@bp.post("/api/salesmen")
@bp.put("/api/salesmen/<int:rid>")
@auth("master")
def salesmen_save(rid=None):
    b = body()
    b["code"] = (b.get("code") or "").strip()
    if not b["code"] or not (b.get("name") or "").strip():
        raise ApiError("Salesman code and name are required")
    b["commission"] = num(b.get("commission"))
    b["active"] = _active(b)
    rid = _save("salesmen", ["code", "name", "phone", "area", "commission", "active"], rid, b)
    commit()
    return jsonify(id=rid)


# ------------------------------------------------------------------ CUSTOMERS & SUPPLIERS
CUSTOMER_FIELDS = ["code", "name", "address", "city", "phone", "term_days", "credit_limit", "disc1", "disc2", "disc3",
                   "salesman_id", "tax_id", "active"]
SUPPLIER_FIELDS = ["code", "name", "address", "city", "phone", "term_days", "disc1", "disc2", "disc3", "brand", "tax_id",
                   "active"]


@bp.get("/api/customers")
@auth()
def customers():
    return jsonify(rows("""SELECT c.*, s.code AS salesman_code, s.name AS salesman_name,
                                  (SELECT COALESCE(SUM(total-paid),0) FROM sales x WHERE x.customer_id=c.id
                                   AND x.status='POSTED' AND x.payment_type='CREDIT') AS balance
                           FROM customers c LEFT JOIN salesmen s ON s.id=c.salesman_id ORDER BY c.code"""))


@bp.post("/api/customers")
@bp.put("/api/customers/<int:rid>")
@auth("master")
def customers_save(rid=None):
    b = body()
    if not (b.get("name") or "").strip():
        raise ApiError("Customer name is required")
    b["code"] = (b.get("code") or "").strip().upper() or f"C{next_seq('CUSTOMER') + 1000:05d}"
    for k in ("credit_limit", "disc1", "disc2", "disc3"):
        b[k] = num(b.get(k))
    b["term_days"] = int(num(b.get("term_days"), 30))
    b["salesman_id"] = int(b["salesman_id"]) if b.get("salesman_id") else None
    b["active"] = _active(b)
    rid = _save("customers", CUSTOMER_FIELDS, rid, b)
    commit()
    return jsonify(id=rid, code=b["code"])


@bp.get("/api/suppliers")
@auth()
def suppliers():
    return jsonify(rows("""SELECT s.*, (SELECT COALESCE(SUM(total-paid),0) FROM purchases x WHERE x.supplier_id=s.id
                                        AND x.status='POSTED' AND x.payment_type='CREDIT') AS balance
                           FROM suppliers s ORDER BY s.code"""))


@bp.post("/api/suppliers")
@bp.put("/api/suppliers/<int:rid>")
@auth("master", "purchase")
def suppliers_save(rid=None):
    b = body()
    if not (b.get("name") or "").strip():
        raise ApiError("Supplier name is required")
    b["code"] = (b.get("code") or "").strip().upper() or f"S{next_seq('SUPPLIER') + 100:05d}"
    for k in ("disc1", "disc2", "disc3"):
        b[k] = num(b.get(k))
    b["term_days"] = int(num(b.get("term_days"), 30))
    b["active"] = _active(b)
    rid = _save("suppliers", SUPPLIER_FIELDS, rid, b)
    commit()
    return jsonify(id=rid, code=b["code"])


# ------------------------------------------------------------------ CHART OF ACCOUNTS
@bp.get("/api/accounts")
@auth()
def accounts():
    return jsonify(rows("""SELECT a.*, COALESCE((SELECT SUM(l.debit-l.credit) FROM journal_lines l
                                     JOIN journals j ON j.id=l.journal_id AND j.status='POSTED'
                                     WHERE l.account_id=a.id),0) AS balance
                           FROM accounts a ORDER BY a.code"""))


@bp.post("/api/accounts")
@bp.put("/api/accounts/<int:rid>")
@auth("finance")
def accounts_save(rid=None):
    b = body()
    if not (b.get("code") or "").strip() or not (b.get("name") or "").strip():
        raise ApiError("Account code and name are required")
    if b.get("type") not in ("ASSET", "LIABILITY", "EQUITY", "REVENUE", "COGS", "EXPENSE", "OTHER_INCOME", "OTHER_EXPENSE"):
        raise ApiError("Invalid account type")
    b["is_header"] = 1 if b.get("is_header") else 0
    b["active"] = _active(b)
    if rid and b["is_header"] and scalar("SELECT 1 FROM journal_lines WHERE account_id=?", (rid,)):
        raise ApiError("An account with journal lines cannot become a header")
    rid = _save("accounts", ["code", "name", "type", "is_header", "active"], rid, b)
    commit()
    return jsonify(id=rid)


# ------------------------------------------------------------------ CASH / BANK BOOKS
@bp.get("/api/cashbooks")
@auth()
def cashbooks():
    data = rows("""SELECT b.*, a.code AS account_code,
                          COALESCE((SELECT SUM(l.debit-l.credit) FROM journal_lines l JOIN journals j ON j.id=l.journal_id
                                    AND j.status='POSTED' WHERE l.account_id=b.account_id),0) AS balance
                   FROM cash_books b JOIN accounts a ON a.id=b.account_id ORDER BY b.type, b.code""")
    if not has_perm(g.user["role"], "finance", "dashboard", "rpt_cash"):
        for d in data:
            d.pop("balance", None)
    return jsonify(data)


@bp.post("/api/cashbooks")
@auth("finance")
def cashbooks_create():
    """New cash/bank book: a GL account is created automatically (1-11xx cash, 1-12xx bank)."""
    b = body()
    code = (b.get("code") or "").strip().upper()
    typ = b.get("type")
    if not code or not (b.get("name") or "").strip() or typ not in ("CASH", "BANK"):
        raise ApiError("Code, name and type (CASH/BANK) are required")
    base = 1100 if typ == "CASH" else 1200
    n = base + 10
    while scalar("SELECT 1 FROM accounts WHERE code=?", (f"1-{n}",)):
        n += 10 if n < base + 90 else 1
    aid = execute("INSERT INTO accounts(code,name,type) VALUES(?,?, 'ASSET')",
                  (f"1-{n}", ("Bank — " if typ == "BANK" else "") + b["name"])).lastrowid
    cur = execute("""INSERT INTO cash_books(code,name,type,bank_name,account_no,account_holder,account_id)
                     VALUES(?,?,?,?,?,?,?)""", (code, b["name"], typ, b.get("bank_name"), b.get("account_no"),
                                               b.get("account_holder"), aid))
    audit("CASHBOOK_CREATE", code, {"type": typ, "account": f"1-{n}"})
    commit()
    return jsonify(id=cur.lastrowid)


@bp.put("/api/cashbooks/<int:rid>")
@auth("finance")
def cashbooks_update(rid):
    b = body()
    old = row("SELECT * FROM cash_books WHERE id=?", (rid,))
    if not old:
        raise ApiError("Cash book not found", 404)
    active = _active(b)
    if not active and old["active"]:
        bal = scalar("""SELECT COALESCE(SUM(l.debit-l.credit),0) FROM journal_lines l JOIN journals j ON j.id=l.journal_id
                        AND j.status='POSTED' WHERE l.account_id=?""", (old["account_id"],))
        if abs(bal or 0) > 0.005:
            raise ApiError("A cash book can only be closed when its balance is 0")
        if str(rid) == str(get_setting("pos_cash_book_id")):
            raise ApiError("This book receives POS cash sales — choose another one in Settings first")
    execute("UPDATE cash_books SET name=?, bank_name=?, account_no=?, account_holder=?, active=? WHERE id=?",
            (b.get("name") or old["name"], b.get("bank_name"), b.get("account_no"), b.get("account_holder"), active, rid))
    audit("CASHBOOK_UPDATE", old["code"], {"active": [old["active"], active]})
    commit()
    return jsonify(ok=True)
