"""Loopback account website. Separate from the operator's fixed-role server."""
import fcntl
import hmac
import html
import json
import math
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time
from contextlib import ExitStack, contextmanager
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

from . import linked_models, model_sources
from .accounts import Accounts
from .cognito import Cognito
from .conversations import ACCOUNT_LIMIT_BYTES, INSTALLATION_LIMIT_BYTES, Conversations, activate_tab
from .machine_pool import MachinePool
from .pool_jobs import PoolJobs, public_wait
from .plugin_ui import ASSETS, EXAMPLES, PLUGIN_ROLES, PluginHandler, RequestError, Session, UI, shared_catalog_root
from .plugin_uploads import publication


PUBLIC = {"/account.js": "text/javascript", "/account.css": "text/css", "/testbed.css": "text/css",
          "/session-warning.js": "text/javascript", "/session-warning.css": "text/css",
          "/arm.webp": "image/webp"}
DEMO_USERS = ("maya", "alex", "sam", "jo", "lee")
IDLE_TIMEOUT = 30 * 60
MAX_SESSION = 8 * 3600


@contextmanager
def private_visits(directory, offline_demo):
    """An exclusive directory lock survives until shutdown or process death."""
    prefix = "demo-visits-" if offline_demo else "lab-visits-"
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    marker = ".testbed-uploads-v1"
    directory.mkdir(mode=0o700, exist_ok=True)
    with publication(directory):
        # Serialize creation and discovery. A different listener may still be
        # serving the same installation, including in this process.
        for path in directory.iterdir():
            if (not re.fullmatch(prefix + "[0-9a-f]{32}", path.name)
                    or path.is_symlink() or not path.is_dir()
                    or (path / marker).is_symlink() or not (path / marker).is_file()):
                continue
            other = os.open(path, flags)
            try:
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                shutil.rmtree(path)
            except BlockingIOError:
                continue
            finally:
                os.close(other)
        root = directory / (prefix + secrets.token_hex(16))
        root.mkdir(mode=0o700)
        (root / marker).touch(exist_ok=False)
        lease = os.open(root, flags)
        fcntl.flock(lease, fcntl.LOCK_EX)
    try:
        yield root
    finally:
        try:
            with publication(directory):
                if os.path.samestat(os.fstat(lease), root.lstat()):
                    shutil.rmtree(root, ignore_errors=True)
        finally:
            os.close(lease)


class AccountServer(ThreadingHTTPServer):
    next_sweep = 0

    def __init__(self, *args):
        self.resources = ExitStack()
        self.session_lock = threading.RLock()
        self.sessions = {}
        self.closed = False
        super().__init__(*args)

    def server_close(self):
        super().server_close()
        with self.session_lock:
            self.closed = True
            tokens = list(self.sessions)
        for token in tokens:
            self.revoke(token)
        self.resources.close()

    def revoke(self, token):
        with self.session_lock:
            session = self.sessions.pop(token, None)
            if session:
                self.jobs.revoke(session)
                for ticket in list(session.run_leases):
                    self.history.release(session, ticket)
                for cancel in session.cancellations.values():
                    cancel.set()
        if session is not None:
            # Never wait for a client stalled in read_body. Its visit is no
            # longer reachable and the request will recheck before committing.
            if not session.lock.acquire(blocking=False):
                shutil.rmtree(session.root, ignore_errors=True)
                return
            try:
                self.clear_private_data(session)
            finally:
                session.lock.release()

    @staticmethod
    def clear_private_data(session):
        session.pending = session.review = session.trial = None
        session.models.clear()
        session.model_links.clear()
        session.checkpoints.clear()
        session.runs.clear()
        session.pool_requests.clear()
        shutil.rmtree(session.root, ignore_errors=True)

    def revoke_account(self, account_id):
        with self.session_lock:
            tokens = [token for token, visit in self.sessions.items() if visit.account_id == account_id]
        for token in tokens:
            self.revoke(token)

    def service_actions(self):
        # Also observe decisions made through the CLI or another lab listener.
        now = time.monotonic()
        if now < self.next_sweep:
            return
        self.next_sweep = now + 0.25
        with self.session_lock:
            visits = list(self.sessions.items())
        if not visits:
            return
        try:
            accounts = self.accounts.access_states()
        except sqlite3.Error:
            accounts = {}
        for token, session in visits:
            try:
                self.check_session(token, session)
            except RequestError:
                continue
            if not self.accounts.valid_access(session, accounts.get(session.account_id)):
                self.revoke(token)
        try:
            self.jobs.sweep()
        except sqlite3.Error:
            # Retry at the next sweep. Every worker request also checks access.
            pass

    def session_for(self, token):
        with self.session_lock:
            return self.sessions.get(token)

    def check_session(self, token, session, *, active=False):
        with self.session_lock:
            now = self.clock()
            if (self.sessions.get(token) is not session or now >= session.expires
                    or (not session.cancellations and now >= session.idle_until)):
                self.revoke(token)
                raise RequestError(401, "Sign in again.")
            if active:
                session.idle_until = now + IDLE_TIMEOUT
            deadline = session.expires if session.cancellations else min(session.idle_until, session.expires)
            return {"remaining": math.ceil(deadline - now),
                    "limit": "maximum" if deadline == session.expires else "idle"}

    @contextmanager
    def current_session(self, token, session):
        # Enter only after the store is ready so a waiting writer cannot
        # prevent sign-out, cancellation or expiry.
        with self.session_lock:
            self.check_session(token, session)
            yield


