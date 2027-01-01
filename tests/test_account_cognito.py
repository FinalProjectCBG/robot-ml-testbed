"""Hosted login with the provider network boundary redirected to a loopback fixture."""
import base64
import hashlib
import http.client
import json
import threading
import time
import urllib.parse as url
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from test_account_access import account_site  # noqa: F401
from test_plugin_sessions import Client


CONFIG = {"origin": "https://lab.example.test", "pool_id": "us-east-1_Example",
          "domain_prefix": "testbed", "client_id": "exampleclient", "totp_required": True}


class LabClient(Client):
    def request(self, path, body=None, **headers):
        return super().request(path, body, **{"Host": "lab.example.test", "Origin": "https://lab.example.test",
                                              **headers})


def test_hosted_login_uses_only_configured_addresses_and_browser_bound_pkce(account_site):
    client = LabClient(account_site(cognito=CONFIG))
    assert client.request("/auth/login", Host="attacker.invalid")[0] == 403
    assert client.request("/api/demo-login", {"username": "maya"})[0] in (401, 403, 404)
    assert client.request("/auth/login")[0] == 303
    target = url.urlsplit(client.headers["Location"])
    assert (target.scheme, target.netloc, target.path) == (
        "https", "testbed.auth.us-east-1.amazoncognito.com", "/oauth2/authorize")
    params = url.parse_qs(target.query)
    assert params["prompt"] == ["login"]
    assert params["redirect_uri"] == ["https://lab.example.test/auth/callback"]
    assert params["response_type"] == ["code"] and params["client_id"] == ["exampleclient"]
    assert params["scope"] == ["openid email"] and params["code_challenge_method"] == ["S256"]
    assert len(params["code_challenge"][0]) == 43 and "code_verifier" not in params
    assert len(params["nonce"][0]) >= 32 and len(params["state"][0]) >= 32
    assert params["nonce"] != params["state"] and params["state"][0] not in client.cookie
    for flag in ("Secure", "HttpOnly", "SameSite=Lax", "Path=/"):
        assert flag in client.headers["Set-Cookie"]
    assert client.headers["Referrer-Policy"] == "no-referrer"
    assert client.headers["Cache-Control"] == "no-store"


