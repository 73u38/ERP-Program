"""Daily call tasks for salesmen: who should each salesman phone today?

Every day each active salesman (except 00 = office) gets up to `call_daily_per_sales` tasks, in this order:
  FOLLOWUP  — an earlier call asked to call again on/before today
  PROSPECT  — new shops typed in by the team (at most 3 per salesman per day)
  REORDER   — the customer usually orders every N days and N days have passed
  DORMANT   — no order for `call_dormant_days` days
Customers are ranked by 12-month revenue (no phone number = lower score). Customers called recently or who
ordered in the last 7 days are skipped. A new invoice for the customer closes the task as ORDER.
"""
import datetime as dt
import statistics

from flask import Blueprint, g, jsonify, request

from core import ApiError, audit, auth, body, check_date, commit, execute, get_setting, has_perm, next_seq, now_str, row, rows, scalar, today

bp = Blueprint("calls", __name__)
RESULTS = {"ORDER": "Ordered", "PROMISED": "Promised to order", "CALL_AGAIN": "Call again later",
           "NO_ANSWER": "No answer", "NOT_INTERESTED": "Not interested", "WRONG_NUMBER": "Wrong number",
           "CLOSED": "Shop closed"}
PROSPECTS_PER_DAY = 3


def _digits(phone):
    d = "".join(ch for ch in str(phone or "") if ch.isdigit())
    return d[-9:] if len(d) >= 9 else d


def _setting_int(key, default):
    try:
        return int(float(get_setting(key, default) or default))
    except ValueError:
        return int(default)


