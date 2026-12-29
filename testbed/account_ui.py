"""Loopback account website. Separate from the operator's fixed-role server."""
import hmac
import html
import re
import secrets
import sqlite3
import threading
import time
from contextlib import ExitStack
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from pathlib import Path

from .accounts import Accounts
from .cognito import Cognito
from .plugin_ui import ASSETS, EXAMPLES, PLUGIN_ROLES, PluginHandler, RequestError, Session, UI, shared_catalog_root


PUBLIC = {"/account.js": "text/javascript", "/account.css": "text/css", "/testbed.css": "text/css",
          "/arm.webp": "image/webp"}
DEMO_USERS = ("maya", "alex", "sam", "jo", "lee")


def account_page(offline_demo, admin=False):
    page = (UI / ("account-admin.html" if admin else "account.html")).read_text()
    badge = profiles = ""
    welcome = ("Sign in or create an account with Amazon Cognito. "
               "You’ll need a verified email and an authenticator app.")
    if offline_demo:
        welcome = ("Choose a demo profile to request access or check an existing request. "
                   "This demo only uses fictional accounts.")
        badge = '<span class="agent-badge scripted" id="demo">Offline demo</span>'
        choices = "".join(f'<option value="{user}">{user} · {user}@example.test</option>' for user in DEMO_USERS)
        profiles = f"""<form id="choose" hidden>
            <label for="demo-user">Demo account</label>
            <select id="demo-user" required><option value="">Select a profile</option>{choices}</select>
            <button id="demo-continue">Continue</button></form>"""
    return page.replace("{{welcome}}", welcome).replace("{{badge}}", badge).replace("{{profiles}}", profiles).encode()


def workspace_page(role):
    page = (UI / "plugins.html").read_text().replace("<body>", "<body data-account>")
    hidden = ["operator"]
    if role != "admin":
        hidden.append("admin")
    if role == "user":
        hidden.append("reviewer")
    for section in hidden:
        page = re.sub(f"<!-- {section} -->.*?<!-- /{section} -->", "", page, flags=re.DOTALL)
    return page.encode()


