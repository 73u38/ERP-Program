"""Shared test setup: every test file gets its own temporary database."""
import os
import sys
import tempfile
import time

TMP = tempfile.mkdtemp(prefix="erp_test_")
os.environ["ERP_DATA_DIR"] = TMP
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))

import app as app_module  # noqa: E402
from core import totp_at  # noqa: E402

_PASSED = [0]


def make_client(demo=False):
    app = app_module.create_app(demo=demo)
    app.testing = True
    return app.test_client()


class Api:
    """Tiny JSON client that remembers the login token."""

    def __init__(self, client, username=None, password=None):
        self.c = client
        self.token = None
        if username:
            self.login(username, password)

    def login(self, username, password):
        r = self.c.post("/api/login", json=dict(username=username, password=password))
        assert r.status_code == 200, r.get_json()
        self.token = r.get_json()["token"]
        return self

    def _h(self):
        return {"Authorization": "Bearer " + self.token} if self.token else {}

    def get(self, url, status=200):
        r = self.c.get(url, headers=self._h())
        assert r.status_code == status, (url, r.status_code, r.get_json())
        return r.get_json()

    def post(self, url, data=None, status=200):
        r = self.c.post(url, json=data or {}, headers=self._h())
        assert r.status_code == status, (url, r.status_code, r.get_json())
        return r.get_json()

    def put(self, url, data=None, status=200):
        r = self.c.put(url, json=data or {}, headers=self._h())
        assert r.status_code == status, (url, r.status_code, r.get_json())
        return r.get_json()


def otp_now(secret):
    return totp_at(secret, int(time.time() // 30))


def ok(msg):
    _PASSED[0] += 1
    print("  ✔", msg)


def done(name):
    print(f"{name}: {_PASSED[0]} checks passed")
