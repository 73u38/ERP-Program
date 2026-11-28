"""Fictional demo data: a footwear wholesaler with ~13 months of purchases, sales, payments, expenses and returns.

Everything here is invented — company, people, shops, brands and figures. The generator is deterministic
(fixed random seed) but relative to today's date, so the dashboard always shows recent activity.

    python demo_data.py            # (re)creates data/erp.db with demo data
"""
import datetime as dt
import os
import random
import sys

from flask import Flask, g

DAYS = 400
OTP_DEMO_SECRET = "JBSWY3DPEHPK3PXP"   # supervisor's demo authenticator secret (documented in README)

SALESMEN = [("01", "Adam Putra", "South Sulawesi", 1.5), ("02", "Maya Sari", "Maluku & Papua", 1.5),
            ("03", "Tono Saputra", "Nusa Tenggara", 1.0), ("04", "Lina Kurnia", "North & Central Sulawesi", 1.0)]
CITIES = {"01": ["Makassar", "Parepare", "Bone", "Palopo"], "02": ["Ambon", "Ternate", "Sorong", "Jayapura"],
          "03": ["Kupang", "Mataram", "Bima", "Maumere"], "04": ["Manado", "Palu", "Gorontalo", "Kendari"]}
SHOP_WORDS = ["Bahagia", "Sentosa", "Harapan", "Cahaya", "Bintang", "Mekar", "Lestari", "Abadi", "Sejahtera", "Pelangi",
              "Mentari", "Samudra", "Bunga", "Matahari", "Rejeki", "Sumber", "Timur", "Indah", "Murni", "Damai"]
SHOP_SUFFIX = ["Shoes", "Footwear", "Fashion", "Store", "Collection", "Kids", "Mart"]
SUPPLIERS = [("S00101", "Bluebird Shoe Factory", "Surabaya", "Stridex", 45),
             ("S00102", "Kidstep Manufacturing", "Sidoarjo", "Kidstep", 30),
             ("S00103", "Summit Sports Footwear", "Tangerang", "Summit", 60),
             ("S00104", "Coral Sandal Works", "Surabaya", "Coralwalk", 30),
             ("S00105", "Rainbow Rubber Industries", "Gresik", "Breezy", 14)]
# brand, category, models, colors, sizes, pairs per box, purchase price range per pair
CATALOG = [
    ("Stridex", "Fashion Shoes", ["Metro Loafer", "City Oxford", "Venice Flat", "Sienna Wedge", "Urban Slip-On"],
     ["Black", "Brown", "Beige", "Navy"], ["36-40", "39-43"], 12, (85000, 140000)),
    ("Kidstep", "School Shoes", ["Scholar", "Campus Lace", "Junior Velcro", "Prime School"],
     ["Black", "White"], ["28-32", "33-37", "38-42"], 12, (55000, 90000)),
    ("Summit", "Sports Shoes", ["Runner 21", "Court Pro", "Trail X", "Flex Gym"],
     ["Black", "White", "Grey", "Red"], ["39-43"], 12, (120000, 190000)),
    ("Coralwalk", "Sandals", ["Beach Strap", "Comfy Slide", "Lagoon", "Sandy Cross"],
     ["Black", "Brown", "Pink", "Navy"], ["36-40", "39-43"], 20, (35000, 60000)),
    ("Breezy", "Slippers", ["Home Flip", "Cloud Slipper", "Rainbow Flip"],
     ["Blue", "Pink", "Grey", "Green"], ["36-40", "39-43"], 20, (12000, 25000)),
]
EXPENSES = [("6-1100", "Warehouse rent", 18_000_000, 1), ("6-1000", "Staff salaries", 42_000_000, 25),
            ("6-1200", "Electricity & water", 3_200_000, 5), ("6-1400", "Telephone & internet", 1_100_000, 6),
            ("6-1300", "Freight to customers", 6_500_000, 15), ("6-1500", "Office supplies", 900_000, 10)]
PROSPECTS = [("Toko Fajar Footwear", "Sorong", "+62 951 000 101"), ("Kios Rina Sandals", "Bima", "+62 374 000 102"),
             ("Toko Anugerah Kids", "Palu", "+62 451 000 103"), ("Lucky Step Store", "Kendari", "+62 401 000 104"),
             ("Toko Pantai Indah", "Maumere", "+62 382 000 105"), ("Ceria Shoes Corner", "Ternate", "+62 921 000 106")]


