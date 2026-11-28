"""ERP-Program — Flask API server.

    pip install -r requirements.txt
    python app.py --demo      # creates data/erp.db filled with fictional demo data
    python app.py             # empty database (chart of accounts + base master data only)

The React frontend (frontend/) runs with `npm run dev` (proxying /api to this server) or is served from
frontend/dist after `npm run build`.
"""
import datetime as dt
import json
import os
import sqlite3
import sys

from flask import Flask, g, jsonify, request, send_from_directory

import api_analysis
import api_calls
import api_master
import api_reports
import api_returns
import api_system
import api_trans
from core import ApiError, BACKUP_DIR, DB_PATH, close_db, connect, strip_cost_response
from db_init import init_db

DIST = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "frontend", "dist"))
LOG_SKIP = ("/api/login", "/api/calc")
_SECRET_HINT = ("pass", "secret", "token", "otp", "key")


def _clean(v, key="", depth=0):
    """Request body for the activity log: secrets masked, long values trimmed."""
    k = str(key).lower()
    if any(h in k for h in _SECRET_HINT) or k == "code":
        return "***" if v not in (None, "") else v
    if isinstance(v, dict):
        return {kk: _clean(vv, kk, depth + 1) for kk, vv in list(v.items())[:60]} if depth < 4 else "{…}"
    if isinstance(v, list):
        out = [_clean(x, key, depth + 1) for x in v[:60]]
        return out + [f"… +{len(v) - 60} more"] if len(v) > 60 else out
    if isinstance(v, str) and len(v) > 300:
        return v[:120] + f"… ({len(v)} chars)"
    return v


def log_writes(resp):
    """Every POST/PUT/DELETE without its own audit entry is logged — and every rejected / failed one."""
    try:
        if request.method not in ("POST", "PUT", "DELETE") or not request.path.startswith("/api/"):
            return
        if request.path in LOG_SKIP:
            return
        failed = resp.status_code >= 400
        if g.get("_audited") and not failed:
            return
        user = g.get("user")
        detail = {"body": _clean(request.get_json(silent=True) or {})}
        if failed:
            try:
                detail["error"] = (resp.get_json(silent=True) or {}).get("error")
            except Exception:
                pass
        action = ("REJECTED " if failed else "") + f"{request.method} {request.path}"
        con = connect()
        try:
            con.execute("INSERT INTO audit_log(user_id,action,ref,detail,ip) VALUES(?,?,?,?,?)",
                        (user["id"] if user else None, action[:120], str(resp.status_code),
                         json.dumps(detail, ensure_ascii=False, default=str), request.remote_addr))
            con.commit()
        finally:
            con.close()
    except Exception:   # logging must never break a response
        pass


def auto_backup_once_per_day():
    day = dt.date.today().strftime("%Y%m%d")
    target = os.path.join(BACKUP_DIR, f"auto_{day}.db")
    if os.path.exists(target) or not os.path.exists(DB_PATH):
        return
    try:
        src = sqlite3.connect(DB_PATH)
        dst = sqlite3.connect(target)
        src.backup(dst)
        dst.close()
        src.close()
        autos = sorted(f for f in os.listdir(BACKUP_DIR) if f.startswith("auto_"))
        for old in autos[:-14]:   # keep two weeks
            os.remove(os.path.join(BACKUP_DIR, old))
    except Exception:
        pass


def create_app(demo=False):
    init_db(demo=demo)
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024
    app.json.ensure_ascii = False
    app.json.sort_keys = False
    for m in (api_system, api_master, api_trans, api_returns, api_reports, api_analysis, api_calls):
        app.register_blueprint(m.bp)
    app.teardown_appcontext(close_db)

    def _rollback():
        con = g.get("db")
        if con is not None:
            try:
                con.rollback()
            except Exception:
                pass

    @app.errorhandler(ApiError)
    def api_error(e):
        _rollback()
        return jsonify(error=e.msg), e.status

    @app.errorhandler(sqlite3.IntegrityError)
    def integrity_error(e):
        _rollback()
        return jsonify(error=f"Duplicate or conflicting data: {e}"), 400

    @app.errorhandler(404)
    def not_found(_e):
        return jsonify(error="Endpoint not found"), 404

    @app.errorhandler(Exception)
    def other_error(e):
        _rollback()
        app.logger.exception("%s %s: %s", request.method, request.path, e)
        code = getattr(e, "code", 500)
        return jsonify(error=f"Server error: {e}"), code if isinstance(code, int) else 500

    @app.before_request
    def daily_backup():
        auto_backup_once_per_day()

    @app.after_request
    def after(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        if request.path.startswith("/api/"):
            resp.headers.setdefault("Cache-Control", "no-store")
            resp = strip_cost_response(resp)
        log_writes(resp)
        return resp

    @app.get("/")
    def index():
        if not os.path.exists(os.path.join(DIST, "index.html")):
            return ("<h3 style='font-family:sans-serif'>ERP-Program API is running. Start the React frontend with "
                    "<code>cd frontend &amp;&amp; npm run dev</code>, or build it with <code>npm run build</code>.</h3>")
        return send_from_directory(DIST, "index.html")

    @app.get("/<path:path>")
    def static_files(path):
        if path.startswith("api/"):
            return jsonify(error="Endpoint not found"), 404
        if os.path.exists(os.path.join(DIST, path)):
            return send_from_directory(DIST, path)
        return send_from_directory(DIST, "index.html")   # SPA fallback

    return app


def main():
    demo = "--demo" in sys.argv
    app = create_app(demo=demo)
    host = os.environ.get("ERP_HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    print(f"ERP-Program running on http://{host}:{port}  (demo logins: admin/admin123, supervisor/super123, "
          f"cashier/cashier123)")
    try:
        from waitress import serve
        serve(app, host=host, port=port, threads=8)
    except ImportError:
        app.run(host=host, port=port, threaded=True)


if __name__ == "__main__":
    main()