def session_page(page):
    page = page.replace("<head>", """<head>
<script src="/session-warning.js" defer></script>
<link rel="stylesheet" href="/session-warning.css">""")
    return page.replace("</header>", """</header>
<aside id="session-warning" role="alert" hidden>
  <span id="session-deadline"></span>
  <button id="stay-signed-in">Stay signed in</button>
</aside>""").encode()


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
    return session_page(page.replace("{{welcome}}", welcome).replace("{{badge}}", badge).replace("{{profiles}}", profiles))


def workspace_page(role, *, history=False):
    page = (UI / "plugins.html").read_text().replace("<body>", "<body data-account>")
    if history:
        # Register the sidebar before plugins.js starts the asynchronous session.
        init = '<script src="/plugins.js" defer></script>'
        page = page.replace(init, '<link rel="stylesheet" href="/conversations.css">\n'
                            '<script src="/conversations.js" defer></script>\n' + init)
        page = page.replace("<main>", '<main class="with-history">' + (UI / "conversations.html").read_text())
    page = page.replace("<!-- model links -->", (UI / "linked-models.html").read_text())
    trial = ("Trials and installation require an isolated worker." if role == "admin" else
             "The plugin must pass an isolated check before installation.")
    page = page.replace("<!-- account trial -->", f"<p>You can review the source here. {trial}</p>")
    hidden = ["operator"]
    if role != "admin":
        hidden.append("admin")
    if role == "user":
        hidden.append("reviewer")
    for section in hidden:
        page = re.sub(f"<!-- {section} -->.*?<!-- /{section} -->", "", page, flags=re.DOTALL)
    return session_page(page)


