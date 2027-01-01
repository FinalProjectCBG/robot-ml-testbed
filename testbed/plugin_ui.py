"""Private, loopback-only plugin workflow. No access to the single-operator chat routes."""
import hmac
import io
import json
import secrets
import threading
import time
import zipfile
from contextlib import nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, field
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


# Per-request location for declarative edits. Neither a demo nor a lab may
# publish into the operator checkout or the other installation's catalog.
shared_catalog_root = ContextVar("shared_catalog_root", default=None)

PLUGIN_ROLES = ("user", "moderator", "admin")
UI = Path(__file__).resolve().parent / "ui"
ASSETS = {"plugins.html": "text/html", "plugins.js": "text/javascript", "plugins.css": "text/css",
          "attack-catalog.js": "text/javascript", "workspace-chat.js": "text/javascript",
          "plugin-zip.js": "text/javascript", "plugin-uploads.js": "text/javascript", "replay.css": "text/css",
          "replay.js": "text/javascript", "scene.js": "text/javascript", "vendor/three.js": "text/javascript",
          "testbed.css": "text/css", "plugin-models.js": "text/javascript", "plugin-guides.js": "text/javascript"}
EXAMPLES = {
    "/api/examples/angle-offset.zip": ("examples/plugin-website/angle-offset",
                                       ("manifest.json", "vulnerability.json", "offset.py")),
    "/api/examples/grid-world.zip": ("examples/simulators/grid-world", ("manifest.json", "grid_world.py")),
    "/api/examples/mujoco-scenes.zip": ("simulators/mujoco", ("manifest.json", "start.sh", "mujoco_arm.py",
                                                              "mujoco_arm.xml", "long_arm.xml")),
}


def example_zip(folder, names):
    """Package only the listed source files from the checkout."""
    root = UI.parents[1] / folder
    buffer = io.BytesIO()
    try:
        with zipfile.ZipFile(buffer, "w") as bundle:
            for name in names:
                path = root / name
                if path.resolve() != path or not path.is_file():
                    raise RequestError(404, "Example file unavailable.")
                source = path.read_bytes()
                if folder == "simulators/mujoco" and name == "manifest.json":
                    # Keep the installed simulator and its downloadable example side by side.
                    manifest = json.loads(source)
                    manifest["name"] = "mujoco-scenes"
                    manifest["scenes"] = [scene for scene in manifest["scenes"] if scene["file"] in names]
                    source = json.dumps(manifest, indent=2) + "\n"
                bundle.writestr(zipfile.ZipInfo(name), source)
    except (OSError, TypeError, ValueError):
        raise RequestError(404, "Example file unavailable.") from None
    return buffer.getvalue()


@dataclass
class Session:
    role: str
    root: Path
    expires: float
    lock: threading.RLock = field(default_factory=threading.RLock, repr=False)
    csrf: str = field(default_factory=secrets.token_urlsafe, repr=False)
    conversation: str = field(default_factory=secrets.token_urlsafe)
    last_run: str = None
    chat: str = None
    chat_turn: object = None
    draft: dict = field(default_factory=dict)
    pending_link: bool = False
    history: list = field(default_factory=list)
    assumptions: dict = field(default_factory=dict)
    delegate: set = field(default_factory=set)
    review: dict = None
    trial: tuple = None

    last_check: dict = None
    pending: tuple = None
    runs: dict = field(default_factory=dict)
    pool_requests: dict = field(default_factory=dict, repr=False)
    cancellations: dict = field(default_factory=dict)
    models: dict = field(default_factory=dict)
    registered: dict = field(default_factory=dict, repr=False)
    model_links: dict = field(default_factory=dict, repr=False)
    checkpoints: dict = field(default_factory=dict, repr=False)

    def profile(self):
        from .plugin_uploads import attack_models

        with self.lock:
            return {"chat": self.chat, "role": self.role, "csrf": self.csrf, "conversation": self.conversation,
                    "attack_models": attack_models() if self.role in ("admin", "moderator") else {},
                    "active_run": next((key for key in self.runs if key in self.cancellations), None),
                    "max_timeout_seconds": threading.TIMEOUT_MAX}


