"""Login, users, roles & permissions, settings, OTP, accounting periods, activity log, backups."""
import datetime as dt
import os
import secrets
import sqlite3
import time

from flask import Blueprint, g, jsonify, request, send_file

from core import (ApiError, BACKUP_DIR, DB_PATH, PERMISSIONS, PERM_KEYS, audit, auth, body, commit, execute,
                  get_setting, has_perm, hash_password, new_otp_secret, now_str, num, otp_uri, role_perms, row, rows,
                  scalar, set_setting, verify_password, verify_totp)
from db_init import SETTING_DESC

bp = Blueprint("system", __name__)
_FAILS = {}   # username -> [timestamps] (simple brute-force throttle)


def _throttle(username):
    now = time.time()
    lst = [t for t in _FAILS.get(username, []) if now - t < 300]
    _FAILS[username] = lst
    if len(lst) >= 5:
        raise ApiError("Too many failed logins, try again in 5 minutes", 429)


@bp.post("/api/login")
def login():
    b = body()
    username = (b.get("username") or "").strip().lower()
    _throttle(username)
    u = row("SELECT * FROM users WHERE lower(username)=? AND active=1", (username,))
    if not u or not verify_password(b.get("password") or "", u["password_hash"]):
        _FAILS.setdefault(username, []).append(time.time())
        raise ApiError("Wrong username or password", 401)
    _FAILS.pop(username, None)
    tok = secrets.token_urlsafe(32)
    hours = float(get_setting("session_hours", "12") or 12)
    exp = (dt.datetime.now() + dt.timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
    execute("INSERT INTO sessions(token,user_id,created_at,expires_at) VALUES(?,?,?,?)", (tok, u["id"], now_str(), exp))
    g.user = u
    audit("LOGIN", u["username"])
    commit()
    return jsonify(token=tok, user=_me_payload(u["id"]))


@bp.post("/api/logout")
@auth()
def logout():
    execute("DELETE FROM sessions WHERE token=?", (g.token,))
    commit()
    return jsonify(ok=True)


def _me_payload(uid):
    u = row("""SELECT u.id,u.username,u.fullname,u.role,u.can_authorize,u.salesman_id,u.daily_sales_limit,
                      (u.otp_secret IS NOT NULL) AS otp_enabled, r.name AS role_name, s.code AS salesman_code,
                      s.name AS salesman_name
               FROM users u LEFT JOIN roles r ON r.code=u.role LEFT JOIN salesmen s ON s.id=u.salesman_id
               WHERE u.id=?""", (uid,))
    u["perms"] = sorted(role_perms(u["role"]))
    u["sales_today"] = scalar("SELECT COALESCE(SUM(total),0) FROM sales WHERE user_id=? AND date=? AND status='POSTED'",
                              (uid, dt.date.today().isoformat()))
    u["company_name"] = get_setting("company_name", "ERP-Program")
    u["currency"] = get_setting("currency", "IDR")
    return u


@bp.get("/api/me")
@auth()
def me():
    return jsonify(_me_payload(g.user["id"]))


@bp.post("/api/me/password")
@auth()
def change_password():
    b = body()
    u = row("SELECT * FROM users WHERE id=?", (g.user["id"],))
    if not verify_password(b.get("old_password") or "", u["password_hash"]):
        raise ApiError("Old password is wrong")
    if len(b.get("new_password") or "") < 6:
        raise ApiError("New password must be at least 6 characters")
    execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(b["new_password"]), u["id"]))
    audit("PASSWORD_CHANGE", u["username"])
    commit()
    return jsonify(ok=True)


# ------------------------------------------------------------------ OTP
@bp.post("/api/me/otp/setup")
@auth()
def otp_setup():
    """Start OTP enrolment: returns a new secret + otpauth:// URI (rendered as a QR code by the frontend)."""
    secret = new_otp_secret()
    set_setting(f"otp_pending_{g.user['id']}", secret)
    commit()
    return jsonify(secret=secret, uri=otp_uri(g.user["username"], secret))


