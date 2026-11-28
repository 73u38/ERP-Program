"""Sales analysis: best sellers, monthly trend, reorder suggestions, slow / dead stock."""
import datetime as dt
import math

from flask import Blueprint, jsonify, request

from core import auth, r2, rows, strip_cost_response

bp = Blueprint("analysis", __name__)
bp.after_request(strip_cost_response)
FRESH_DAYS = 30


def _d(s):
    return dt.date.fromisoformat(s)


def _round_pack(q, pack):
    if q <= 0:
        return 0
    return int(math.ceil(q / pack) * pack) if pack and pack > 0 else int(math.ceil(q))


@bp.get("/api/analysis/top")
@auth("analysis")
def top():
    a = request.args
    t = dt.date.today()
    f = a.get("from") or (t - dt.timedelta(days=29)).isoformat()
    to = a.get("to") or t.isoformat()
    span = (_d(to) - _d(f)).days + 1
    pf, pt = (_d(f) - dt.timedelta(days=span)).isoformat(), (_d(f) - dt.timedelta(days=1)).isoformat()
    by = a.get("by", "product")
    key, label = {"brand": ("COALESCE(NULLIF(p.brand,''),'(no brand)')", "COALESCE(NULLIF(p.brand,''),'(no brand)')"),
                  "category": ("COALESCE(c.name,'(none)')", "COALESCE(c.name,'(none)')")}.get(by, ("p.id", "p.name"))
    q = f"""SELECT {key} AS k, {label} AS label, SUM(i.qty) AS qty, SUM(i.amount) AS amount, COUNT(DISTINCT s.id) AS invoices,
                   COUNT(DISTINCT s.customer_id) AS customers, SUM(i.qty*i.cost) AS cogs
            FROM sale_items i JOIN sales s ON s.id=i.sale_id JOIN products p ON p.id=i.product_id
            LEFT JOIN categories c ON c.id=p.category_id
            WHERE s.status='POSTED' AND s.date BETWEEN ? AND ? GROUP BY {key}, {label}"""
    cur = rows(q + " ORDER BY amount DESC LIMIT ?", (f, to, int(a.get("limit") or 50)))
    prev = {r["k"]: r for r in rows(q, (pf, pt))}
    stock = {}
    if by == "product":
        stock = {r["id"]: r for r in rows("SELECT id, sku, stock_qty FROM products")}
    for r in cur:
        p = prev.get(r["k"])
        r["prev_qty"] = p["qty"] if p else 0
        r["growth_pct"] = r2((r["qty"] - r["prev_qty"]) / r["prev_qty"] * 100) if r["prev_qty"] else None
        r["margin"] = r2(r["amount"] - (r["cogs"] or 0))
        if by == "product":
            st = stock.get(r["k"]) or {}
            r["sku"] = st.get("sku")
            r["stock"] = st.get("stock_qty", 0)
            daily = r["qty"] / span
            r["days_cover"] = round(r["stock"] / daily) if daily > 0 else None
    return jsonify(dict(rows=cur, **{"from": f, "to": to, "prev_from": pf, "prev_to": pt}))


