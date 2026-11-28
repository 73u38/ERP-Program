"""Main business flow: purchase -> POS sale (3-tier discounts, boxes, warnings, OTP cash discount) -> payments ->
cash -> stock opname -> reports balance -> void -> edit -> closed period -> backup."""
import datetime as dt

from helpers import Api, done, make_client, ok, otp_now
from core import connect

TODAY = dt.date.today().isoformat()


def main():
    c = make_client()
    admin = Api(c, "admin", "admin123")
    me = admin.get("/api/me")
    assert "*" in me["perms"]
    ok("admin logs in, has every permission")
    Api(c).post("/api/login", dict(username="admin", password="wrong"), status=401)
    ok("wrong password rejected")

    # ---------- master data
    cat = [x for x in admin.get("/api/categories") if x["code"] == "FS"][0]
    sup = admin.post("/api/suppliers", dict(name="Test Shoe Factory", term_days=30))
    sm = admin.post("/api/salesmen", dict(code="01", name="Test Salesman", commission=1))
    cust = admin.post("/api/customers", dict(name="Toko Test", city="Makassar", term_days=30, disc1=10, disc2=5,
                                             salesman_id=sm["id"]))
    p = admin.post("/api/products", dict(name="Test Loafer Black 39-43", category_id=cat["id"], pack_qty=12,
                                         price_sell=150000))
    assert p["sku"].startswith("FS-") and len(p["barcode"]) == 13
    ok(f"product created with auto SKU {p['sku']} and EAN-13 {p['barcode']}")
    assert admin.get(f"/api/products/lookup?code={p['barcode']}")["id"] == p["id"]
    ok("barcode lookup")

    # ---------- purchase: 2 boxes x 12 pairs at 1,200,000 per box, 10% discount
    pur = admin.post("/api/purchases", dict(date=TODAY, partner_id=sup["id"], payment_type="CREDIT",
                                            items=[dict(product_id=p["id"], qty=2, uom="BOX", price=1200000, disc1=10)]))
    prod = admin.get(f"/api/products/{p['id']}")
    assert prod["stock_qty"] == 24 and abs(prod["avg_cost"] - 90000) < 0.01, prod
    ok("purchase per BOX: stock 24 pairs, average cost 90,000/pair")
    doc = admin.get(f"/api/purchases/{pur['id']}")
    assert doc["total"] == 2160000 and doc["items"][0]["uom"] == "BOX" and doc["items"][0]["qty"] == 24
    ok("purchase invoice total 2,160,000, line stored as pairs + typed unit")

    # ---------- POS sale with 3-tier discounts
    nx = admin.get(f"/api/sales/next-no?date={TODAY}&customer_id={cust['id']}")
    sale = admin.post("/api/sales", dict(date=TODAY, partner_id=cust["id"], payment_type="CREDIT",
                                         items=[dict(product_id=p["id"], qty=12, price=150000, disc1=10, disc2=5, disc3=0)]))
    yymm = TODAY[2:4] + TODAY[5:7]
    assert sale["no"] == nx["no"] == f"SI/01/{yymm}/0001", (sale, nx)
    assert sale["total"] == round(12 * 150000 * 0.9 * 0.95, 2) and not sale["warnings"]
    ok(f"sale {sale['no']} — salesman code in number, preview matched, net = price x 0.90 x 0.95")
    assert admin.get(f"/api/products/{p['id']}")["stock_qty"] == 12
    ok("stock reduced to 12")

    # warnings: 7 pairs is not a multiple of 6, and 80,000 is below cost
    w = admin.post("/api/sales", dict(date=TODAY, partner_id=cust["id"], payment_type="CREDIT",
                                      items=[dict(product_id=p["id"], qty=7, price=80000)]))
    assert len(w["warnings"]) == 2 and "multiple of 6" in w["warnings"][0] and "below cost" in w["warnings"][1], w
    ok("quantity-multiple & below-cost warnings returned, invoice still saved")
    admin.post(f"/api/sales/{w['id']}/void", dict(reason="test"))
    assert admin.get(f"/api/products/{p['id']}")["stock_qty"] == 12
    ok("void returns the stock")
    admin.post(f"/api/sales/{w['id']}/void", dict(reason="again"), status=400)
    admin.post("/api/sales", dict(partner_id=cust["id"], items=[dict(product_id=p["id"], qty=99, price=1)]), status=400)
    ok("double void and over-selling rejected")

    # ---------- cash discount needs a supervisor OTP
    item = [dict(product_id=p["id"], qty=6, price=150000)]
    admin.post("/api/sales", dict(partner_id=cust["id"], payment_type="CASH", cash_disc_pct=5, items=item), status=400)
    con = connect()
    secret = "JBSWY3DPEHPK3PXP"
    con.execute("UPDATE users SET otp_secret=?, otp_last_counter=0 WHERE username='supervisor'", (secret,))
    con.commit()
    con.close()
    cashier = Api(c, "cashier", "cashier123")
    cashier.post("/api/otp/authorize", dict(approver="supervisor", code="000000", max_pct=5), status=400)
    tok = cashier.post("/api/otp/authorize", dict(approver="supervisor", code=otp_now(secret), max_pct=5))["token"]
    cashier.post("/api/otp/authorize", dict(approver="supervisor", code=otp_now(secret), max_pct=5), status=400)
    ok("OTP: wrong code and replayed code rejected")
    s2 = cashier.post("/api/sales", dict(partner_id=cust["id"], payment_type="CASH", cash_disc_pct=5, auth_token=tok,
                                         items=item))
    cashier.post("/api/sales", dict(partner_id=cust["id"], payment_type="CASH", cash_disc_pct=5, auth_token=tok,
                                    items=item), status=400)
    assert s2["total"] == 855000
    ok("cash discount authorised once by OTP token; token cannot be reused")
    cashier.post(f"/api/sales/{s2['id']}/void", dict(reason="x"), status=403)
    prods = cashier.get("/api/products")["rows"]
    assert "avg_cost" not in prods[0] and "price_buy" not in prods[0]
    ok("cashier cannot void and does not see cost prices")

    # ---------- receipts, cash, aging
    books = {b["code"]: b for b in admin.get("/api/cashbooks")}
    od = admin.get(f"/api/open-docs?kind=AR&partner_id={cust['id']}")
    assert len(od) == 1 and od[0]["no"] == sale["no"]
    admin.post("/api/settlements", dict(kind="AR", partner_id=cust["id"], cash_book_id=books["BANK1"]["id"],
                                        lines=[dict(doc_id=sale["id"], amount=od[0]["balance"] + 1)]), status=400)
    rc = admin.post("/api/settlements", dict(kind="AR", partner_id=cust["id"], cash_book_id=books["BANK1"]["id"],
                                             lines=[dict(doc_id=sale["id"], amount=500000)]))
    assert rc["no"].startswith("RC/")
    aging = admin.get("/api/reports/aging?kind=AR")
    assert aging["totals"]["total"] == round(sale["total"] - 500000, 2)
    ok("partial customer receipt; aging shows the remaining balance")
    due = admin.get("/api/reports/due?kind=AR")
    assert due["partners"][0]["docs"][0]["no"] == sale["no"] and "Due in" in due["partners"][0]["docs"][0]["status"]
    ok("due report groups invoices per customer")
    admin.post(f"/api/sales/{sale['id']}/void", dict(reason="paid"), status=400)
    ok("invoice with a payment cannot be voided")
    exp = [a for a in admin.get("/api/accounts") if a["code"] == "6-1100"][0]
    admin.post("/api/cash", dict(kind="OUT", cash_book_id=books["CASH"]["id"], counter_account_id=exp["id"],
                                 amount=100000, description="Rent"))
    cs = {x["code"]: x for x in admin.get("/api/reports/cash-summary")}
    assert cs["CASH"]["closing"] == 855000 - 100000 and cs["BANK1"]["closing"] == 500000
    ok("cash summary: POS cash sale in main cash, receipt in bank, expense out")
    ap = admin.post("/api/settlements", dict(kind="AP", partner_id=sup["id"], cash_book_id=books["BANK1"]["id"],
                                             lines=[dict(doc_id=pur["id"], amount=160000)]))
    assert ap["no"].startswith("PY/")
    ok("supplier payment")

    # ---------- stock opname
    op = admin.post("/api/opnames", dict(category_id=cat["id"]))
    lines = admin.get(f"/api/opnames/{op['id']}")["lines"]
    admin.put(f"/api/opnames/{op['id']}", dict(lines=[dict(id=lines[0]["id"], counted_qty=4)]))
    res = admin.post(f"/api/opnames/{op['id']}/post")
    assert admin.get(f"/api/products/{p['id']}")["stock_qty"] == 4 and res["loss"] == 2 * 90000
    ok("stock opname: counted 4 of 6 -> stock 4, loss 180,000 posted")

    # ---------- books balance
    tb = admin.get("/api/reports/trial-balance")
    assert abs(tb["debit"] - tb["credit"]) < 0.01
    bs = admin.get("/api/reports/bs")
    assert bs["balanced"], bs
    pl = admin.get("/api/reports/pl")
    inv = [a for a in bs["assets"] if a["system_key"] == "INVENTORY"][0]
    assert abs(inv["balance"] - 4 * 90000) < 0.01
    ok(f"trial balance & balance sheet balance; inventory = stock x cost; net profit {pl['net_profit']:,.0f}")
    sr = admin.get("/api/reports/sales?group=salesman")
    assert sr["rows"][0]["commission"] > 0
    ok("sales report per salesman with commission")
    card = admin.get(f"/api/reports/stock-card?product_id={p['id']}")
    assert card["closing"] == 4 and len(card["moves"]) >= 5
    ok("stock card")

    # ---------- edit an invoice
    s3 = admin.post("/api/sales", dict(partner_id=cust["id"], payment_type="CREDIT", items=[dict(product_id=p["id"], qty=2, price=150000)]))
    ed = admin.put(f"/api/sales/{s3['id']}", dict(partner_id=cust["id"], payment_type="CREDIT",
                                                  items=[dict(product_id=p["id"], qty=3, price=150000)]))
    assert ed["no"] == s3["no"] and ed["total"] == 450000 and admin.get(f"/api/products/{p['id']}")["stock_qty"] == 1
    assert admin.get(f"/api/sales/{s3['id']}")["edit_count"] == 1
    ok("edit invoice keeps its number, re-books stock & journal")

    # ---------- periods
    month = admin.get("/api/periods")[0]
    admin.post(f"/api/periods/{month['id']}/close")
    admin.post("/api/sales", dict(partner_id=cust["id"], items=[dict(product_id=p["id"], qty=1, price=1)]), status=400)
    admin.post(f"/api/periods/{month['id']}/open")
    ok("closed period rejects transactions, re-open works")

    # ---------- activity log & backup
    log = admin.get("/api/audit?q=" + sale["no"])
    assert any(x["action"] == "SALES_CREATE" for x in log)
    rej = admin.get("/api/audit?action=REJECTED")
    assert any("POST /api/sales" in x["action"] for x in rej)
    ok("activity log records invoices and rejected requests")
    b = admin.post("/api/backups")
    assert any(x["name"] == b["name"] for x in admin.get("/api/backups"))
    ok("manual backup")
    done("test_flow")


if __name__ == "__main__":
    main()