@bp.post("/api/me/otp/verify")
@auth()
def otp_verify():
    secret = get_setting(f"otp_pending_{g.user['id']}")
    if not secret:
        raise ApiError("Start the OTP setup first")
    c = verify_totp(secret, body().get("code"))
    if c is None:
        raise ApiError("Wrong OTP code — check the phone's clock")
    execute("UPDATE users SET otp_secret=?, otp_last_counter=? WHERE id=?", (secret, c, g.user["id"]))
    execute("DELETE FROM settings WHERE key=?", (f"otp_pending_{g.user['id']}",))
    audit("OTP_ENABLED", g.user["username"])
    commit()
    return jsonify(ok=True)


@bp.post("/api/otp/authorize")
@auth()
def otp_authorize():
    """A supervisor types their OTP on the cashier's screen -> single-use token (15 min) bound to a maximum value."""
    b = body()
    purpose = b.get("purpose") or "SALES_CASH_DISC"
    if purpose not in ("SALES_CASH_DISC", "PURCHASE_CASH_DISC"):
        raise ApiError("Unknown authorization purpose")
    appr = row("SELECT * FROM users WHERE lower(username)=? AND active=1",
               ((b.get("approver") or "").strip().lower(),))
    if not appr or not appr["can_authorize"] or not appr["otp_secret"]:
        raise ApiError("This user cannot authorize (no approval right or OTP not enabled)")
    c = verify_totp(appr["otp_secret"], b.get("code"), appr["otp_last_counter"])
    if c is None:
        audit("OTP_FAILED", appr["username"], {"purpose": purpose})
        commit()
        raise ApiError("Wrong or already-used OTP code")
    execute("UPDATE users SET otp_last_counter=? WHERE id=?", (c, appr["id"]))
    tok = secrets.token_urlsafe(24)
    exp = (dt.datetime.now() + dt.timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M:%S")
    execute("""INSERT INTO otp_authorizations(token,purpose,approver_id,requested_by,max_pct,max_amount,created_at,expires_at)
               VALUES(?,?,?,?,?,?,?,?)""",
            (tok, purpose, appr["id"], g.user["id"], num(b.get("max_pct")), num(b.get("max_amount")), now_str(), exp))
    audit("OTP_AUTHORIZED", appr["username"], {"purpose": purpose, "max_pct": b.get("max_pct"),
                                              "max_amount": b.get("max_amount")})
    commit()
    return jsonify(token=tok, approver=appr["fullname"] or appr["username"], expires_at=exp)


@bp.get("/api/approvers")
@auth()
def approvers():
    return jsonify(rows("""SELECT username, fullname FROM users WHERE active=1 AND can_authorize=1
                           AND otp_secret IS NOT NULL ORDER BY username"""))


# ------------------------------------------------------------------ USERS
@bp.get("/api/users")
@auth("system")
def users_list():
    return jsonify(rows("""SELECT u.id,u.username,u.fullname,u.role,u.can_authorize,u.active,u.salesman_id,
                                  u.daily_sales_limit,(u.otp_secret IS NOT NULL) AS otp_enabled, s.code AS salesman_code
                           FROM users u LEFT JOIN salesmen s ON s.id=u.salesman_id ORDER BY u.username"""))


def _user_fields(b):
    role = b.get("role") or ""
    if not scalar("SELECT 1 FROM roles WHERE code=?", (role,)):
        raise ApiError("Unknown role")
    return (b.get("fullname") or "", role, 1 if b.get("can_authorize") else 0, 0 if b.get("active") in (0, False, "0") else 1,
            int(b["salesman_id"]) if b.get("salesman_id") else None, num(b.get("daily_sales_limit")))


@bp.post("/api/users")
@auth("system")
def users_create():
    b = body()
    username = (b.get("username") or "").strip().lower()
    if not username or len(b.get("password") or "") < 6:
        raise ApiError("Username is required and the password needs at least 6 characters")
    f = _user_fields(b)
    cur = execute("""INSERT INTO users(username,password_hash,fullname,role,can_authorize,active,salesman_id,daily_sales_limit)
                     VALUES(?,?,?,?,?,?,?,?)""", (username, hash_password(b["password"]), *f))
    audit("USER_CREATE", username, {"role": f[1]})
    commit()
    return jsonify(id=cur.lastrowid)


@bp.put("/api/users/<int:uid>")
@auth("system")
def users_update(uid):
    b = body()
    old = row("SELECT * FROM users WHERE id=?", (uid,))
    if not old:
        raise ApiError("User not found", 404)
    f = _user_fields(b)
    if uid == g.user["id"] and (f[1] != old["role"] or not f[3]):
        raise ApiError("You cannot change your own role or deactivate yourself")
    execute("""UPDATE users SET fullname=?,role=?,can_authorize=?,active=?,salesman_id=?,daily_sales_limit=? WHERE id=?""",
            (*f, uid))
    if b.get("password"):
        if len(b["password"]) < 6:
            raise ApiError("Password needs at least 6 characters")
        execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(b["password"]), uid))
        execute("DELETE FROM sessions WHERE user_id=?", (uid,))
    if b.get("reset_otp"):
        execute("UPDATE users SET otp_secret=NULL, otp_last_counter=0 WHERE id=?", (uid,))
    audit("USER_UPDATE", old["username"], {"role": [old["role"], f[1]], "active": [old["active"], f[3]],
                                           "password_reset": bool(b.get("password")), "otp_reset": bool(b.get("reset_otp"))})
    commit()
    return jsonify(ok=True)