class AccountHandler(PluginHandler):
    workspace_session = None
    private_read = None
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
        if self.workspace_session and self.command == "POST" and self.path in (
                "/api/models", "/api/model-links", "/api/campaign", "/api/propose", "/api/rerun", "/api/workspace/chat",
                "/api/conversations/uploads", "/api/approve"):
            session = self.workspace_session[1]
            self.send_header("X-Conversation", session.conversation)
            self.send_header("X-Revision", str(session.revision))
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
        store = server.accounts.store_identity()
        account = server.accounts.identify(issuer, subject, username, email, authenticated)
        if not store or store != server.accounts.store_identity():
            raise RequestError(503, "Account information is unavailable.")
        if account["locked"]:
            raise RequestError(403, "Contact the operator to verify your authenticator.")
        fresh = (account["status"] == "approved" and account["access_changed"] is not None
                 and authenticated > account["access_changed"])
        role = account["role"] if fresh else None
        now = server.clock()
        session = Session(role, server.root / secrets.token_hex(16), now + MAX_SESSION)
        if server.chat_agent:
            session.chat = "Workspace chat"
        session.idle_until = now + IDLE_TIMEOUT
        session.account_id = account["id"]
        session.store = store
        session.identity = issuer, subject
        session.username = account["username"]
        session.revision = 0
        session.run_conversations = {}
        session.run_leases = {}
        session.tab = None
        session.tabs = {}
        session.version = account["version"]
        session.revoked_at = account["revoked_at"]
        token = secrets.token_urlsafe(32)
        with server.session_lock:
            if server.closed:
                raise RequestError(503, "Account website is closing.")
            server.sessions[token] = session
        if server.offline_demo:
            return self.send(200, {}, cookie=token)
        return self.redirect("/", token, "Strict")

    def route(self):
        try:
            self.account_route()
        except sqlite3.Error:
            self.error(503, "Account information is unavailable.")

    def check_access(self, token, session):
        self.server.accounts.get(session)
        self.server.check_session(token, session)

    def send(self, status, result, *args, **kwargs):
        if self.workspace_session:
            # Do not hold publication locks across socket writes.
            self.access.close()
        # Reading a profile or audit history may have waited for another writer.
        visit = self.workspace_session or self.private_read
        if visit and status < 400:
            self.check_access(*visit)
            if self.command == "POST":
                session = visit[1]
                if self.path == "/api/new-run":
                    session.revision = 0
                if self.path == "/api/models":
                    previous = session.draft
                    key = result["id"]
                    session.draft = dict(previous, models=[key])
                    try:
                        self.server.history.save(session, result["name"], policy=(result, self.upload))
                    except Exception:
                        session.draft = previous
                        session.models.pop(key, None)
                        raise
                    finally:
                        (session.root / (key + ".npz")).unlink(missing_ok=True)
                if self.path in ("/api/campaign", "/api/propose", "/api/rerun"):
                    session.draft = session.pending[2]
                    task = result.get("task") or {}
                    label = task.get("label") or task.get("instruction") or "Simulator task"
                    self.server.history.save(session, result["models"][0]["name"] + " · " + label, proposal=result)
                # Persist the exact reviewed inputs. Only project the response sent to the browser.
                if session.role != "admin":
                    from .pool_campaign import public_proposal
                    if self.path in ("/api/campaign", "/api/propose", "/api/rerun"):
                        result = public_proposal(result)
                    elif self.path == "/api/workspace/chat" and result.get("proposal"):
                        result = dict(result, proposal=public_proposal(result["proposal"]))
        return super().send(status, result, *args, **kwargs)

    def read_body(self, *args, **kwargs):
        data = super().read_body(*args, **kwargs)
        if self.workspace_session:
            # Authorization may have changed while we waited for an upload.
            token, session = self.workspace_session
            self.check_access(token, session)
            if self.path == "/api/models":
                self.access.enter_context(self.server.current_session(token, session))
                self.upload = data
        return data

    @contextmanager
    def publication_guard(self):
        # Take the catalog lock first, then serialize publication with account
        # changes on every listener and check for expiry or local sign-out.
        token, session = self.workspace_session
        with self.server.accounts.as_admin(session, write=True), self.server.current_session(token, session):
            yield

    def account_route(self):
        server = self.server
        if self.command == "POST" and self.path in ("/api/worker/enroll", "/api/worker/check-in",
                                                    "/api/worker/claim", "/api/worker/job"):
            if any(self.headers.get_all("Cookie", [])):
                return self.error(403, "Use a separate worker client.")
            auth = self.headers.get_all("Authorization", [])
            if self.path == "/api/worker/enroll":
                if auth:
                    return self.error(403, "Enrollment requires a one-time code.")
                return self.send(201, server.pool.enroll(self.read_json()))
            if len(auth) != 1:
                return self.error(401, "Worker authentication required.")
            if self.path == "/api/worker/job":
                # Authenticate before accepting a large report. Check again at commit.
                with server.accounts.connect() as db:
                    server.pool.authenticate(db, auth[0])
                data = json.loads(self.read_body(limit=17 * 1024**2).decode())
                if not isinstance(data, dict):
                    raise RequestError(400, "Expected an assignment event.")
                return self.send(200, server.jobs.event(auth[0], data))
            if self.path == "/api/worker/claim":
                return self.send(200, server.jobs.claim(auth[0], self.read_json()))
            return self.send(200, server.pool.check_in(auth[0], self.read_json(), observe=server.jobs.observe))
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

        session = server.session_for(cookie.value) if cookie else None
        if not session:
            return self.error(401, "Sign in first.")
        # Check the open page's session on polls too. Another tab may have
        # replaced the shared browser cookie with a different account.
        history_request = self.path.startswith("/api/conversations")
        # Browser download links cannot set a CSRF header. Only these exact
        # GETs may use just the session cookie, still checked against the owner.
        download = (self.command == "GET" and "X-CSRF-Token" not in self.headers and
                    re.fullmatch(r"/api/conversations/[\w-]+/runs/[0-9a-f]{32}/[1-9]\d*/(report|log-\d+)", self.path))
        if (self.command == "POST" or self.path == "/api/session-time" or history_request and not download) and not hmac.compare_digest(
                session.csrf.encode(), self.headers.get("X-CSRF-Token", "").encode()):
            return self.error(403, "Refresh this page to use the current session.")
        # Initial catalog requests and progress polling run without user input.
        passive = (self.path in ("/api/session-time", "/api/attacks", "/api/simulators", "/api/tasks", "/api/attack-types",
                                 "/api/plugins/trial")
                   or self.command == "GET" and (history_request or self.path in ("/api/models", "/api/session", "/api/admin/pool")
                                                or self.path.startswith("/api/runs/")))
        timing = server.check_session(cookie.value, session, active=not passive)
        # Local sign-out must still clear private work if the store is offline.
        if self.command == "POST" and self.path == "/api/end-session":
            if self.read_json():
                return self.error(400, "Sign out takes no settings.")
            server.revoke(cookie.value)
            logout = {"logout": server.cognito.logout} if server.cognito else {}
            return self.send(200, logout, cookie="")
        if self.command == "GET":
            self.private_read = cookie.value, session
        account = server.accounts.get(session)
        if self.path == "/api/session-time":
            if self.command == "POST":
                if self.read_json():
                    return self.error(400, "Session timing is controlled by the server.")
                server.accounts.get(session)
                timing = server.check_session(cookie.value, session, active=True)
            return self.send(200, timing)
        if self.command == "GET" and self.path == "/api/account":
            profile = {"username": account["username"], "email": account["email"],
                       "status": account["status"], "csrf": session.csrf}
            if session.role:
                profile["role"] = session.role
            if account["status"] == "rejected":
                profile["explanation"] = account["explanation"]
            return self.send(200, profile)
        if self.path in ("/admin/pool", "/admin/pool.js", "/admin/pool.css", "/api/admin/pool"):
            if session.role != "admin":
                return self.error(403, "Only an admin can do that.")
            if self.path == "/admin/pool" and self.command == "GET":
                page = (UI / "pool.html").read_text()
                badge = '<span class="agent-badge scripted">Offline demo</span>' if server.offline_demo else ""
                return self.send(200, session_page(page.replace("{{badge}}", badge)), kind="text/html; charset=utf-8")
            if self.command == "GET" and self.path in ("/admin/pool.js", "/admin/pool.css"):
                kind = "text/css" if self.path.endswith(".css") else "text/javascript"
                return self.send(200, (UI / Path(self.path).name).read_bytes(), kind=kind)
            if self.path == "/api/admin/pool":
                if self.command == "GET":
                    with server.accounts.as_admin(session) as db:
                        workers = server.pool.inventory(db)
                    return self.send(200, workers)
                result = server.pool.manage(session, server.current_session(cookie.value, session), self.read_json())
                self.private_read = cookie.value, session
                return self.send(*result)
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
            server.accounts.decide(session, decision, server.current_session(cookie.value, session))
            if decision["action"] in ("role", "suspend", "reinstate"):
                server.revoke_account(decision["id"])
            return self.send(200, {})
        if self.command == "POST" and self.path == "/api/request-access":
            request = self.read_json()
            server.accounts.request_access(session, request, server.current_session(cookie.value, session))
            return self.send(201, {"status": "pending"})
        if session.role not in PLUGIN_ROLES:
            return self.error(403, "Account approval required.")
        with session.lock, ExitStack() as self.access:
            self.workspace_session = cookie.value, session
            self.check_access(cookie.value, session)
            scope = shared_catalog_root.set(server.catalog_root)
            try:
                return self.workspace(session)
            except RequestError as error:
                if session.role != "admin" and public_wait(str(error)) != str(error):
                    raise RequestError(error.status, public_wait(str(error))) from None
                if error.status == 507:
                    # Chat and Advanced setup both edit the live tab before saving.
                    # Never forward a rejected message or approve an unsaved draft.
                    saved = (server.history.get(session, session.conversation, opening=True)
                             if session.revision else {"draft": {}, "messages": []})
                    session.draft = saved["draft"]
                    session.history = saved["messages"][-12:]
                    session.pending = session.chat_turn = None
                    session.assumptions.clear()
                    session.delegate.clear()
                    session.checkpoints.clear()
                    session.pending_link = False
                raise
            finally:
                self.workspace_session = None
                shared_catalog_root.reset(scope)
                with server.session_lock:
                    if server.sessions.get(cookie.value) is not session:
                        server.clear_private_data(session)

    def workspace(self, session):
        activate_tab(session, self.headers.get("X-Workspace-Tab"))
        if self.path in ("/api/models", "/api/model-links", "/api/campaign", "/api/propose", "/api/approve", "/api/rerun",
                         "/api/simulators", "/api/attacks", "/api/workspace/chat"):
            self.server.history.forget_deleted(session)
        if self.command == "POST" and self.path in (
                "/api/models", "/api/model-links", "/api/campaign", "/api/propose", "/api/approve",
                "/api/rerun", "/api/conversations/uploads"):
            self.server.history.check_edit(session, self.headers)
        if self.path == "/api/rerun" and self.command == "POST":
            from . import plugin_runs
            body = self.read_json()
            if set(body) != {"id"} or not isinstance(body["id"], str):
                raise RequestError(400, "Choose one saved run.")
            if session.checkpoints or session.chat_turn:
                raise RequestError(409, "Finish the current selection before reviewing a rerun.")
            session.pending = None
            saved = self.server.history.rerun(session, body["id"])
            selection = saved["selection"]
            proposal = plugin_runs.preview(self.server, session, selection, legacy="models" not in selection,
                                           metadata_only=True, saved=saved)
            session.assumptions.clear()
            session.delegate.clear()
            session.pending_link = False
            return self.send(200, proposal)
        if self.path == "/api/conversations/uploads":
            if self.command == "GET":
                return self.send(200, self.server.history.uploads(session))
            return self.send(200, self.server.history.reuse(session, self.read_json()))
        match = re.fullmatch(r"/api/conversations/([\w-]+)/(open|rename|delete)", self.path)
        if match and self.command == "POST":
            identity, action = match.groups()
            data = self.read_json()
            if action == "rename":
                return self.send(200, self.server.history.rename(session, identity, data))
            if action == "delete":
                self.server.history.delete(session, identity, data)
                if identity != session.conversation:
                    return self.send(200, {})
                identity = secrets.token_urlsafe()
                saved = {"id": identity, "draft": {}, "messages": [], "revision": 0}
            else:
                if data:
                    return self.error(400, "Open a saved conversation without changing it.")
                saved = self.server.history.get(session, identity, opening=True)
            session.pending = session.chat_turn = session.last_run = None
            session.checkpoints.clear()
            session.assumptions.clear()
            session.delegate.clear()
            session.pending_link = False
            session.conversation = identity
            session.revision = saved["revision"]
            session.draft = saved["draft"]
            session.history = saved["messages"][-12:]
            return self.send(200, saved)
        if self.path == "/api/workspace/chat" and self.command == "POST" and session.chat:
            from .workspace_chat import begin, finish
            body = self.read_json()
            self.server.history.check_edit(session, self.headers)
            try:
                pending = begin(session, body, named_models=self.server.named_models, history=self.server.history)
            except model_sources.SourceError as error:
                if not session.pending:
                    raise RequestError(400, str(error)) from None
                # The link failed validation before a chat turn or edit began.
                message = f"{error} Review the pending proposal or tell me what to change."
                return self.send(400, {"error": message, "preserve": True})

            def ask_agent(request):
                # Neither interpretation nor delegated selection may block cancellation.
                session.lock.release()
                try:
                    result = request(self.server.chat_agent)
                finally:
                    session.lock.acquire()
                self.check_access(*self.workspace_session)
                activate_tab(session, self.headers.get("X-Workspace-Tab"))
                if session.chat_turn is not pending:
                    raise RequestError(409, "This message was superseded.")
                self.server.history.check_edit(session, self.headers)
                return result

            try:
                turn = finish(self.server, session, body, ask_agent(pending), metadata_only=True, planner=ask_agent)
            finally:
                if session.chat_turn is pending:
                    session.chat_turn = None
            # Resolving a linked model in finish can outlast this visit.
            self.check_access(*self.workspace_session)
            if "message" in body:
                self.server.history.save(session, "", message=body["message"], reply=turn["reply"],
                                         proposal=turn.get("proposal"))
            elif "upload" in body:
                model = session.models[body["upload"]]
                action = "Selected " if "manifest" in model else "Uploaded "
                self.server.history.save(session, model["name"], message=action + model["name"],
                                         reply=turn["reply"], upload=True, proposal=turn.get("proposal"))
            turn["linked"] = [session.models[key] for key in session.draft.get("models", [])
                              if key in session.model_links]
            return self.send(200, turn)
        if self.command == "GET":
            route, _, query = self.path.partition("?")
            if route == "/api/conversations":
                term = parse_qs(query).get("q", [""])[0]
                return self.send(200, self.server.history.recent(session, term))
            if route == "/api/conversations/storage":
                return self.send(200, self.server.history.storage(session))
            match = re.fullmatch(r"/api/conversations/([\w-]+)/runs/([0-9a-f]{32})(/.*)?", self.path)
            if match:
                from . import pool_campaign
                return pool_campaign.serve(self, session, *match.groups())
            if self.path.startswith("/api/conversations/"):
                return self.send(200, self.server.history.get(session, self.path.removeprefix("/api/conversations/")))
            if self.path == "/attack-catalog.js" and session.role != "admin":
                return self.error(403, "Only an admin can do that.")
            if self.path in ("/plugins.html", "/plugin-zip.js", "/plugin-guides.js") and session.role == "user":
                return self.error(403, "Only an admin or moderator can add plugins.")
            asset = "plugins.html" if self.path == "/workspace" else self.path.removeprefix("/")
            if asset == "plugins.html":
                page = workspace_page(session.role, history=self.path == "/workspace")
                return self.send(200, page, kind=ASSETS[asset])
            if self.path in ("/conversations.js", "/conversations.css"):
                kind = "text/css" if asset.endswith(".css") else "text/javascript"
                return self.send(200, (UI / asset).read_bytes(), kind=kind)
            if asset in ASSETS:
                return self.send(200, (UI / asset).read_bytes(), kind=ASSETS[asset])
        if self.path == "/api/session":
            if self.command == "POST" and self.read_json():
                return self.error(400, "Session settings are controlled by the server.")
            profile = session.profile()
            if session.tab:
                profile["active_run"] = next((key for key in session.cancellations
                                              if session.run_conversations.get(key) == session.conversation), None)
            if session.last_run in session.pool_requests:
                profile["last_run"] = session.last_run
            if session.trial:
                ticket, package = session.trial
                profile["plugin_trial"] = {key: package[key] for key in ("kind", "name", "digest")}
                profile["plugin_trial"]["id"] = ticket
            if session.role == "admin":
                profile["worker_block"] = self.worker_block
            return self.send(200, dict(profile, revision=session.revision,
                                       offline_demo=self.server.offline_demo, checkpoints=linked_models.checkpoints(session),
                                       named_models=list(self.server.named_models)))
        if self.path == "/api/model-links" and self.command == "POST":
            data = self.read_json()
            result = linked_models.select(self.server, session, data)
            self.check_access(*self.workspace_session)
            if "model" in result:
                model = result["model"]
                # An update already rebound this model and its task pairings in place.
                if model["id"] not in session.draft.get("models", []):
                    session.draft["models"] = [model["id"]]
                self.server.history.save(session, model["name"], message=data.get("message"))
            return self.send(200, result)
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
        if self.path == "/api/plugins/trial" and self.command == "POST":
            from .plugin_trials import poll
            if session.role not in ("admin", "moderator"):
                return self.error(403, "Only an admin or moderator can install a plugin.")
            return self.send(*poll(self, session, self.read_json()))
        if self.path in EXAMPLES or self.path in ("/api/plugins/attack", "/api/plugins/simulator",
                                                  "/api/plugins/discard", "/api/plugins/enable"):
            return self.authorized(session)
        if self.path == "/api/models" or self.path.startswith("/api/runs/"):
            return self.authorized(session)
        return self.error(404, "Unknown operation.")

    def approve_preview(self, session, ticket, summary):
        # Tests can supply an offline worker with no files, jobs or executable
        # plugin code. Neither website launched by the CLI has this fixture.
        server = self.server
        if not server.offline_demo or server.demo_worker is None:
            from .pool_campaign import TEST_UNAVAILABLE
            return self.error(503, self.worker_block if session.role == "admin" else TEST_UNAVAILABLE)
        try:
            for model in summary["models"]:
                if "manifest" in model:
                    model_sources.recheck(model["manifest"], metadata=server.model_metadata)
        except ValueError:
            session.pending = None
            return self.error(409, "A reviewed model changed or is no longer public. Review the selection again.")
        combinations = sum(not pair.get("reason") for pair in summary["pairs"])
        self.check_access(*self.workspace_session)
        with server.current_session(*self.workspace_session), server.history.approval(session, ticket, combinations):
            session.pending = None
            cancel = session.cancellations[ticket] = threading.Event()
            state = session.runs[ticket] = {"status": "running", "results": []}

        def run():
            try:
                server.demo_worker(summary, cancel)
                status = "complete"
            except Exception:
                status = "failed"
            with server.session_lock:
                session.cancellations.pop(ticket, None)
                server.history.release(session, ticket)
                session.idle_until = server.clock() + IDLE_TIMEOUT
                state["status"] = "cancelled" if cancel.is_set() else status

        threading.Thread(target=run, daemon=True).start()
        return self.send(202, {"id": ticket})


