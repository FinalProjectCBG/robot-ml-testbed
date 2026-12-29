"""Cognito user pool public client. Login state and the PKCE verifier stay on the server."""
import base64
import hashlib
import hmac
import http.client
import json
import re
import secrets
import threading
import time
from dataclasses import dataclass
from urllib.parse import parse_qs, urlencode

import jwt

from .plugin_ui import RequestError


@dataclass
class Login:
    started: float
    state: str
    nonce: str
    verifier: str


class Cognito:
    def __init__(self, config):
        # Cognito doesn't attest TOTP enrollment in a standard ID-token claim.
        # Require the operator to verify pool-wide TOTP with no bypass before startup.
        patterns = {"origin": r"https://[a-z0-9][a-z0-9.-]*(?::[0-9]{1,5})?",
                    "domain_prefix": r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?",
                    "pool_id": r"[a-z]{2}(?:-[a-z]+)+-[0-9]+_[A-Za-z0-9]+",
                    "client_id": r"[A-Za-z0-9]{1,128}"}
        if (not isinstance(config, dict) or set(config) != {*patterns, "totp_required"}
                or config["totp_required"] is not True
                or not all(isinstance(config[k], str) and re.fullmatch(pattern, config[k])
                           for k, pattern in patterns.items())):
            raise ValueError("Supply the HTTPS lab origin and a Cognito pool configured for mandatory TOTP.")
        self.origin = config["origin"]
        region = config["pool_id"].split("_")[0]
        self.domain = f'{config["domain_prefix"]}.auth.{region}.amazoncognito.com'
        self.key_host = f"cognito-idp.{region}.amazonaws.com"
        self.keys_path = f'/{config["pool_id"]}/.well-known/jwks.json'
        self.issuer = f'https://{self.key_host}/{config["pool_id"]}'
        self.client_id = config["client_id"]
        self.callback = self.origin + "/auth/callback"
        logout = urlencode({"client_id": self.client_id, "logout_uri": self.origin + "/"})
        self.logout = f"https://{self.domain}/logout?{logout}"
        self.pending = {}
        self.lock = threading.Lock()

    def begin(self):
        now = time.time()
        login = Login(now, secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(48))
        browser = secrets.token_urlsafe(32)
        with self.lock:
            self.pending = {k: v for k, v in self.pending.items() if v.started > now - 300}
            self.pending[browser] = login
        challenge = base64.urlsafe_b64encode(hashlib.sha256(login.verifier.encode()).digest()).rstrip(b"=")
        query = urlencode({"client_id": self.client_id, "redirect_uri": self.callback, "response_type": "code",
                           "scope": "openid email", "code_challenge": challenge, "code_challenge_method": "S256",
                           "nonce": login.nonce, "state": login.state, "prompt": "login"})
        return f"https://{self.domain}/oauth2/authorize?{query}", browser

    def finish(self, browser, query):
        with self.lock:
            login = self.pending.pop(browser, None)
        if not login or time.time() - login.started >= 300:
            raise RequestError(400, "Start a new sign-in.")
        try:
            params = parse_qs(query, strict_parsing=True, keep_blank_values=True, max_num_fields=2)
            state, = params["state"]
            code, = params["code"]
            if not hmac.compare_digest(state, login.state) or not code or len(code) > 2048:
                raise ValueError
            form = {"client_id": self.client_id, "redirect_uri": self.callback, "grant_type": "authorization_code",
                    "code": code, "code_verifier": login.verifier}
            token = _request(self.domain, "/oauth2/token", form)["id_token"]
            header = jwt.get_unverified_header(token)
            keys = jwt.PyJWKSet.from_dict(_request(self.key_host, self.keys_path))
            key = keys[header["kid"]]
            if key.public_key_use != "sig" or key.algorithm_name != "RS256":
                raise ValueError
            required = ["iss", "sub", "aud", "exp", "iat", "auth_time", "token_use", "nonce",
                        "cognito:username", "email", "email_verified"]
            claims = jwt.decode(token, key.key, algorithms=["RS256"], issuer=self.issuer, audience=self.client_id,
                                options={"require": required, "strict_aud": True})
            if (claims["token_use"] != "id" or claims["nonce"] != login.nonce
                    or claims["email_verified"] is not True
                    or not all(type(claims[field]) is int for field in ("auth_time", "iat", "exp"))
                    or not int(login.started) <= claims["auth_time"] <= claims["iat"]
                    or not all(isinstance(claims[field], str) and claims[field].strip()
                               for field in ("sub", "cognito:username", "email"))):
                raise ValueError
            # Both this browser's login and the provider authentication must follow
            # any grant of access. A delayed callback cannot upgrade an old login.
            return (self.issuer, claims["sub"], claims["cognito:username"], claims["email"],
                    min(login.started, claims["auth_time"]))
        except (http.client.HTTPException, OSError):
            raise RequestError(503, "Sign-in is unavailable.") from None
        except (KeyError, TypeError, ValueError, OverflowError, jwt.PyJWTError):
            raise RequestError(400, "Could not verify this sign-in.") from None


def _request(host, path, form=None):
    connection = http.client.HTTPSConnection(host, timeout=5)
    try:
        if form:
            connection.request("POST", path, urlencode(form), {"Content-Type": "application/x-www-form-urlencoded"})
        else:
            connection.request("GET", path)
        response = connection.getresponse()
        if response.status != 200:
            raise RequestError(503, "Sign-in is unavailable.")
        return json.loads(response.read(65536))
    finally:
        connection.close()