# ------------------------------------------------------------------ ROLES
@bp.get("/api/permissions")
@auth()
def permissions():
    return jsonify([dict(key=k, label=l, group=gr) for k, l, gr in PERMISSIONS])


@bp.get("/api/roles")
@auth()
def roles_list():
    out = rows("SELECT r.*, (SELECT COUNT(*) FROM users u WHERE u.role=r.code) AS users FROM roles r ORDER BY r.code")
    for r in out:
        r["perms"] = [p for p in r["perms"].split(",") if p]
    return jsonify(out)


@bp.post("/api/roles")
@auth("system")
def roles_create():
    b = body()
    code = (b.get("code") or "").strip().lower()
    if not code.replace("_", "").isalnum():
        raise ApiError("Role code: letters, digits and _ only")
    execute("INSERT INTO roles(code,name,perms) VALUES(?,?,?)", (code, b.get("name") or code, _perms(b)))
    audit("ROLE_CREATE", code, {"perms": _perms(b)})
    commit()
    return jsonify(ok=True)


def _perms(b):
    ps = b.get("perms") or []
    bad = [p for p in ps if p not in PERM_KEYS]
    if bad:
        raise ApiError(f"Unknown permission: {', '.join(bad)}")
    return ",".join(sorted(set(ps)))


@bp.put("/api/roles/<code>")
@auth("system")
def roles_update(code):
    r = row("SELECT * FROM roles WHERE code=?", (code,))
    if not r:
        raise ApiError("Role not found", 404)
    if r["is_system"]:
        raise ApiError("The administrator role always has every permission")
    b = body()
    execute("UPDATE roles SET name=?, perms=? WHERE code=?", (b.get("name") or r["name"], _perms(b), code))
    audit("ROLE_UPDATE", code, {"old": r["perms"], "new": _perms(b)})
    commit()
    return jsonify(ok=True)


@bp.delete("/api/roles/<code>")
@auth("system")
def roles_delete(code):
    r = row("SELECT * FROM roles WHERE code=?", (code,))
    if not r or r["is_system"]:
        raise ApiError("This role cannot be deleted")
    if scalar("SELECT COUNT(*) FROM users WHERE role=?", (code,)):
        raise ApiError("The role is still used by a user")
    execute("DELETE FROM roles WHERE code=?", (code,))
    audit("ROLE_DELETE", code)
    commit()
    return jsonify(ok=True)


# ------------------------------------------------------------------ SETTINGS
@bp.get("/api/settings")
@auth()
def settings_get():
    data = {r["key"]: r["value"] for r in rows("SELECT key, value FROM settings WHERE key NOT LIKE 'otp_pending_%'")}
    if not has_perm(g.user["role"], "system"):
        data = {k: v for k, v in data.items() if k in ("company_name", "company_address", "company_phone", "currency",
                                                        "vat_pct", "sales_qty_multiple", "cash_disc_otp")}
    return jsonify(values=data, descriptions=SETTING_DESC)


@bp.put("/api/settings")
@auth("system")
def settings_put():
    b = body()
    changed = {}
    for k, v in b.items():
        if k not in SETTING_DESC:
            continue
        old = get_setting(k)
        if str(v) != str(old):
            set_setting(k, v)
            changed[k] = [old, v]
    audit("SETTINGS_UPDATE", "", changed)
    commit()
    return jsonify(ok=True, changed=list(changed))


