"""Roles & permissions, salesman locked per user, daily sales limit, cost hiding, credit limit."""
from helpers import Api, done, make_client, ok


def main():
    c = make_client()
    a = Api(c, "admin", "admin123")
    perms = a.get("/api/permissions")
    assert any(p["key"] == "rpt_sales" for p in perms)
    a.post("/api/roles", dict(code="viewer", name="Report viewer", perms=["rpt_sales"]))
    a.post("/api/roles", dict(code="bad", name="x", perms=["nope"]), status=400)
    a.put("/api/roles/admin", dict(name="x", perms=[]), status=400)
    ok("custom role created; unknown permission and admin role edits rejected")

    s1 = a.post("/api/salesmen", dict(code="01", name="One"))
    s2 = a.post("/api/salesmen", dict(code="02", name="Two"))
    cust = a.post("/api/customers", dict(name="Shop", salesman_id=s2["id"], credit_limit=1000000))
    sup = a.post("/api/suppliers", dict(name="Sup"))
    p = a.post("/api/products", dict(name="Shoe", price_sell=100000))
    a.post("/api/purchases", dict(partner_id=sup["id"], payment_type="CASH", cash_book_id=a.get("/api/cashbooks")[0]["id"],
                                  items=[dict(product_id=p["id"], qty=60, price=60000)]))
    a.post("/api/users", dict(username="viewer1", password="secret1", role="viewer"))
    a.post("/api/users", dict(username="sales1", password="secret1", role="salesman", salesman_id=s1["id"],
                              daily_sales_limit=700000))
    v = Api(c, "viewer1", "secret1")
    v.get("/api/reports/sales")
    v.get("/api/reports/pl", status=403)
    v.get("/api/dashboard", status=403)
    v.post("/api/sales", dict(partner_id=cust["id"], items=[]), status=403)
    ok("viewer: only the sales report")
    rep = v.get("/api/reports/sales?group=product")
    assert rep["rows"] == [] or "cogs" not in rep["rows"][0]
    ok("viewer without cost_view gets no cost figures")

    s = Api(c, "sales1", "secret1")
    assert s.get("/api/me")["salesman_code"] == "01"
    x = s.post("/api/sales", dict(partner_id=cust["id"], payment_type="CREDIT", salesman_id=s2["id"],
                                  items=[dict(product_id=p["id"], qty=6, price=100000)]))
    assert "/01/" in x["no"]
    ok("user locked to salesman 01: chosen salesman / customer default ignored")
    s.post("/api/sales", dict(partner_id=cust["id"], payment_type="CREDIT",
                              items=[dict(product_id=p["id"], qty=6, price=100000)]), status=400)
    ok("daily sales limit 700,000 blocks the second 600,000 invoice")
    a.post("/api/sales", dict(partner_id=cust["id"], payment_type="CREDIT",
                              items=[dict(product_id=p["id"], qty=6, price=100000)]), status=400)
    ok("customer credit limit 1,000,000 enforced")
    a.put(f"/api/users/{a.get('/api/me')['id']}", dict(role="cashier", active=1), status=400)
    ok("admin cannot demote themself")
    roles = {r["code"]: r for r in a.get("/api/roles")}
    assert roles["cashier"]["perms"] == ["pos"]
    ok("default cashier role = POS only")
    done("test_roles")


if __name__ == "__main__":
    main()