@pytest.fixture
def provider(monkeypatch):
    # Only the network boundary is redirected. Exchange a real PKCE verifier and signed
    # ID token. No AWS request, static private key or logging of query strings.
    signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    key = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(signer.public_key()))
    claims = {}
    exchanges = []

    class HostedPage(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def respond(self, body):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def do_POST(self):
            assert self.path == "/oauth2/token"
            data = url.parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
            verifier = data.pop("code_verifier")[0]
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
            assert challenge == params["code_challenge"][0]
            assert data == {"code": ["from-provider"], "grant_type": ["authorization_code"],
                            "redirect_uri": ["https://lab.example.test/auth/callback"], "client_id": ["exampleclient"]}
            exchanges.append(True)
            now = int(time.time())
            identity = {"iss": "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_Example",
                        "sub": "stable-id", "cognito:username": "maya", "email": "maya@example.test",
                        "email_verified": True, "role": "admin", "cognito:groups": ["admin"],
                        "token_use": "id", "aud": "exampleclient", "nonce": params["nonce"][0],
                        "auth_time": now, "iat": now, "exp": now + 600, **claims}
            token = jwt.encode(identity, signer, algorithm="RS256", headers={"kid": "current"})
            self.respond({"id_token": token})

        def do_GET(self):
            assert self.path == start.expected_jwks
            self.respond({"keys": [{"kid": "current", "alg": "RS256", "use": "sig", **key, **start.jwk}]})

    # urllib reads connection class attributes when it builds an opener, even for HTTP.
    class LocalConnection(http.client.HTTPConnection):
        def __init__(self, host, **options):
            assert host in ("testbed.auth.us-east-1.amazoncognito.com", "cognito-idp.us-east-1.amazonaws.com")
            super().__init__(*site.server_address, timeout=5)

    def start(client, *, expected_pool=CONFIG["pool_id"], **changes):
        assert client.request("/auth/login")[0] == 303
        start.expected_jwks = f"/{expected_pool}/.well-known/jwks.json"
        params.update(url.parse_qs(url.urlsplit(client.headers["Location"]).query))
        claims.clear()
        claims.update(changes)
        return "/auth/callback?" + url.urlencode({"code": "from-provider", "state": params["state"][0]})

    params = {}
    start.exchanges = exchanges
    start.jwk = {}
    monkeypatch.setattr(http.client, "HTTPSConnection", LocalConnection)
    with ThreadingHTTPServer(("127.0.0.1", 0), HostedPage) as site:
        threading.Thread(target=site.serve_forever, args=(0.05,), daemon=True).start()
        yield start
        site.shutdown()


def test_signed_identity_reaches_the_request_page_without_importing_provider_roles(account_site, provider):
    demo = Client(account_site(offline_demo=True))
    demo.request("/api/demo-login", {"username": "maya"})
    demo.request("/api/account")
    assert demo.request("/api/request-access", {"reason": "Example test"})[0] == 201
    client = LabClient(account_site(cognito=CONFIG))
    callback = provider(client)
    challenge_cookie = client.cookie
    assert client.request(callback)[0] == 303
    assert client.headers["Location"] == "/"
    assert "Secure" in client.headers["Set-Cookie"] and "SameSite=Strict" in client.headers["Set-Cookie"]
    assert client.cookie != challenge_cookie
    status, profile = client.request("/api/account")
    assert status == 200 and profile == {"username": "maya", "email": "maya@example.test",
                                         "csrf": client.csrf, "status": "applicant"}
    assert client.request("/api/session", {})[0] == 403
    assert client.request("/api/request-access", {"reason": "Study robot arms"})[0] == 201
    recreated = LabClient(client.url)
    assert recreated.request(provider(recreated, sub="recreated-id"))[0] == 303
    assert recreated.request("/api/account")[1]["status"] == "applicant"
    original = LabClient(client.url)
    assert original.request(provider(original))[0] == 303
    assert original.request("/api/account")[1]["status"] == "pending"


def test_rejects_any_identity_missing_verified_fresh_cognito_claims(account_site, provider):
    base = account_site(cognito=CONFIG)
    now = int(time.time())
    for claim, value in (
        ("email_verified", False), ("email_verified", "true"), ("email", " "), ("email", None),
        ("cognito:username", []), ("sub", ""), ("token_use", "access"), ("nonce", "different"),
        ("iss", "https://other.invalid"), ("aud", ["exampleclient", "another"]), ("aud", "different"),
        ("auth_time", None), ("auth_time", now - 3600), ("auth_time", now + 60),
        ("iat", None), ("iat", now + 600), ("exp", None), ("exp", now - 1),
    ):
        client = LabClient(base)
        status, response = client.request(provider(client, **{claim: value}))
        assert status == 400, claim
        assert "from-provider" not in str(response) and "maya@example.test" not in str(response)
        assert client.request("/api/account")[0] == 401


def test_a_callback_is_browser_bound_short_lived_and_single_use(account_site, provider, monkeypatch):
    base = account_site(cognito=CONFIG)
    first, other = LabClient(base), LabClient(base)
    callback = provider(first)
    assert other.request(callback)[0] == 400
    assert first.request(callback + "&state=other")[0] == 400
    assert first.request(callback)[0] == 400
    assert first.request(provider(first).partition("&state=")[0] + "&state=forged")[0] == 400
    assert first.request(provider(first) + "&role=admin")[0] == 400
    expired = provider(first)
    later = time.time() + 300
    # PyJWT checks the real UTC wall clock. Only advance the clock for the expired attempt.
    with monkeypatch.context() as clock:
        clock.setattr(time, "time", lambda: later)
        assert first.request(expired)[0] == 400
    assert provider.exchanges == []
    callback = provider(first)
    cookie = first.cookie
    assert first.request(callback)[0] == 303
    assert other.request(callback, Cookie=cookie)[0] == 400
    assert len(provider.exchanges) == 1


def test_shared_startup_requires_operator_confirmed_totp_and_an_https_lab_origin(account_site):
    with pytest.raises(ValueError):
        account_site(cognito=CONFIG, offline_demo=True)
    for override in ({"totp_required": False}, {"totp_required": "true"},
                     {"origin": "http://lab.example.test"}, {"origin": "https://host.invalid/path"},
                     {"origin": "https://guest@lab.example.test"}, {"pool_id": "invalid"},
                     {"client_id": ""}, {"domain_prefix": "attacker.invalid/path"},
                     {"provider": "offline"}):
        with pytest.raises(ValueError):
            account_site(cognito={**CONFIG, **override})
    with pytest.raises(ValueError):
        account_site(cognito={k: v for k, v in CONFIG.items() if k != "totp_required"})


def test_only_a_cognito_signing_key_can_verify_the_provider_response(account_site, provider):
    base = account_site(cognito=CONFIG)
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    for override in (json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(other.public_key())),
                     {"kid": "different"}, {"use": "enc"}, {"alg": "RS512"}):
        provider.jwk = override
        client = LabClient(base)
        assert client.request(provider(client))[0] == 400
        assert client.request("/api/account")[0] == 401