# ------------------------------------------------------------------ PERIODS
@bp.get("/api/periods")
@auth("finance")
def periods_list():
    return jsonify(rows("""SELECT p.*, u.username AS closed_by_name FROM periods p LEFT JOIN users u ON u.id=p.closed_by
                           ORDER BY year DESC, month DESC"""))


@bp.post("/api/periods/<int:pid>/close")
@auth("finance")
def period_close(pid):
    p = row("SELECT * FROM periods WHERE id=?", (pid,))
    if not p:
        raise ApiError("Period not found", 404)
    ym = f"{p['year']:04d}-{p['month']:02d}"
    bad = scalar("""SELECT COUNT(*) FROM (SELECT j.id FROM journals j JOIN journal_lines l ON l.journal_id=j.id
                    WHERE j.period=? AND j.status='POSTED' GROUP BY j.id HAVING ABS(SUM(l.debit)-SUM(l.credit))>0.01)""",
                 (ym,))
    if bad:
        raise ApiError(f"{bad} unbalanced journal(s) in {ym} — fix them before closing", 409)
    execute("UPDATE periods SET status='CLOSED', closed_by=?, closed_at=? WHERE id=?", (g.user["id"], now_str(), pid))
    audit("PERIOD_CLOSE", ym)
    commit()
    return jsonify(ok=True)


@bp.post("/api/periods/<int:pid>/open")
@auth("period_open")
def period_open(pid):
    p = row("SELECT * FROM periods WHERE id=?", (pid,))
    if not p:
        raise ApiError("Period not found", 404)
    execute("UPDATE periods SET status='OPEN', closed_by=NULL, closed_at=NULL WHERE id=?", (pid,))
    audit("PERIOD_OPEN", f"{p['year']:04d}-{p['month']:02d}")
    commit()
    return jsonify(ok=True)


# ------------------------------------------------------------------ ACTIVITY LOG
@bp.get("/api/audit")
@auth("system", "audit_view")
def audit_list():
    a = request.args
    where, params = ["1=1"], []
    if a.get("from"):
        where.append("a.created_at >= ?")
        params.append(a["from"] + " 00:00:00")
    if a.get("to"):
        where.append("a.created_at <= ?")
        params.append(a["to"] + " 23:59:59")
    if a.get("user_id"):
        where.append("a.user_id=?")
        params.append(int(a["user_id"]))
    if a.get("action"):
        where.append("a.action LIKE ?")
        params.append(a["action"] + "%")
    if a.get("q"):
        where.append("(a.ref LIKE ? OR a.detail LIKE ? OR a.action LIKE ?)")
        params += [f"%{a['q']}%"] * 3
    limit = min(int(a.get("limit") or 500), 2000)
    return jsonify(rows(f"""SELECT a.*, u.username FROM audit_log a LEFT JOIN users u ON u.id=a.user_id
                            WHERE {' AND '.join(where)} ORDER BY a.id DESC LIMIT {limit}""", params))


# ------------------------------------------------------------------ BACKUP
@bp.get("/api/backups")
@auth("system")
def backups_list():
    os.makedirs(BACKUP_DIR, exist_ok=True)
    out = []
    for f in sorted(os.listdir(BACKUP_DIR), reverse=True):
        if f.endswith(".db"):
            st = os.stat(os.path.join(BACKUP_DIR, f))
            out.append(dict(name=f, size=st.st_size,
                            time=dt.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")))
    return jsonify(out)


@bp.post("/api/backups")
@auth("system")
def backups_create():
    name = f"manual_{dt.datetime.now():%Y%m%d_%H%M%S}.db"
    con = g.db if "db" in g else None
    if con is not None:
        con.commit()
    src = sqlite3.connect(DB_PATH)
    dst = sqlite3.connect(os.path.join(BACKUP_DIR, name))
    src.backup(dst)
    dst.close()
    src.close()
    audit("BACKUP", name)
    commit()
    return jsonify(name=name)


@bp.get("/api/backups/<name>")
@auth("system")
def backups_download(name):
    if "/" in name or "\\" in name or not name.endswith(".db"):
        raise ApiError("Invalid file name")
    path = os.path.join(BACKUP_DIR, name)
    if not os.path.exists(path):
        raise ApiError("Backup not found", 404)
    return send_file(path, as_attachment=True, download_name=name)
