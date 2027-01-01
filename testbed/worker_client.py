"""Trusted host client. Keep the instance outside every job and its environment."""
import http.client
import json
import re
import sys
from contextlib import closing
from urllib.parse import urlsplit


class WorkerError(Exception):
    def __init__(self, status):
        super().__init__("Worker request failed." if not status else f"Worker request failed (HTTP {status}).")
        self.status = status


class WorkerClient:
    def __init__(self, origin, token=None):
        parsed = urlsplit(origin)
        if (not parsed.hostname or parsed.username is not None or parsed.port == 0
                or not re.fullmatch(r"(?:http|https)://[A-Za-z0-9.-]+(?::[0-9]+)?", origin)
                or (parsed.scheme == "http" and parsed.hostname not in ("localhost", "127.0.0.1"))):
            raise ValueError("Use the lab HTTPS origin or the local offline demo.")
        self._origin = origin
        self._host = parsed.netloc
        self._connection = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        self._token = token
        self.rejected = False

    def post(self, path, body):
        if self.rejected:
            raise WorkerError(401)
        if not re.fullmatch(r"/api/worker/[a-z-]+", path):
            raise ValueError("Choose a worker operation.")
        headers = {"Origin": self._origin, "Content-Type": "application/json"}
        if self._token:
            headers["Authorization"] = "Bearer " + self._token
        try:
            with closing(self._connection(self._host, timeout=5)) as conn:
                conn.request("POST", path, json.dumps(body, allow_nan=False).encode(), headers)
                response = conn.getresponse()
                if response.status == 401 and self._token:
                    self.rejected = True
                if not 200 <= response.status < 300:
                    raise WorkerError(response.status)
                return json.loads(response.read())
        except (OSError, http.client.HTTPException, ValueError, RecursionError):
            raise WorkerError(None) from None

    def enroll(self, code, *, save=None):
        if sys.platform != "linux":
            raise RuntimeError("Enrollment requires a Linux host.")
        identity = self.post("/api/worker/enroll", {"code": code, "platform": "linux"})
        if (not isinstance(identity, dict) or not isinstance(identity.get("id"), str)
                or not re.fullmatch("[a-f0-9]{32}", identity["id"])
                or not isinstance(identity.get("token"), str)
                or not re.fullmatch("[A-Za-z0-9_-]{43}", identity["token"])):
            raise WorkerError(None)
        self._token = identity["token"]
        if save is not None:
            save(self._token)
        return identity["id"]

    def check_in(self, report):
        return self.post("/api/worker/check-in", report)