def test_an_unavailable_provider_fails_closed_without_leaking_callback_data(account_site, provider, monkeypatch,
                                                                          capsys):
    def unavailable(*args, **kwargs):
        raise OSError("sensitive provider error")

    monkeypatch.setattr(http.client, "HTTPSConnection", unavailable)
    client = LabClient(account_site(cognito=CONFIG))
    status, page = client.request(provider(client))
    assert status == 503 and "Sign-in unavailable" in page
    assert "Offline demo" not in page
    captured = capsys.readouterr()
    for message in ("sensitive provider error", "from-provider"):
        assert message not in page and message not in captured.err and message not in captured.out
    assert client.request("/api/demo-login", {"username": "maya"})[0] in (401, 403, 404)
    assert client.request("/api/account")[0] == 401


def test_the_operator_starts_a_hosted_site_with_no_demo_choices(tmp_path):
    import subprocess
    import sys

    config = tmp_path / "pool.json"
    config.write_text(json.dumps(CONFIG))
    args = [sys.executable, "-u", "scripts/account_ui.py", "--cognito", str(config),
            "--state-dir", str(tmp_path), "--port", "0"]
    with subprocess.Popen(args, stdout=subprocess.PIPE, text=True) as server:
        try:
            line = server.stdout.readline()
            assert line.startswith("Account website at http://127.0.0.1:")
            assert "Open https://lab.example.test/" in line and "demo" not in line.lower()
            assert Client(line.split()[3]).request("/")[0] == 403
            client = LabClient(line.split()[3])
            status, page = client.request("/")
            assert status == 200 and "Cognito" in page and "authenticator" in page
            assert "Offline demo" not in page and "demo-user" not in page and "maya@example.test" not in page
            assert client.request("/auth/login")[0] == 303
        finally:
            server.terminate()


def test_hosted_sign_out_revokes_the_session_before_cognito_logout(account_site, provider):
    client = LabClient(account_site(cognito=CONFIG))
    assert client.request(provider(client))[0] == 303
    assert client.request("/api/account")[0] == 200
    previous = client.cookie
    assert client.request("/api/end-session", {}, **{"X-CSRF-Token": ""})[0] == 403
    status, result = client.request("/api/end-session", {})
    assert status == 200
    assert "Secure" in client.headers["Set-Cookie"] and "Max-Age=0" in client.headers["Set-Cookie"]
    assert client.request("/api/account", Cookie=previous)[0] == 401
    target = url.urlsplit(result["logout"])
    assert (target.scheme, target.netloc, target.path) == (
        "https", "testbed.auth.us-east-1.amazoncognito.com", "/logout")
    assert url.parse_qs(target.query) == {"client_id": ["exampleclient"], "logout_uri": ["https://lab.example.test/"]}