def make_account_server(state_dir, port=8765, *, offline_demo=False, cognito=None, clock=time.monotonic,
                        demo_worker=None, model_metadata=None, named_models=None, pool_profiles=None,
                        llm_config=None, account_limit_bytes=ACCOUNT_LIMIT_BYTES,
                        installation_limit_bytes=INSTALLATION_LIMIT_BYTES):
    if demo_worker is not None and not offline_demo:
        raise ValueError("Worker fixtures require the offline demo.")
    if offline_demo == (cognito is not None):
        raise ValueError("Configure Cognito or explicitly choose the offline demo.")
    if model_metadata is not None and not offline_demo:
        raise ValueError("Model fixtures require the offline demo.")
    if offline_demo and model_metadata is None:
        model_metadata = {}.__getitem__
    from .pool_campaign import profiles
    from .plugin_references import shared_references
    approved = profiles(pool_profiles)
    references = shared_references((pool_profiles or {}).get("references", []), model_metadata)
    catalog_links = linked_models.catalog(named_models)
    provider = None if offline_demo else Cognito(cognito)
    catalog = Path(state_dir) / ("demo-catalog" if offline_demo else "lab-catalog")
    if catalog.is_symlink():
        raise ValueError("Choose a private catalog without symbolic links.")
    accounts = Accounts(state_dir, offline_demo)
    server = AccountServer(("127.0.0.1", port), AccountHandler)
    from .workspace_chat import account_provider
    server.chat_agent = account_provider(llm_config, offline_demo=offline_demo)
    server.clock = clock
    server.demo_worker = demo_worker
    server.model_metadata = model_metadata
    server.pool_profiles = approved
    server.named_models = catalog_links
    server.cognito = provider
    server.accounts = accounts
    server.references = references
    try:
        server.history = Conversations(state_dir, offline_demo, account_limit_bytes, installation_limit_bytes)
        server.pool = MachinePool(accounts, clock)
        server.jobs = PoolJobs(server, IDLE_TIMEOUT)
        server.root = server.resources.enter_context(private_visits(Path(state_dir) / "sessions", offline_demo))
    except Exception:
        server.server_close()
        raise
    server.catalog_root = catalog
    server.offline_demo = offline_demo
    return server