def generate(date):
    """Fill today's task list (idempotent: only tops up to the daily quota)."""
    per = _setting_int("call_daily_per_sales", 10)
    dormant = _setting_int("call_dormant_days", 60)
    cooldown = _setting_int("call_cooldown_days", 7)
    d0 = dt.date.fromisoformat(date)
    smen = rows("SELECT id, code, name FROM salesmen WHERE active=1 AND code<>'00' ORDER BY code")
    if not smen:
        return 0
    count = {s["id"]: scalar("SELECT COUNT(*) FROM call_tasks WHERE date=? AND salesman_id=?", (date, s["id"])) for s in smen}
    busy_c = {r["customer_id"] for r in rows("""SELECT DISTINCT customer_id FROM call_tasks WHERE customer_id IS NOT NULL
               AND (date>? OR status='OPEN')""", ((d0 - dt.timedelta(days=cooldown)).isoformat(),))}
    busy_p = {r["prospect_id"] for r in rows("SELECT DISTINCT prospect_id FROM call_tasks WHERE prospect_id IS NOT NULL AND date=?",
                                             (date,))}
    made = 0

    def add(sid, kind, reason, score, customer_id=None, prospect_id=None):
        nonlocal made
        execute("""INSERT INTO call_tasks(date,salesman_id,customer_id,prospect_id,kind,reason,score,created_at)
                   VALUES(?,?,?,?,?,?,?,?)""", (date, sid, customer_id, prospect_id, kind, reason, score, now_str()))
        count[sid] += 1
        made += 1
        if customer_id:
            busy_c.add(customer_id)
        if prospect_id:
            busy_p.add(prospect_id)

    # 1. follow-ups requested by earlier calls
    for t in rows("""SELECT * FROM call_tasks WHERE status='DONE' AND followed=0 AND next_date IS NOT NULL AND next_date<=?
                     ORDER BY next_date""", (date,)):
        if t["salesman_id"] in count and count[t["salesman_id"]] < per:
            add(t["salesman_id"], "FOLLOWUP", f"Follow-up of the call on {t['date']}: {t['note'] or RESULTS.get(t['result'], '')}",
                1e12, t["customer_id"], t["prospect_id"])
        execute("UPDATE call_tasks SET followed=1 WHERE id=?", (t["id"],))

    # 2. new prospects, spread evenly
    prospects = [p for p in rows("SELECT * FROM prospects WHERE status='NEW' ORDER BY id") if p["id"] not in busy_p]
    i = 0
    for s in sorted(smen, key=lambda s: count[s["id"]]):
        n = 0
        while i < len(prospects) and n < PROSPECTS_PER_DAY and count[s["id"]] < per:
            p = prospects[i]
            if not scalar("SELECT 1 FROM call_tasks WHERE prospect_id=? AND status='OPEN'", (p["id"],)):
                add(s["id"], "PROSPECT", f"New shop in {p['city'] or '?'} — introduce our products", 1e9, prospect_id=p["id"])
                n += 1
            i += 1

    # 3. customers: time to reorder / dormant
    since12 = (d0 - dt.timedelta(days=365)).isoformat()
    hist = {}
    for r in rows("""SELECT customer_id, date, total FROM sales WHERE status='POSTED' AND date<=? ORDER BY date""", (date,)):
        hist.setdefault(r["customer_id"], []).append(r)
    cands = []
    for c in rows("SELECT * FROM customers WHERE active=1 AND code<>'GENERAL'"):
        if c["id"] in busy_c:
            continue
        h = hist.get(c["id"]) or []
        if not h:
            continue
        last = dt.date.fromisoformat(h[-1]["date"])
        since = (d0 - last).days
        if since < 7:
            continue
        rev = sum(x["total"] for x in h if x["date"] >= since12)
        dates = sorted({x["date"] for x in h})
        gaps = [(dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days for a, b in zip(dates, dates[1:])]
        kind = None
        if since >= dormant:
            kind, reason = "DORMANT", f"No order for {since} days (last {last.isoformat()})"
        elif len(gaps) >= 2:
            med = statistics.median(gaps)
            if since >= max(3, med):
                kind, reason = "REORDER", f"Usually orders every {med:g} days — last order {since} days ago"
        if not kind:
            continue
        score = rev * (1 if c["phone"] else 0.3)
        cands.append((score, c, kind, reason))
    cands.sort(key=lambda x: -x[0])
    rr = 0
    for score, c, kind, reason in cands:
        sid = c["salesman_id"] if c["salesman_id"] in count else None
        if sid is None:   # unassigned / office customers: spread over the salesmen
            free = [s for s in smen if count[s["id"]] < per]
            if not free:
                break
            sid = free[rr % len(free)]["id"]
            rr += 1
        if count[sid] >= per:
            continue
        add(sid, kind, reason, round(score, 2), customer_id=c["id"])
    return made


def close_for_sale(customer_id, sale_id, date):
    """A new invoice for the customer marks recent call tasks (<= 14 days) as ORDER."""
    since = (dt.date.fromisoformat(date) - dt.timedelta(days=14)).isoformat()
    execute("""UPDATE call_tasks SET status='DONE', result='ORDER', sale_id=?, done_at=COALESCE(done_at, ?)
               WHERE customer_id=? AND date>=? AND date<=? AND (status='OPEN' OR result IN ('PROMISED','CALL_AGAIN'))""",
            (sale_id, now_str(), customer_id, since, date))


def _my_salesman():
    return g.user.get("salesman_id")


@bp.post("/api/calls/generate")
@auth("calls")
def calls_generate():
    date = check_date(body().get("date") or today())
    n = generate(date) if date == today() or has_perm(g.user["role"], "system") else 0
    commit()
    return jsonify(created=n)


@bp.get("/api/calls")
@auth("calls")
def calls_list():
    a = request.args
    date = check_date(a.get("date") or today())
    where, params = ["t.date=?"], [date]
    sid = _my_salesman() or a.get("salesman_id")
    if sid:
        where.append("t.salesman_id=?")
        params.append(int(sid))
    data = rows(f"""SELECT t.*, s.code AS salesman_code, s.name AS salesman_name,
                           COALESCE(c.name, p.name) AS name, COALESCE(c.phone, p.phone) AS phone,
                           COALESCE(c.city, p.city) AS city, c.code AS customer_code, p.maps_url,
                           (SELECT MAX(date) FROM sales x WHERE x.customer_id=t.customer_id AND x.status='POSTED') AS last_order
                    FROM call_tasks t JOIN salesmen s ON s.id=t.salesman_id
                    LEFT JOIN customers c ON c.id=t.customer_id LEFT JOIN prospects p ON p.id=t.prospect_id
                    WHERE {' AND '.join(where)} ORDER BY s.code, t.status DESC, t.score DESC""", params)
    return jsonify(dict(date=date, tasks=data, results=RESULTS))


@bp.post("/api/calls/<int:tid>/result")
@auth("calls")
def calls_result(tid):
    t = row("SELECT * FROM call_tasks WHERE id=?", (tid,))
    if not t:
        raise ApiError("Task not found", 404)
    if _my_salesman() and t["salesman_id"] != _my_salesman():
        raise ApiError("This task belongs to another salesman", 403)
    b = body()
    res = b.get("result")
    if res not in RESULTS:
        raise ApiError("Choose a call result")
    nd = b.get("next_date") or None
    if nd:
        check_date(nd)
    if res in ("PROMISED", "CALL_AGAIN", "NO_ANSWER") and not nd:
        nd = (dt.date.fromisoformat(t["date"]) + dt.timedelta(days=3)).isoformat()
    execute("""UPDATE call_tasks SET status='DONE', result=?, note=?, next_date=?, done_at=?, done_by=? WHERE id=?""",
            (res, b.get("note"), nd, now_str(), g.user["id"], tid))
    if b.get("phone"):
        if t["customer_id"]:
            execute("UPDATE customers SET phone=? WHERE id=?", (b["phone"], t["customer_id"]))
        elif t["prospect_id"]:
            execute("UPDATE prospects SET phone=? WHERE id=?", (b["phone"], t["prospect_id"]))
    if t["prospect_id"]:
        st = {"NOT_INTERESTED": "REJECTED", "CLOSED": "REJECTED", "WRONG_NUMBER": "REJECTED"}.get(res, "CONTACTED")
        execute("UPDATE prospects SET status=? WHERE id=? AND status<>'CUSTOMER'", (st, t["prospect_id"]))
    audit("CALL_RESULT", str(tid), {"result": res, "note": b.get("note"), "next_date": nd})
    commit()
    return jsonify(ok=True, next_date=nd)


@bp.get("/api/calls/summary")
@auth("calls")
def calls_summary():
    a = request.args
    f = a.get("from") or today()
    t = a.get("to") or f
    return jsonify(rows("""SELECT s.code, s.name, COUNT(t.id) AS tasks,
                                  SUM(CASE WHEN t.status='DONE' THEN 1 ELSE 0 END) AS done,
                                  SUM(CASE WHEN t.result='ORDER' THEN 1 ELSE 0 END) AS orders,
                                  SUM(CASE WHEN t.result='PROMISED' THEN 1 ELSE 0 END) AS promised,
                                  SUM(CASE WHEN t.result='NO_ANSWER' THEN 1 ELSE 0 END) AS no_answer
                           FROM salesmen s LEFT JOIN call_tasks t ON t.salesman_id=s.id AND t.date BETWEEN ? AND ?
                           WHERE s.active=1 AND s.code<>'00' GROUP BY s.id, s.code, s.name ORDER BY s.code""", (f, t)))


@bp.get("/api/calls/prospects")
@auth("calls")
def prospects_list():
    return jsonify(rows("SELECT * FROM prospects ORDER BY id DESC LIMIT 500"))


@bp.post("/api/calls/prospects")
@auth("calls")
def prospects_add():
    """Manual prospect (e.g. found on a maps app). Phone numbers already known as customer / prospect are rejected."""
    b = body()
    name = (b.get("name") or "").strip()
    if not name or not (b.get("city") or "").strip():
        raise ApiError("Shop name and city are required")
    dg = _digits(b.get("phone"))
    if dg:
        for tbl in ("customers", "prospects"):
            for r in rows(f"SELECT name, phone FROM {tbl} WHERE phone IS NOT NULL AND phone<>''"):
                if _digits(r["phone"]) == dg:
                    raise ApiError(f"This number already belongs to {'customer' if tbl == 'customers' else 'prospect'} "
                                   f"'{r['name']}'")
    pid = execute("""INSERT INTO prospects(name,city,phone,address,maps_url,note,created_by,created_at)
                     VALUES(?,?,?,?,?,?,?,?)""", (name, b["city"].strip(), b.get("phone"), b.get("address"),
                                                  b.get("maps_url"), b.get("note"), g.user["id"], now_str())).lastrowid
    audit("PROSPECT_CREATE", name, {"city": b["city"], "phone": b.get("phone")})
    commit()
    return jsonify(id=pid)


@bp.post("/api/calls/prospects/<int:pid>/customer")
@auth("calls")
def prospect_to_customer(pid):
    p = row("SELECT * FROM prospects WHERE id=?", (pid,))
    if not p:
        raise ApiError("Prospect not found", 404)
    if p["customer_id"]:
        return jsonify(customer_id=p["customer_id"])
    sid = _my_salesman() or scalar("SELECT salesman_id FROM call_tasks WHERE prospect_id=? ORDER BY id DESC LIMIT 1", (pid,))
    code = f"C{next_seq('CUSTOMER') + 1000:05d}"
    while scalar("SELECT 1 FROM customers WHERE code=?", (code,)):
        code = f"C{next_seq('CUSTOMER') + 1000:05d}"
    cid = execute("INSERT INTO customers(code,name,city,phone,address,salesman_id) VALUES(?,?,?,?,?,?)",
                  (code, p["name"], p["city"], p["phone"], p["address"], sid)).lastrowid
    execute("UPDATE prospects SET status='CUSTOMER', customer_id=? WHERE id=?", (cid, pid))
    audit("PROSPECT_CONVERT", p["name"], {"customer": code})
    commit()
    return jsonify(customer_id=cid, code=code)
