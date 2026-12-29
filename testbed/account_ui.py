"""Loopback account website. Separate from the operator's fixed-role server."""
import hmac
import secrets
import sqlite3
import threading
import time
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from pathlib import Path

from .accounts import Accounts
from .plugin_ui import PluginHandler, Session, UI


PUBLIC = {"/account.js": "text/javascript", "/account.css": "text/css", "/testbed.css": "text/css",
          "/arm.webp": "image/webp"}
DEMO_USERS = ("maya", "alex", "sam", "jo", "lee")


class AccountHandler(PluginHandler):
    def route(self):
        try:
            self.account_route()
        except sqlite3.Error:
            self.error(503, "Account information is unavailable.")

    def account_route(self):
        server = self.server
        if self.command == "GET" and self.path in PUBLIC:
            return self.send(200, (UI / self.path[1:]).read_bytes(), kind=PUBLIC[self.path])
        if self.command == "GET" and self.path == "/":
            page = (UI / "account.html").read_text()
            choices = "".join(f'<option value="{user}">{user} · {user}@example.test</option>' for user in DEMO_USERS)
            return self.send(200, page.replace("{{choices}}", choices).encode(), kind="text/html; charset=utf-8")
        if self.command == "POST" and self.path == "/api/demo-login" and server.offline_demo:
            data = self.read_json()
            if set(data) != {"username"} or data["username"] not in DEMO_USERS:
                return self.error(400, "Choose an offline profile.")
            name = data["username"]
            session = Session(None, server.root / secrets.token_hex(16), time.monotonic() + 8 * 3600)
            account = server.accounts.identify("urn:testbed:offline", name, name, name + "@example.test")
            session.account_id = account["id"]
            token = secrets.token_urlsafe(32)
            with server.session_lock:
                server.sessions[token] = session
            return self.send(200, {}, cookie=token)

        cookie = SimpleCookie(self.headers.get("Cookie", "")).get(self.cookie_name)
        with server.session_lock:
            session = server.sessions.get(cookie.value) if cookie else None
        if not session or session.expires <= time.monotonic():
            return self.error(401, "Sign in first.")
        account = server.accounts.get(session.account_id)
        if self.command == "POST" and not hmac.compare_digest(
                session.csrf.encode(), self.headers.get("X-CSRF-Token", "").encode()):
            return self.error(403, "Refresh this page to use the current session.")
        if self.command == "GET" and self.path == "/api/account":
            return self.send(200, {"username": account["username"], "email": account["email"],
                                   "status": account["status"], "csrf": session.csrf})
        if self.command == "POST" and self.path == "/api/end-session":
            if self.read_json():
                return self.error(400, "Sign out takes no settings.")
            with server.session_lock:
                server.sessions.pop(cookie.value, None)
            return self.send(200, {}, cookie="")
        if self.command == "POST" and self.path == "/api/request-access":
            server.accounts.request_access(session.account_id, self.read_json(), time.time())
            return self.send(201, {"status": "pending"})
        return self.error(403, "Account approval required.")


def make_account_server(state_dir, port=8765, *, offline_demo=False):
    if not offline_demo:
        raise ValueError("Configure Cognito or explicitly choose the offline demo.")
    accounts = Accounts(state_dir, offline_demo)
    server = ThreadingHTTPServer(("127.0.0.1", port), AccountHandler)
    server.accounts = accounts
    server.root = Path(state_dir) / "sessions"
    server.offline_demo = offline_demo
    server.session_lock = threading.Lock()
    server.sessions = {}
    return server