@bp.get("/api/analysis/monthly")
@auth("analysis")
def monthly():
    months = int(request.args.get("months") or 12)
    t = dt.date.today()
    start = dt.date(t.year, t.month, 1)
    for _ in range(months - 1):
        start = (start - dt.timedelta(days=1)).replace(day=1)
    ly = start.replace(year=start.year - 1).isoformat()
    data = {r["ym"]: r for r in rows("""SELECT substr(date,1,7) AS ym, COUNT(*) AS invoices, SUM(total) AS total,
                                               SUM(dpp) AS net FROM sales WHERE status='POSTED' AND date>=?
                                        GROUP BY substr(date,1,7)""", (ly,))}
    pairs = {r["ym"]: r for r in rows("""SELECT substr(s.date,1,7) AS ym, SUM(i.qty) AS pairs, SUM(i.qty*i.cost) AS cogs
                                         FROM sale_items i JOIN sales s ON s.id=i.sale_id
                                         WHERE s.status='POSTED' AND s.date>=? GROUP BY substr(s.date,1,7)""", (ly,))}
    out = []
    d = start
    while d <= t:
        ym = d.strftime("%Y-%m")
        ly_ym = f"{d.year - 1}-{d.month:02d}"
        r = data.get(ym) or {}
        p = pairs.get(ym) or {}
        last = (data.get(ly_ym) or {}).get("total")
        out.append(dict(month=ym, invoices=r.get("invoices", 0), total=r2(r.get("total")), pairs=p.get("pairs", 0),
                        gross_profit=r2((r.get("net") or 0) - (p.get("cogs") or 0)),
                        last_year=r2(last) if last else None,
                        yoy_pct=r2(((r.get("total") or 0) - last) / last * 100) if last else None))
        d = (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    by_cat = rows("""SELECT COALESCE(c.name,'(none)') AS category, SUM(i.qty) AS pairs, SUM(i.amount) AS amount
                     FROM sale_items i JOIN sales s ON s.id=i.sale_id JOIN products p ON p.id=i.product_id
                     LEFT JOIN categories c ON c.id=p.category_id WHERE s.status='POSTED' AND s.date>=?
                     GROUP BY COALESCE(c.name,'(none)') ORDER BY amount DESC""", (start.isoformat(),))
    filled = [m for m in out if m["total"]]
    return jsonify(dict(months=out, by_category=by_cat,
                        best=max(filled, key=lambda m: m["total"])["month"] if filled else None,
                        worst=min(filled, key=lambda m: m["total"])["month"] if filled else None))


def _last_supplier():
    out = {}
    for r in rows("""SELECT i.product_id, s.name AS supplier, x.date, i.unit_cost FROM purchase_items i
                     JOIN purchases x ON x.id=i.purchase_id JOIN suppliers s ON s.id=x.supplier_id
                     WHERE x.status='POSTED' ORDER BY x.date, x.id"""):
        out[r["product_id"]] = r
    return out


@bp.get("/api/analysis/reorder")
@auth("analysis")
def reorder():
    a = request.args
    days = int(a.get("days") or 60)
    lead = int(a.get("lead") or 14)
    cover = int(a.get("cover") or 30)
    since = (dt.date.today() - dt.timedelta(days=days - 1)).isoformat()
    sold = {r["product_id"]: r["qty"] for r in rows("""SELECT i.product_id, SUM(i.qty) AS qty FROM sale_items i
                                                       JOIN sales s ON s.id=i.sale_id WHERE s.status='POSTED' AND s.date>=?
                                                       GROUP BY i.product_id""", (since,))}
    sup = _last_supplier()
    groups = {}
    for p in rows("SELECT id, sku, name, stock_qty, pack_qty, avg_cost FROM products WHERE active=1"):
        q = sold.get(p["id"], 0)
        if q <= 0:
            continue
        rate = q / days
        left = p["stock_qty"] / rate if rate > 0 else None
        status = ("OUT" if p["stock_qty"] <= 0 else "CRITICAL" if left < lead else "ORDER" if left < lead + cover else "OK")
        if status == "OK" and a.get("all") != "1":
            continue
        suggest = _round_pack(rate * (lead + cover) - p["stock_qty"], p["pack_qty"])
        s = sup.get(p["id"]) or {}
        gname = s.get("supplier") or "(no purchase yet)"
        gr = groups.setdefault(gname, dict(supplier=gname, items=[], est_cost=0))
        gr["items"].append(dict(product_id=p["id"], sku=p["sku"], name=p["name"], stock=p["stock_qty"], sold=q,
                                per_day=r2(rate), days_left=round(left) if left is not None else None, status=status,
                                suggest=suggest, pack_qty=p["pack_qty"], last_buy_date=s.get("date"),
                                unit_cost=r2(s.get("unit_cost") or p["avg_cost"])))
        gr["est_cost"] = r2(gr["est_cost"] + suggest * (s.get("unit_cost") or p["avg_cost"] or 0))
    order = {"OUT": 0, "CRITICAL": 1, "ORDER": 2, "OK": 3}
    data = sorted(groups.values(), key=lambda g: g["supplier"])
    for gr in data:
        gr["items"].sort(key=lambda x: (order[x["status"]], -(x["per_day"] or 0)))
    return jsonify(dict(groups=data, days=days, lead=lead, cover=cover))


def _available_since(moves):
    """Date the stock balance last rose from <= 0 to > 0 (stock is only judged while it is available)."""
    bal, since = 0, None
    for m in moves:
        nb = bal + m["qty_in"] - m["qty_out"]
        if bal <= 0 < nb:
            since = m["date"]
        bal = nb
    return since


@bp.get("/api/analysis/slow")
@auth("analysis")
def slow():
    a = request.args
    days = int(a.get("days") or 90)
    t = dt.date.today()
    window = (t - dt.timedelta(days=days)).isoformat()
    moves = {}
    for m in rows("SELECT product_id, date, qty_in, qty_out FROM stock_moves ORDER BY date, id"):
        moves.setdefault(m["product_id"], []).append(m)
    last_buy = {r["product_id"]: r["d"] for r in rows("""SELECT i.product_id, MAX(x.date) AS d FROM purchase_items i
                    JOIN purchases x ON x.id=i.purchase_id WHERE x.status='POSTED' GROUP BY i.product_id""")}
    sales = {}
    for r in rows("""SELECT i.product_id, s.date, i.qty FROM sale_items i JOIN sales s ON s.id=i.sale_id
                     WHERE s.status='POSTED'"""):
        sales.setdefault(r["product_id"], []).append(r)
    out = []
    for p in rows("""SELECT p.id, p.sku, p.name, p.brand, p.stock_qty, p.avg_cost, c.name AS category FROM products p
                     LEFT JOIN categories c ON c.id=p.category_id WHERE p.active=1 AND p.stock_qty>0"""):
        since = _available_since(moves.get(p["id"], [])) or window
        avail_days = (t - _d(since)).days
        lb = last_buy.get(p["id"])
        if lb and (t - _d(lb)).days <= FRESH_DAYS and a.get("show_new") != "1":
            continue
        start = max(window, since)
        span = max((t - _d(start)).days, 30)
        sold = sum(s["qty"] for s in sales.get(p["id"], []) if s["date"] >= start)
        last_sale = max((s["date"] for s in sales.get(p["id"], [])), default=None)
        if sold <= 0:
            status = "DEAD" if avail_days >= days else "NEW"
        else:
            cover = p["stock_qty"] / (sold / span)
            status = "SLOW" if cover > 180 else None
        if not status or (status == "NEW" and a.get("show_new") != "1"):
            continue
        out.append(dict(product_id=p["id"], sku=p["sku"], name=p["name"], brand=p["brand"], category=p["category"],
                        stock=p["stock_qty"], value=r2(p["stock_qty"] * p["avg_cost"]), available_since=since,
                        sold=sold, last_sale=last_sale, last_buy=lb, status=status,
                        days_cover=round(p["stock_qty"] / (sold / span)) if sold else None))
    out.sort(key=lambda x: (x["status"] != "DEAD", -(x.get("value") or 0)))
    return jsonify(dict(rows=out, days=days, value=r2(sum(x["value"] for x in out))))
