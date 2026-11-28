"""Demo data loads, the books balance, and every report / analysis / call-task endpoint answers."""
from helpers import Api, done, make_client, ok


def main():
    c = make_client(demo=True)
    a = Api(c, "admin", "admin123")
    d = a.get("/api/dashboard")
    assert d["sales_month"] > 0 and d["ar"] > 0 and len(d["daily"]) > 10
    ok(f"dashboard: month sales {d['sales_month']:,.0f}, receivables {d['ar']:,.0f}")
    tb = a.get("/api/reports/trial-balance")
    assert abs(tb["debit"] - tb["credit"]) < 0.05
    bs = a.get("/api/reports/bs")
    assert bs["balanced"], (bs["total_assets"], bs["total_liabilities"], bs["total_equity"])
    inv = [x for x in bs["assets"] if x.get("system_key") == "INVENTORY"][0]["balance"]
    stock = a.get("/api/reports/stock")
    assert abs(inv - stock["value"]) < 5, (inv, stock["value"])
    ok("demo books balance and inventory in the ledger equals stock x cost")
    aging = a.get("/api/reports/aging?kind=AR")
    ar_ledger = [x for x in bs["assets"] if x.get("system_key") == "AR"][0]["balance"]
    assert abs(aging["totals"]["total"] - ar_ledger) < 1
    ok("receivables aging equals the AR ledger balance")
    for url in ["/api/reports/sales?group=invoice", "/api/reports/sales?group=customer", "/api/reports/sales?group=day",
                "/api/reports/sales?group=product", "/api/reports/purchases", "/api/reports/purchases?group=supplier",
                "/api/reports/cash-summary", "/api/reports/cashbook?cash_book_id=1", "/api/reports/due?kind=AP",
                "/api/reports/aging?kind=AP", "/api/reports/ledger?account_id=5", "/api/reports/pl",
                "/api/analysis/top", "/api/analysis/top?by=brand", "/api/analysis/monthly", "/api/analysis/reorder",
                "/api/analysis/slow", "/api/settlements", "/api/cash", "/api/journals", "/api/opnames",
                "/api/returns?kind=SALES", "/api/audit", "/api/calls/summary"]:
        a.get(url)
    ok("all report & analysis endpoints answer")
    mon = a.get("/api/analysis/monthly")
    assert len([m for m in mon["months"] if m["total"] > 0]) >= 6
    slow = a.get("/api/analysis/slow")
    assert any("Sienna Wedge" in r["name"] for r in slow["rows"])
    ok("monthly trend has history; the unpopular model shows up as slow / dead stock")
    a.post("/api/calls/generate")
    calls = a.get("/api/calls")
    assert calls["tasks"]
    t = calls["tasks"][0]
    a.post(f"/api/calls/{t['id']}/result", dict(result="CALL_AGAIN", note="busy"))
    ok(f"daily call tasks generated ({len(calls['tasks'])}), result saved")
    s = Api(c, "sales01", "sales123")
    mine = s.get("/api/calls")["tasks"]
    assert all(x["salesman_code"] == "01" for x in mine)
    pr = s.post("/api/calls/prospects", dict(name="New Test Shop", city="Bima", phone="+62 374 999 888"))
    s.post("/api/calls/prospects", dict(name="Dup", city="Bima", phone="0374999888"), status=400)
    cust = s.post(f"/api/calls/prospects/{pr['id']}/customer")
    assert cust["code"].startswith("C")
    ok("salesman sees only own tasks; manual prospect with duplicate-phone check; prospect -> customer")
    done("test_demo")


if __name__ == "__main__":
    main()