def _r500(x):
    return int(round(x / 500.0) * 500)


def load(path=None):
    """Fill the (fresh) database with demo data."""
    import core
    from core import connect, hash_password
    app = Flask("demo")
    with app.app_context():
        _load(core, app)
    con = connect(path)
    con.execute("UPDATE users SET otp_secret=? WHERE username='supervisor'", (OTP_DEMO_SECRET,))
    sid = con.execute("SELECT id FROM salesmen WHERE code='01'").fetchone()[0]
    con.execute("""INSERT OR IGNORE INTO users(username,fullname,password_hash,role,salesman_id,daily_sales_limit)
                   VALUES('sales01','Adam Putra (salesman)',?,'salesman',?,150000000)""", (hash_password("sales123"), sid))
    con.commit()
    con.close()


def _load(core, app):
    import api_calls
    import api_returns
    import api_trans
    from core import execute, row, rows, scalar, post_journal, acc, gen_barcode, gen_sku, commit, ApiError
    rnd = random.Random(20261128)
    g.user = dict(row("SELECT * FROM users WHERE username='admin'"), salesman_id=None)
    today = dt.date.today()
    start = today - dt.timedelta(days=DAYS)
    execute("UPDATE settings SET value='1' WHERE key='allow_negative_stock'")   # temporarily, opening stock arrives day 0

    # --- master data
    smen = {}
    for code, name, area, com in SALESMEN:
        smen[code] = execute("INSERT INTO salesmen(code,name,phone,area,commission) VALUES(?,?,?,?,?)",
                             (code, name, f"+62 812 0000 00{code}", area, com)).lastrowid
    sup_ids = {}
    for code, name, city, brand, term in SUPPLIERS:
        sup_ids[brand] = execute("""INSERT INTO suppliers(code,name,city,phone,term_days,brand,address)
                                    VALUES(?,?,?,?,?,?,?)""", (code, name, city, "+62 31 000 0" + code[-3:], term, brand,
                                                               f"Industrial Estate Block {code[-1]}")).lastrowid
    cats = {r["name"]: r["id"] for r in rows("SELECT id, name FROM categories")}
    products = []
    for brand, cat, models, colors, sizes, pack, (lo, hi) in CATALOG:
        for m in models:
            base = rnd.randrange(lo, hi, 500)
            for color in rnd.sample(colors, 2 if len(colors) <= 2 else rnd.choice([2, 3])):
                for size in sizes:
                    buy = _r500(base * (0.92 if size.startswith(("28", "33")) else 1.0))
                    sell = _r500(buy * rnd.uniform(1.32, 1.45))
                    pid = execute("""INSERT INTO products(sku,barcode,name,category_id,brand,color,size,pack_qty,price_buy,
                                                          price_sell,min_price,min_stock) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                                  (gen_sku(cats[cat]), gen_barcode(), f"{brand} {m} {color} {size}", cats[cat], brand,
                                   color, size, pack, buy, sell, _r500(buy * 1.08), pack * 2)).lastrowid
                    products.append(dict(id=pid, brand=brand, cat=cat, pack=pack, buy=buy, sell=sell,
                                         pop=rnd.uniform(0.3, 1.6) if m != "Sienna Wedge" else 0.05))
    # one model that simply does not sell (shows up as dead stock in Analysis)
    customers = []
    used = set()
    for code, *_ in SALESMEN:
        for k in range(11):
            while True:
                name = f"Toko {rnd.choice(SHOP_WORDS)} {rnd.choice(SHOP_SUFFIX)}"
                if name not in used:
                    used.add(name)
                    break
            city = rnd.choice(CITIES[code])
            big = rnd.random() < 0.25
            ccode = f"C{core.next_seq('CUSTOMER') + 1000:05d}"
            cid = execute("""INSERT INTO customers(code,name,address,city,phone,term_days,credit_limit,disc1,disc2,salesman_id)
                             VALUES(?,?,?,?,?,?,?,?,?,?)""",
                          (ccode, name, f"Jl. Pasar Baru No. {rnd.randint(1, 99)}", city,
                           f"+62 8{rnd.randint(11, 59)} {rnd.randint(1000, 9999)} {rnd.randint(1000, 9999)}"
                           if rnd.random() < 0.8 else None, rnd.choice([30, 45, 60]),
                           0 if big else rnd.choice([0, 75_000_000, 150_000_000]), rnd.choice([0, 5, 10]),
                           rnd.choice([0, 0, 2.5]), smen[code])).lastrowid
            customers.append(dict(id=cid, weight=rnd.uniform(2.5, 5) if big else rnd.uniform(0.4, 1.6),
                                  slow_payer=rnd.random() < 0.15, dormant=rnd.random() < 0.08, code=code))
    general = scalar("SELECT id FROM customers WHERE code='GENERAL'")
    for name, city, phone in PROSPECTS:
        execute("INSERT INTO prospects(name,city,phone,note,created_at) VALUES(?,?,?,?,?)",
                (name, city, phone, "Found on a maps app", core.now_str()))

    books = {r["code"]: r for r in rows("SELECT * FROM cash_books")}
    d0 = start.isoformat()
    post_journal(d0, "OPENING", None, "OB/" + d0[2:4] + d0[5:7], "Opening balances",
                 [(books["BANK1"]["account_id"], 2_500_000_000, 0), (books["CASH"]["account_id"], 40_000_000, 0),
                  (books["PETTY"]["account_id"], 5_000_000, 0), (acc("OPENING_EQUITY"), 0, 2_545_000_000)])

    by_brand = {}
    for p in products:
        by_brand.setdefault(p["brand"], []).append(p)
    open_sales, open_buys = [], []

    def purchase(day, brand, items_n, boxes):
        lines = []
        for p in rnd.sample(by_brand[brand], min(items_n, len(by_brand[brand]))):
            lines.append(dict(product_id=p["id"], qty=rnd.randint(*boxes), uom="BOX", price=p["buy"] * p["pack"],
                              disc1=rnd.choice([0, 5, 10]), disc2=rnd.choice([0, 0, 2])))
        cash = rnd.random() < 0.15
        res = api_trans.doc_create("purchases", dict(
            date=day, partner_id=sup_ids[brand], payment_type="CASH" if cash else "CREDIT",
            cash_book_id=books["BANK1"]["id"] if cash else None, supplier_inv_no=f"INV-{rnd.randint(10000, 99999)}",
            items=lines, cash_disc=_r500(rnd.choice([0, 0, 0, 150000, 250000]))), trusted=True)
        if not cash:
            open_buys.append(res["id"])

    # --- day by day
    for n in range(DAYS + 1):
        day = start + dt.timedelta(days=n)
        ds = day.isoformat()
        if n == 0:   # opening stock: every product
            for brand in by_brand:
                purchase(ds, brand, 99, (3, 6))
            execute("UPDATE settings SET value='0' WHERE key='allow_negative_stock'")
            continue
        if day.weekday() == 6:   # closed on Sundays
            continue
        # restock: products running low are bought again from their supplier
        if day.weekday() in (0, 3):
            for brand, plist in by_brand.items():
                low = [p for p in plist if scalar("SELECT stock_qty FROM products WHERE id=?", (p["id"],)) < p["pack"] * 2
                       and p["pop"] > 0.2]
                if len(low) >= 3:
                    lines = [dict(product_id=p["id"], qty=rnd.randint(2, 5), uom="BOX", price=p["buy"] * p["pack"],
                                  disc1=5) for p in low[:12]]
                    res = api_trans.doc_create("purchases", dict(date=ds, partner_id=sup_ids[brand], payment_type="CREDIT",
                                                                 items=lines), trusted=True)
                    open_buys.append(res["id"])
        # seasons: back to school (Jun-Jul), year-end (Dec), quieter Jan-Feb
        season = {1: 0.8, 2: 0.8, 6: 1.25, 7: 1.3, 12: 1.35}.get(day.month, 1.0)
        n_inv = max(1, int(rnd.gauss(8, 2) * season))
        for _ in range(n_inv):
            walk_in = rnd.random() < 0.12
            cust = None if walk_in else rnd.choices(customers, weights=[c["weight"] * (0.05 if c["dormant"] and n > 60 else 1)
                                                                         for c in customers])[0]
            lines = []
            for p in rnd.choices(products, weights=[p["pop"] * (3.5 if p["cat"] == "School Shoes" and day.month in (6, 7)
                                                                else 1) for p in products], k=rnd.randint(2, 6)):
                if any(l["product_id"] == p["id"] for l in lines):
                    continue
                stock = scalar("SELECT stock_qty FROM products WHERE id=?", (p["id"],))
                step = 5 if p["pack"] == 20 else 6
                if walk_in:
                    qty, uom, price = rnd.randint(1, 3), "PR", p["sell"]
                elif rnd.random() < 0.3 and stock >= p["pack"]:
                    qty, uom, price = 1, "BOX", p["sell"] * p["pack"]
                else:
                    qty, uom, price = step * rnd.randint(1, 4), "PR", p["sell"]
                pairs = qty * (p["pack"] if uom == "BOX" else 1)
                if pairs > stock:
                    continue
                d1 = 0 if walk_in else scalar("SELECT disc1 FROM customers WHERE id=?", (cust["id"],))
                d2 = 0 if walk_in else scalar("SELECT disc2 FROM customers WHERE id=?", (cust["id"],))
                lines.append(dict(product_id=p["id"], qty=qty, uom=uom, price=price, disc1=d1, disc2=d2))
            if not lines:
                continue
            credit = not walk_in and rnd.random() < 0.72
            b = dict(date=ds, partner_id=general if walk_in else cust["id"], payment_type="CREDIT" if credit else "CASH",
                     items=lines, cash_disc_pct=2 if (not credit and not walk_in and rnd.random() < 0.2) else 0)
            if not walk_in:
                b["salesman_id"] = smen[cust["code"]]
            try:
                res = api_trans.doc_create("sales", b, trusted=True)
            except ApiError:
                continue
            if credit:
                open_sales.append((res["id"], cust))
        # customer payments: most pay around the due date, slow payers late (or not yet)
        for sid, cust in list(open_sales):
            s = row("SELECT * FROM sales WHERE id=?", (sid,))
            late = (day - dt.date.fromisoformat(s["due_date"])).days
            if late >= (rnd.randint(25, 70) if cust["slow_payer"] else rnd.randint(-10, 12)):
                if cust["slow_payer"] and rnd.random() < 0.5:
                    continue
                api_trans.settlement_create(dict(kind="AR", date=ds, partner_id=s["customer_id"],
                                                 cash_book_id=books["BANK1" if rnd.random() < 0.7 else "CASH"]["id"],
                                                 reference=f"TRF-{rnd.randint(100000, 999999)}",
                                                 lines=[dict(doc_id=sid, amount=s["total"] - s["paid"])]))
                open_sales.remove((sid, cust))
        # supplier payments on the due date
        for pid in list(open_buys):
            p = row("SELECT * FROM purchases WHERE id=?", (pid,))
            if p["due_date"] <= ds:
                api_trans.settlement_create(dict(kind="AP", date=ds, partner_id=p["supplier_id"],
                                                 cash_book_id=books["BANK1"]["id"],
                                                 lines=[dict(doc_id=pid, amount=p["total"] - p["paid"])]))
                open_buys.remove(pid)
        # monthly expenses & weekly cash deposit to the bank
        for code, desc, amt, dom in EXPENSES:
            if day.day == dom:
                api_trans.cash_create(dict(kind="OUT", date=ds, cash_book_id=books["BANK1"]["id"],
                                           counter_account_id=scalar("SELECT id FROM accounts WHERE code=?", (code,)),
                                           amount=_r500(amt * rnd.uniform(0.9, 1.1)), description=desc))
        if day.weekday() == 5:
            bal = scalar("""SELECT COALESCE(SUM(l.debit-l.credit),0) FROM journal_lines l JOIN journals j ON j.id=l.journal_id
                            WHERE j.status='POSTED' AND l.account_id=?""", (books["CASH"]["account_id"],))
            if bal > 30_000_000:
                api_trans.cash_create(dict(kind="TRANSFER", date=ds, cash_book_id=books["CASH"]["id"],
                                           to_cash_book_id=books["BANK1"]["id"], amount=_r500(bal - 20_000_000),
                                           description="Cash deposit to bank"))
        if day.weekday() == 2:
            api_trans.cash_create(dict(kind="OUT", date=ds, cash_book_id=books["PETTY"]["id"],
                                       counter_account_id=scalar("SELECT id FROM accounts WHERE code='6-1900'"),
                                       amount=_r500(rnd.uniform(150000, 600000)), description="Petty cash: meals & parking"))
            if day.day <= 7:
                api_trans.cash_create(dict(kind="TRANSFER", date=ds, cash_book_id=books["CASH"]["id"],
                                           to_cash_book_id=books["PETTY"]["id"], amount=2_000_000,
                                           description="Top up petty cash"))

    # --- a few returns
    recent = rows("""SELECT id, customer_id FROM sales WHERE status='POSTED' AND payment_type='CREDIT' AND date>=?
                     ORDER BY id""", ((today - dt.timedelta(days=45)).isoformat(),))
    for s in rnd.sample(recent, min(4, len(recent))):
        items = rows("SELECT * FROM sale_items WHERE sale_id=?", (s["id"],))
        it = items[0]
        fac = row("SELECT subtotal, cash_disc FROM sales WHERE id=?", (s["id"],))
        price = it["net_price"] * ((fac["subtotal"] - fac["cash_disc"]) / fac["subtotal"])
        r = api_returns.return_create(dict(kind="SALES", partner_id=s["customer_id"], source_id=s["id"],
                                           date=(today - dt.timedelta(days=rnd.randint(1, 10))).isoformat(),
                                           note="Defective sole / wrong size",
                                           items=[dict(product_id=it["product_id"], qty=min(it["qty"], 6),
                                                       price=round(price, 2), source_item_id=it["id"])]))
        open_doc = row("""SELECT id, total-paid AS bal FROM sales WHERE customer_id=? AND status='POSTED'
                          AND payment_type='CREDIT' AND total-paid>? ORDER BY date LIMIT 1""", (s["customer_id"], r["total"]))
        if open_doc and rnd.random() < 0.75:
            api_returns.return_settle(r["id"], dict(date=today.isoformat(),
                                                    allocs=[dict(kind="NOTE", doc_id=open_doc["id"], amount=r["total"])]))

    # --- stock opname of slippers last month (small differences)
    last_month = (today.replace(day=1) - dt.timedelta(days=3)).isoformat()
    no = core.next_no("SO", last_month)
    oid = execute("INSERT INTO stock_opnames(no,date,category_id,note,user_id) VALUES(?,?,?,?,?)",
                  (no, last_month, cats["Slippers"], "Monthly count — slippers", g.user["id"])).lastrowid
    for p in rows("SELECT id, stock_qty, avg_cost FROM products WHERE category_id=?", (cats["Slippers"],)):
        diff = rnd.choice([0, 0, 0, -1, -2, 1])
        execute("""INSERT INTO stock_opname_lines(opname_id,product_id,system_qty,counted_qty,unit_cost)
                   VALUES(?,?,?,?,?)""", (oid, p["id"], p["stock_qty"], max(0, p["stock_qty"] + diff), p["avg_cost"]))
    api_trans.opname_apply(oid)

    # --- call tasks for the last few days, with results
    results = ["ORDER", "PROMISED", "CALL_AGAIN", "NO_ANSWER", "NOT_INTERESTED"]
    for back in range(5, 0, -1):
        d = (today - dt.timedelta(days=back))
        if d.weekday() == 6:
            continue
        api_calls.generate(d.isoformat())
        for t in rows("SELECT id FROM call_tasks WHERE date=? AND status='OPEN'", (d.isoformat(),)):
            res = rnd.choices(results, weights=[3, 2, 2, 3, 1])[0]
            execute("UPDATE call_tasks SET status='DONE', result=?, note=?, done_at=?, done_by=? WHERE id=?",
                    (res, "Demo call", d.isoformat() + " 10:00:00", g.user["id"], t["id"]))
    execute("DELETE FROM audit_log")   # start the activity log clean
    commit()


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from core import DB_PATH
    if os.path.exists(DB_PATH) and "--force" not in sys.argv:
        sys.exit(f"{DB_PATH} already exists — delete it or pass --force")
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(DB_PATH + ext):
            os.remove(DB_PATH + ext)
    from db_init import init_db
    init_db(demo=True)
    print("Demo database created:", DB_PATH)
