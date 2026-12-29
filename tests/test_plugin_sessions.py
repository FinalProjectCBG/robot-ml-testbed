"""Exercise the plugin website through its loopback website. Each client has its own cookie jar."""
import http.client
import json
import threading
from http.cookies import SimpleCookie

import pytest


class Client:
    def __init__(self, url):
        self.url = url
        self.cookie = self.csrf = ""

    def request(self, path, body=None, **headers):
        conn = http.client.HTTPConnection(self.url.split("://")[1], timeout=10)
        data = json.dumps(body).encode() if body is not None else None
        options = {"Origin": self.url, "Cookie": self.cookie, "X-CSRF-Token": self.csrf,
                   "Content-Type": "application/json", **headers}
        conn.request("POST" if data is not None else "GET", path, data, options)
        response = conn.getresponse()
        self.headers = response.headers
        if "Set-Cookie" in self.headers:
            self.cookie = SimpleCookie(self.headers["Set-Cookie"]).output(header="").strip().split(";")[0]
        raw = response.read()
        conn.close()
        payload = json.loads(raw) if self.headers["Content-Type"].startswith("application/json") else raw.decode()
        if isinstance(payload, dict) and "csrf" in payload:
            self.csrf = payload["csrf"]
        return response.status, payload


@pytest.fixture
def plugin_site(tmp_path):
    from testbed.plugin_ui import make_plugin_server
    servers = []

    def start(role="user", **options):
        server = make_plugin_server(role, tmp_path / "private", port=0, **options)
        servers.append(server)
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        return f"http://127.0.0.1:{server.server_port}"

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_the_server_alone_selects_the_role(plugin_site):
    user, admin = Client(plugin_site()), Client(plugin_site("admin"))
    assert user.request("/api/session")[0] == 401
    assert user.request("/api/session", {"role": "admin"})[0] == 400
    status, profile = user.request("/api/session", {}, **{"X-Role": "admin"})
    assert status == 200 and profile["role"] == "user"
    assert "HttpOnly" in user.headers["Set-Cookie"] and "SameSite=Strict" in user.headers["Set-Cookie"]
    assert user.csrf and user.request("/api/session") == (200, profile)
    assert user.headers["Cache-Control"] == "no-store"
    assert user.request("/api/admin/plugins", {"role": "admin"})[0] == 403
    assert user.request("/api/admin/plugins")[0] == 403
    assert admin.request("/api/session", {})[1]["role"] == "admin"
    assert user.request("/api/session", Cookie=admin.cookie)[0] == 401


def test_private_conversations_survive_refresh_and_end_independently(plugin_site):
    base = plugin_site()
    first, second = Client(base), Client(base)
    a = first.request("/api/session", {})[1]
    b = second.request("/api/session", {})[1]
    assert a["conversation"] != b["conversation"] and a["csrf"] != b["csrf"]
    assert first.request("/api/session", {}) == (200, a)
    status, new = first.request("/api/new-run", {})
    assert status == 200 and new["conversation"] != a["conversation"]
    assert second.request("/api/session") == (200, b)
    stale = Client(base)
    stale.cookie, stale.csrf = first.cookie, first.csrf
    assert first.request("/api/end-session", {})[0] == 200
    assert "Max-Age=0" in first.headers["Set-Cookie"]
    assert stale.request("/api/session")[0] == 401
    assert stale.request("/api/new-run", {})[0] == 401
    assert stale.request("/runs/1/report.json")[0] == 401
    assert second.request("/api/session") == (200, b)
    expired = Client(plugin_site(session_seconds=0))
    assert expired.request("/api/session", {})[0] == 200
    assert expired.request("/api/session")[0] == 401


def test_writes_require_same_origin_and_proof_from_the_current_session(plugin_site):
    base = plugin_site()
    client, other = Client(base), Client(base)
    for origin in ("", "null", "http://localhost:1", "https://example.invalid"):
        assert client.request("/api/session", {}, Origin=origin)[0] == 403
    assert client.request("/api/session", {}, Host="example.invalid")[0] == 403
    assert client.request("/api/session", {}, **{"Content-Type": "text/plain"})[0] == 415
    assert client.request("/api/session", [1])[0] == 400
    assert client.request("/api/session", {"path": "x" * 32000})[0] == 413
    profile = client.request("/api/session", {})[1]
    other.request("/api/session", {})
    assert client.request("/api/new-run", {}, Origin="https://example.invalid")[0] == 403
    for csrf in ("", other.csrf, "forged"):
        assert client.request("/api/new-run", {}, **{"X-CSRF-Token": csrf})[0] == 403
        assert client.request("/api/end-session", {}, **{"X-CSRF-Token": csrf})[0] == 403
    assert client.request("/api/new-run", {"role": "admin"})[0] == 400
    assert client.request("/api/session") == (200, profile)
    for path in ("/api/agent-llm", "/api/message", "/api/command", "/api/fetch", "/api/tools"):
        assert client.request(path, {"command": "test", "path": "/tmp", "role": "admin"})[0] in (400, 403, 404)
    assert client.request("/runs/1/../../config/agent-llm.json")[0] == 404


def test_operator_starts_a_private_admin_site_explicitly(tmp_path):
    import subprocess
    import sys

    args = ["scripts/chat_ui.py", "--plugin-role", "admin", "--port", "0", "--out", str(tmp_path)]
    with subprocess.Popen([sys.executable, "-u", *args], stdout=subprocess.PIPE, text=True) as server:
        try:
            line = server.stdout.readline()
            assert line.startswith("Chat UI at http://127.0.0.1:")
            admin = Client(line.split()[3])
            assert admin.request("/api/session", {})[1]["role"] == "admin"
            assert admin.request("/api/agent-llm")[0] == 404
            assert admin.request("/api/command", {"command": "ls"})[0] == 404
        finally:
            server.terminate()


def test_moderator_can_start_a_session_but_cannot_access_admin_routes(tmp_path):
    import subprocess
    import sys

    args = ["scripts/chat_ui.py", "--plugin-role", "moderator", "--port", "0", "--out", str(tmp_path)]
    with subprocess.Popen([sys.executable, "-u", *args], stdout=subprocess.PIPE, text=True) as server:
        try:
            line = server.stdout.readline()
            assert line.startswith("Chat UI at http://127.0.0.1:")
            moderator = Client(line.split()[3])
            assert moderator.request("/api/session", {})[1]["role"] == "moderator"
            assert moderator.request("/api/new-run", {})[1]["role"] == "moderator"
            assert moderator.request("/api/admin/plugins", {"role": "admin"})[0] == 403
            assert moderator.request("/api/admin/plugins")[0] == 403
        finally:
            server.terminate()
