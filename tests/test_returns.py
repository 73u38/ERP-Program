"""Sales & purchase returns: from an invoice or free, deposit, offset against an invoice, cash refund, void order."""
from helpers import Api, done, make_client, ok


def main():
    c = make_client()
    a = Api(c, "admin", "admin123")
    sup = a.post("/api/suppliers", dict(name="Return Supplier"))
    cust = a.post("/api/customers", dict(name="Return Shop", city="Ambon"))
    p = a.post("/api/products", dict(name="Return Sandal 36-40", pack_qty=20, price_sell=50000))
    pur = a.post("/api/purchases", dict(partner_id=sup["id"], payment_type="CREDIT",
                                        items=[dict(product_id=p["id"], qty=40, price=30000)]))
    s1 = a.post("/api/sales", dict(partner_id=cust["id"], payment_type="CREDIT", cash_disc=0,
                                   items=[dict(product_id=p["id"], qty=20, price=50000, disc1=10)]))
    s2 = a.post("/api/sales", dict(partner_id=cust["id"], payment_type="CREDIT",
                                   items=[dict(product_id=p["id"], qty=10, price=50000)]))
    books = {b["code"]: b for b in a.get("/api/cashbooks")}

    src = a.get(f"/api/returns/source/SALES/{s1['id']}")
    line = src["items"][0]
    assert line["qty_left"] == 20 and line["price"] == 45000
    ok("source invoice: returnable qty 20, value 45,000/pair (after line discount)")
    a.post("/api/returns", dict(kind="SALES", partner_id=cust["id"], source_id=s1["id"],
                                items=[dict(product_id=p["id"], qty=21, price=45000, source_item_id=line["source_item_id"])]),
           status=400)
    r = a.post("/api/returns", dict(kind="SALES", partner_id=cust["id"], source_id=s1["id"],
                                    items=[dict(product_id=p["id"], qty=5, price=45000, source_item_id=line["source_item_id"])]))
    assert r["no"].startswith("SR/") and r["total"] == 225000
    assert a.get(f"/api/products/{p['id']}")["stock_qty"] == 15
    assert a.get(f"/api/returns/source/SALES/{s1['id']}")["items"][0]["qty_left"] == 15
    ok("sales return: stock back in, cannot return more than sold")

    a.post(f"/api/returns/{r['id']}/settle", dict(allocs=[dict(kind="NOTE", doc_id=s2["id"], amount=300000)]), status=400)
    a.post(f"/api/returns/{r['id']}/settle", dict(allocs=[dict(kind="NOTE", doc_id=s2["id"], amount=200000)]))
    assert a.get(f"/api/sales/{s2['id']}")["paid"] == 200000
    a.post(f"/api/returns/{r['id']}/settle", dict(allocs=[dict(kind="CASH", cash_book_id=books["CASH"]["id"], amount=25000)]))
    rr = a.get(f"/api/returns/{r['id']}")
    assert rr["allocated"] == 225000 and len(rr["allocs"]) == 2
    ok("return settled in two steps: offset 200,000 against another invoice + 25,000 cash refund")
    a.post(f"/api/sales/{s2['id']}/void", dict(reason="x"), status=400)
    a.post(f"/api/returns/{r['id']}/void", status=400)
    ok("offset invoice cannot be voided; return with settlements cannot be voided")
    for al in rr["allocs"]:
        a.post(f"/api/returns/allocs/{al['id']}/void")
    a.post(f"/api/returns/{r['id']}/void")
    assert a.get(f"/api/sales/{s2['id']}")["paid"] == 0 and a.get(f"/api/products/{p['id']}")["stock_qty"] == 10
    ok("voiding settlements then the return restores invoice balance and stock")

    pr = a.post("/api/returns", dict(kind="PURCHASE", partner_id=sup["id"], source_id=pur["id"],
                                     items=[dict(product_id=p["id"], qty=4, price=30000,
                                                 source_item_id=a.get(f"/api/returns/source/PURCHASE/{pur['id']}")["items"][0]["source_item_id"])]))
    a.post(f"/api/returns/{pr['id']}/settle", dict(allocs=[dict(kind="NOTE", doc_id=pur["id"], amount=120000)]))
    assert a.get(f"/api/purchases/{pur['id']}")["paid"] == 120000 and a.get(f"/api/products/{p['id']}")["stock_qty"] == 6
    ok("purchase return offset against the supplier invoice")

    free = a.post("/api/returns", dict(kind="SALES", partner_id=cust["id"], items=[dict(product_id=p["id"], qty=2, price=40000)]))
    assert free["total"] == 80000
    ok("free return (without source invoice)")
    tb = a.get("/api/reports/trial-balance")
    assert abs(tb["debit"] - tb["credit"]) < 0.01 and a.get("/api/reports/bs")["balanced"]
    lst = a.get("/api/returns?kind=SALES")
    assert {x["no"] for x in lst} >= {r["no"], free["no"]}
    ok("ledger still balanced; return list")
    done("test_returns")


if __name__ == "__main__":
    main()