class AccountHandler(PluginHandler):
    workspace_session = None
    worker_block = "An isolated worker is required to run tests, try plugins or enable them."

    def valid_site(self):
        if self.server.offline_demo:
            return super().valid_site()
        origin = self.server.cognito.origin
        origins = self.headers.get_all("Origin", [])
        return (self.headers.get_all("Host", []) == [origin.removeprefix("https://")]
                and ((self.command != "POST" and not origins) or origins == [origin]))

    @property
    def secure_cookie(self):
        return not self.server.offline_demo

    @property
    def cookie_name(self):
        return super().cookie_name if self.server.offline_demo else "__Host-testbed"

    def end_headers(self):
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def redirect(self, target, token, policy):
        self.send_response(303)
        self.send_header("Location", target)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Set-Cookie", f"{self.cookie_name}={token}; Path=/; HttpOnly; Secure; SameSite={policy}")
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def sign_in(self, issuer, subject, username, email, authenticated):
        server = self.server
        account = server.accounts.identify(issuer, subject, username, email)
        if account["locked"]:
            raise RequestError(403, "Contact the operator to verify your authenticator.")
        if account["revoked_at"] and authenticated <= account["revoked_at"]:
            raise RequestError(403, "Your access changed. Start a new sign-in.")
        fresh = (account["status"] == "approved" and account["access_changed"] is not None
                 and authenticated > account["access_changed"])
        role = account["role"] if fresh else None
        session = Session(role, server.root / secrets.token_hex(16), time.monotonic() + 8 * 3600)
        session.account_id = account["id"]
        session.version = account["version"]
        session.revoked_at = account["revoked_at"]
        token = secrets.token_urlsafe(32)
        with server.session_lock:
            server.sessions[token] = session
        if server.offline_demo:
            return self.send(200, {}, cookie=token)
        return self.redirect("/", token, "Strict")

    def route(self):
        try:
            self.account_route()
        except sqlite3.Error:
            self.error(503, "Account information is unavailable.")

    def checked_account(self, session):
        account = self.server.accounts.get(session.account_id)
        if account["locked"] or session.revoked_at != account["revoked_at"]:
            raise RequestError(401, "Your access has changed. Sign in again.")
        if session.role and (account["status"] != "approved" or session.role != account["role"]
                             or session.version != account["version"]):
            raise RequestError(401, "Your access has changed. Sign in again.")
        return account

    def check_workspace(self):
        token, session = self.workspace_session
        with self.server.session_lock:
            if self.server.sessions.get(token) is not session or session.expires <= time.monotonic():
                raise RequestError(401, "Sign in again.")
        self.checked_account(session)

    def read_body(self, *args, **kwargs):
        data = super().read_body(*args, **kwargs)
        if self.workspace_session:
            # Authorization may have changed while we waited for an upload.
            self.check_workspace()
            _, session = self.workspace_session
            if session.role == "admin" and self.path in ("/api/admin/attack-types", "/api/plugins/enable"):
                # Serialize publication with role changes, including in another server.
                self.access.enter_context(self.server.accounts.as_admin(session, write=True))
        return data

    def account_route(self):
        server = self.server
        cookie = SimpleCookie(self.headers.get("Cookie", "")).get(self.cookie_name)
        if self.command == "GET" and server.cognito:
            if self.path == "/auth/login":
                return self.redirect(*server.cognito.begin(), "Lax")
            if self.path.startswith("/auth/callback?"):
                try:
                    identity = server.cognito.finish(cookie.value if cookie else "", self.path.partition("?")[2])
                    return self.sign_in(*identity)
                except RequestError as error:
                    title = "Sign-in unavailable" if error.status == 503 else "Sign-in could not be verified"
                    page = f"""<!doctype html><meta charset="utf-8"><title>{title}</title>
                        <link rel="stylesheet" href="/testbed.css"><link rel="stylesheet" href="/account.css">
                        <main><section><h2>{title}</h2>
                        <p>Use a verified email and a fresh login with your authenticator app.</p>
                        <a href="{html.escape(server.cognito.logout)}">Sign out of Cognito and try again</a>
                        <a href="/">Return to the testbed</a></section></main>"""
                    return self.send(error.status, page.encode(), kind="text/html; charset=utf-8")
        if self.command == "GET" and self.path in PUBLIC:
            return self.send(200, (UI / self.path[1:]).read_bytes(), kind=PUBLIC[self.path])
        if self.command == "GET" and self.path == "/":
            return self.send(200, account_page(server.offline_demo), kind="text/html; charset=utf-8")
        if self.command == "POST" and self.path == "/api/demo-login" and server.offline_demo:
            started = time.time()
            data = self.read_json()
            if set(data) != {"username"} or data["username"] not in DEMO_USERS:
                return self.error(400, "Choose an offline profile.")
            name = data["username"]
            return self.sign_in("urn:testbed:offline", name, name, name + "@example.test", started)

        with server.session_lock:
            session = server.sessions.get(cookie.value) if cookie else None
        if not session or session.expires <= time.monotonic():
            return self.error(401, "Sign in first.")
        account = self.checked_account(session)
        if self.command == "POST" and not hmac.compare_digest(
                session.csrf.encode(), self.headers.get("X-CSRF-Token", "").encode()):
            return self.error(403, "Refresh this page to use the current session.")
        if self.command == "GET" and self.path == "/api/account":
            profile = {"username": account["username"], "email": account["email"],
                       "status": account["status"], "csrf": session.csrf}
            if session.role:
                profile["role"] = session.role
            if account["status"] == "rejected":
                profile["explanation"] = account["explanation"]
            return self.send(200, profile)
        if self.command == "GET" and self.path in ("/admin/accounts", "/admin/accounts.js", "/admin/accounts.css"):
            if session.role != "admin":
                return self.error(403, "Only an admin can do that.")
            if self.path == "/admin/accounts":
                return self.send(200, account_page(server.offline_demo, admin=True), kind="text/html; charset=utf-8")
            suffix = Path(self.path).suffix
            kind = "text/css" if suffix == ".css" else "text/javascript"
            return self.send(200, (UI / ("account-admin" + suffix)).read_bytes(), kind=kind)
        if self.command == "GET" and self.path == "/api/admin/accounts":
            return self.send(200, server.accounts.review(session))
        if self.command == "POST" and self.path == "/api/admin/accounts":
            decision = self.read_json()
            with server.session_lock:
                if server.sessions.get(cookie.value) is not session or session.expires <= time.monotonic():
                    return self.error(401, "Sign in again.")
                server.accounts.decide(session, decision)
            return self.send(200, {})
        if self.command == "POST" and self.path == "/api/end-session":
            if self.read_json():
                return self.error(400, "Sign out takes no settings.")
            with server.session_lock:
                server.sessions.pop(cookie.value, None)
            logout = {"logout": server.cognito.logout} if server.cognito else {}
            return self.send(200, logout, cookie="")
        if self.command == "POST" and self.path == "/api/request-access":
            server.accounts.request_access(session.account_id, self.read_json(), time.time())
            return self.send(201, {"status": "pending"})
        if session.role not in PLUGIN_ROLES:
            return self.error(403, "Account approval required.")
        with session.lock, ExitStack() as self.access:
            self.workspace_session = cookie.value, session
            self.check_workspace()
            scope = shared_catalog_root.set(server.catalog_root)
            try:
                return self.workspace(session)
            finally:
                self.workspace_session = None
                shared_catalog_root.reset(scope)

    def workspace(self, session):
        if self.command == "GET":
            if self.path == "/attack-catalog.js" and session.role != "admin":
                return self.error(403, "Only an admin can do that.")
            if self.path in ("/plugins.html", "/plugin-zip.js", "/plugin-guides.js") and session.role == "user":
                return self.error(403, "Only an admin or moderator can add plugins.")
            asset = "plugins.html" if self.path == "/workspace" else self.path.removeprefix("/")
            if asset == "plugins.html":
                return self.send(200, workspace_page(session.role), kind=ASSETS[asset])
            if asset in ASSETS:
                return self.send(200, (UI / asset).read_bytes(), kind=ASSETS[asset])
        if self.path == "/api/session":
            if self.command == "POST" and self.read_json():
                return self.error(400, "Session settings are controlled by the server.")
            return self.send(200, dict(session.profile(), worker_block=self.worker_block,
                                       offline_demo=self.server.offline_demo))
        # Never dispatch an unlisted operation to the private operator website.
        if self.path == "/api/new-run" and self.command == "POST":
            if self.read_json():
                return self.error(400, "This operation takes no settings.")
            return self.authorized(session)
        if self.path.startswith("/api/admin/") or self.path in ("/api/plugins/environment", "/api/plugins/task"):
            if session.role != "admin":
                return self.error(403, "Only an admin can do that.")
        if self.path in ("/api/attack-types", "/api/admin/attacks", "/api/admin/attacks/download", "/api/admin/attack-types"):
            return self.authorized(session)
        if self.path in ("/api/simulators", "/api/attacks", "/api/tasks", "/api/plugins/task", "/api/plugins/environment"):
            return self.authorized(session)
        if self.path in ("/api/propose", "/api/campaign", "/api/campaign/discard", "/api/approve"):
            return self.authorized(session)
        if self.path in EXAMPLES or self.path in ("/api/plugins/attack", "/api/plugins/simulator",
                                                  "/api/plugins/discard", "/api/plugins/enable"):
            return self.authorized(session)
        if self.path == "/api/models" or self.path.startswith("/api/runs/"):
            return self.authorized(session)
        return self.error(404, "Unknown operation.")


def make_account_server(state_dir, port=8765, *, offline_demo=False, cognito=None):
    if offline_demo == (cognito is not None):
        raise ValueError("Configure Cognito or explicitly choose the offline demo.")
    provider = None if offline_demo else Cognito(cognito)
    accounts = Accounts(state_dir, offline_demo)
    server = ThreadingHTTPServer(("127.0.0.1", port), AccountHandler)
    server.cognito = provider
    server.accounts = accounts
    server.references = ()
    server.root = Path(state_dir) / "sessions"
    server.catalog_root = Path(state_dir) / ("demo-catalog" if offline_demo else "lab-catalog")
    server.offline_demo = offline_demo
    server.session_lock = threading.Lock()
    server.sessions = {}
    return server