class RequestError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class PluginHandler(BaseHTTPRequestHandler):
    secure_cookie = False
    worker_block = None
    publication_guard = nullcontext

    def log_message(self, format, *args):
        pass

    def send(self, status, result, cookie=None, kind="application/json"):
        data = result if isinstance(result, bytes) else json.dumps(result).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; "
                         "object-src 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(data)))
        if cookie is not None:
            end = "" if cookie else "; Max-Age=0"
            secure = "; Secure" if self.secure_cookie else ""
            self.send_header("Set-Cookie", f"{self.cookie_name}={cookie}; Path=/; HttpOnly; SameSite=Strict{secure}{end}")
        self.end_headers()
        self.wfile.write(data)

    def error(self, status, message):
        self.send(status, {"error": message})

    @property
    def cookie_name(self):
        return f"testbed_{self.server.server_port}"

    def read_body(self, limit=8192, kind="application/json"):
        if self.headers.get_content_type() != kind:
            raise RequestError(415, f"Expected {kind}.")
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or "Transfer-Encoding" in self.headers:
            raise RequestError(400, "Supply one content length.")
        length = int(lengths[0])
        if not 0 <= length <= limit:
            raise RequestError(413, "Request too large.")
        data = self.rfile.read(length)
        if len(data) != length:
            raise RequestError(400, "Incomplete request.")
        return data

    def read_json(self):
        body = json.loads(self.read_body().decode())
        if not isinstance(body, dict):
            raise RequestError(400, "Expected a JSON object.")
        return body

    def valid_site(self):
        host = self.headers.get("Host")
        port = self.server.server_port
        origins = self.headers.get_all("Origin", [])
        return (host in (f"127.0.0.1:{port}", f"localhost:{port}") and len(self.headers.get_all("Host")) == 1
                and ((self.command != "POST" and not origins) or origins == [f"http://{host}"]))

    def do_GET(self):
        if not self.valid_site():
            return self.error(403, "Use this website's own address.")
        try:
            self.route()
        except RequestError as exc:
            self.error(exc.status, str(exc))
        except (CookieError, ValueError, RecursionError):
            self.error(400, "Invalid request.")

    do_POST = do_GET

    def route(self):
        asset = "plugins.html" if self.path == "/" else self.path.removeprefix("/")
        if self.command == "GET" and asset in ASSETS:
            return self.send(200, (UI / asset).read_bytes(), kind=ASSETS[asset])
        cookie = SimpleCookie(self.headers.get("Cookie", "")).get(self.cookie_name)
        token = cookie.value if cookie else ""
        server = self.server
        starting = self.path == "/api/session" and self.command == "POST"
        if starting and self.read_json():
            return self.error(400, "Session settings are controlled by the server.")
        now = time.monotonic()
        with server.session_lock:
            if starting:
                server.sessions = {k: s for k, s in server.sessions.items() if s.expires > now}
            session = server.sessions.get(token)
            if starting and not session:
                token = secrets.token_urlsafe(32)
                session = Session(server.role, server.root / secrets.token_hex(16), now + server.session_seconds)
                session.chat = server.chat_label
                from .named_models import add_to_session
                add_to_session(session, server.model_catalog)
                server.sessions[token] = session
        if starting:
            return self.send(200, session.profile(), cookie=token)
        if not session:
            return self.error(401, "Start a new session.")
        with session.lock:
            with server.session_lock:
                if server.sessions.get(token) is not session or time.monotonic() >= session.expires:
                    return self.error(401, "Start a new session.")
            if self.command == "POST" and not hmac.compare_digest(
                    session.csrf.encode(), self.headers.get("X-CSRF-Token", "").encode()):
                return self.error(403, "Refresh this page to use the current session.")
            if self.path.startswith("/api/admin/") and session.role != "admin":
                return self.error(403, "Only an admin can do that.")
            if self.path in ("/api/new-run", "/api/end-session") and self.command == "POST" and self.read_json():
                return self.error(400, "This operation takes no settings.")
            if self.path == "/api/end-session" and self.command == "POST":
                for event in session.cancellations.values():
                    event.set()
                with server.session_lock:
                    server.sessions.pop(token, None)
                return self.send(200, {}, cookie="")
            if self.path != "/api/workspace/chat" or self.command != "POST":
                return self.authorized(session)
            from .workspace_chat import begin, finish
            body = self.read_json()
            pending = begin(session, body)
        # A slow provider must never block cancellation, another turn or the progress poll.
        result = pending(server.chat_agent)
        with session.lock:
            with server.session_lock:
                if server.sessions.get(token) is not session or time.monotonic() >= session.expires:
                    return self.error(401, "Start a new session.")
            if session.chat_turn is not pending:
                return self.error(409, "This message was superseded.")
            session.chat_turn = None
            self.send(200, finish(server, session, body, result))

    def discard_review(self, session):
        if session.trial:
            self.server.jobs.cancel(session, session.trial[0])
            session.trial = None
        session.review = None

    def authorized(self, session):
        if self.command == "GET" and self.path == "/api/attack-types":
            from . import attack_types
            return self.send(200, attack_types.read())
        if self.command == "POST" and self.path == "/api/admin/attack-types":
            from . import attack_types
            return self.send(200, attack_types.update(self.read_json(), self.publication_guard()))
        if self.command == "GET" and self.path == "/api/admin/attacks":
            from .attack_catalog import catalog
            return self.send(200, catalog())
        if self.command == "POST" and self.path == "/api/admin/attacks/download":
            from .attack_catalog import package
            selection = self.read_json()
            if set(selection) != {"model_type", "name", "digest"} or not all(
                    isinstance(value, str) and value for value in selection.values()):
                return self.error(400, "Select a package in the attack catalog.")
            try:
                data = package(**selection)
            except ValueError:
                return self.error(409, "Package changed or unavailable. Reopen the catalog to load current entries.")
            return self.send(200, data, kind="application/zip")
        if self.command == "GET" and self.path in EXAMPLES:
            if session.role not in ("admin", "moderator"):
                return self.error(403, "Only an admin or moderator can download plugin examples.")
            return self.send(200, example_zip(*EXAMPLES[self.path]), kind="application/zip")
        if self.path == "/api/machines":
            return self.machines(session)
        from . import plugin_runs
        if self.path in ("/api/propose", "/api/campaign") and self.command == "POST":
            session.chat_turn = None
            return plugin_runs.propose(self, session)
        if self.path == "/api/campaign/discard" and self.command == "POST":
            selection = self.read_json()
            # A delayed edit must never revoke the next proposal.
            if session.pending and selection == {"id": session.pending[0]}:
                session.pending = None
                session.chat_turn = None
            return self.send(200, {})
        if self.path == "/api/approve" and self.command == "POST":
            if session.chat_turn:
                return self.error(409, "Wait for the current message before approving.")
            return plugin_runs.approve(self, session)
        if self.path.startswith("/api/runs/") and self.path.endswith("/cancel") and self.command == "POST":
            return plugin_runs.cancel_run(self, session, self.path.removeprefix("/api/runs/").removesuffix("/cancel"))
        if self.path.startswith("/api/runs/") and self.command == "GET":
            return plugin_runs.run_status(self, session, self.path.removeprefix("/api/runs/"))
        if self.path == "/api/models":
            from .plugin_models import model_catalog
            return model_catalog(self, session)
        if self.path == "/api/session" and self.command == "GET":
            return self.send(200, session.profile())
        if self.path == "/api/new-run" and self.command == "POST":
            if session.cancellations and not self.worker_block:
                return self.error(409, "Finish or cancel the current test before starting a new run.")
            session.pending = None
            session.chat_turn = None
            session.last_run = None
            session.history.clear()
            session.checkpoints.clear()
            session.assumptions.clear()
            session.delegate.clear()
            session.draft.clear()
            session.pending_link = False
            session.conversation = secrets.token_urlsafe()
            return self.send(200, session.profile())
        if self.path == "/api/tasks" and self.command == "POST":
            from .plugin_tasks import task_catalog
            return self.send(200, task_catalog(self.read_json()))
        if self.path in ("/api/simulators", "/api/attacks"):
            from .plugin_presets import simulator_catalog
            settings = self.read_json() if self.command == "POST" else {}
            model = {}
            if "model" in settings:
                identity = settings.pop("model")
                model = session.models.get(identity) if isinstance(identity, str) else None
                if not model:
                    return self.error(404, "Select a model from this session.")
            model_type = model.get("model_type", "control-policy")
            simulators = simulator_catalog(model_type, model.get("required_inputs", ()), model.get("joint_count"))
            if self.path == "/api/simulators" and not settings:
                return self.send(200, simulators)
            simulator = settings.pop("simulator", None) if self.command == "POST" else "mock-sim"
            if (self.path != "/api/attacks" or set(settings) - {"environment", "environments", "task", "tasks", "one_run_task", "reference"}
                    or not isinstance(simulator, str) or simulator not in simulators):
                return self.error(400, "Choose an available simulator for this model.")
            return self.send(200, plugin_runs.attack_catalog(simulator, model, settings, self.server.references,
                                                             metadata_only=bool(self.worker_block)))
        if self.path.startswith("/api/plugins/") and self.command == "POST":
            if session.role not in ("admin", "moderator"):
                return self.error(403, "Only an admin or moderator can install a plugin.")
            if self.path in ("/api/plugins/attack", "/api/plugins/simulator"):
                from .plugin_uploads import ZIP_LIMIT, review
                self.discard_review(session)
                try:
                    kind = self.path.rsplit("/", 1)[-1]
                    session.review = review(self.read_body(ZIP_LIMIT, "application/zip"), kind)
                    if self.worker_block:
                        from .plugin_trials import describe
                        describe(self.server, session.review, admin=session.role == "admin")
                except ValueError:
                    return self.error(400, "Choose a valid plugin ZIP with a manifest and source.")
                return self.send(200, session.review)
            if self.path in ("/api/plugins/environment", "/api/plugins/task"):
                if session.role != "admin":
                    return self.error(403, "Only admins may add named environments or tasks.")
                from .plugin_presets import review_data
                self.discard_review(session)
                try:
                    kind = self.path.rsplit("/", 1)[-1]
                    session.review = review_data(self.read_body(), kind)
                except (ValueError, TypeError, OverflowError):
                    return self.error(400, f"Select a valid {kind} file for an installed simulator.")
                return self.send(200, session.review)
            if self.path in ("/api/plugins/discard", "/api/plugins/enable"):
                if not session.review or self.read_json() != {"digest": session.review["digest"]}:
                    return self.error(409, "Review the current upload in this session first.")
                if self.path == "/api/plugins/discard":
                    self.discard_review(session)
                    return self.send(200, {})
                if session.review["kind"] in ("environment", "task") and session.role != "admin":
                    return self.error(403, "Only admins may add named environments or tasks.")
                if self.worker_block and session.review["kind"] not in ("environment", "task"):
                    from .plugin_trials import submit
                    return self.send(202, submit(self.server, session))
                from .plugin_uploads import enable
                approved, session.review = session.review, None
                try:
                    if approved["kind"] in ("environment", "task"):
                        from .plugin_presets import enable_data
                        installed = enable_data(approved, self.publication_guard())
                    else:
                        installed = enable(approved)
                except ValueError:
                    return self.error(400, "Plugin validation failed. Check the source, settings and dependencies.")
                except OSError:
                    return self.error(409, "Cannot install in this checkout. Check the plugin folder and permissions.")
                return self.send(201, installed)
        self.error(404, "Unknown operation.")


    def machines(self, session):
        """A connection check only. Never show the host, SSH command or error output."""
        machines = self.server.machines
        if self.command == "GET":
            return self.send(200, {"allowed": sorted(machines), "last": session.last_check})
        settings = self.read_json()
        if set(settings) != {"machine"} or not isinstance(settings["machine"], str):
            return self.error(400, "Choose one registered machine.")
        name = settings["machine"]
        if name not in machines:
            return self.error(404, "That machine is unavailable.")
        session.last_check = {"machine": name, "status": machines[name].check()["status"]}
        self.send(200, session.last_check)


def make_plugin_server(role, root, port=8765, *, session_seconds=8 * 3600, machines=None, model_catalog=None,
                       llm_config=None):
    if role not in PLUGIN_ROLES:
        raise ValueError("Select user, moderator or admin.")
    from .named_models import registrations
    models, references = registrations(model_catalog, machines or {})
    server = ThreadingHTTPServer(("127.0.0.1", port), PluginHandler)
    server.root = Path(root)
    server.machines = dict(machines or {})
    server.model_catalog = models
    server.references = references
    from .workspace_chat import provider
    server.chat_agent, server.chat_label = provider(llm_config)
    server.role = role
    server.session_lock = threading.Lock()
    server.session_seconds = session_seconds
    server.sessions = {}
    return server
