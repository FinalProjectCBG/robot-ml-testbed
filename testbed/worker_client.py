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

    def post(self, path, body):
        if not re.fullmatch(r"/api/worker/[a-z-]+", path):
            raise ValueError("Choose a worker operation.")
        headers = {"Origin": self._origin, "Content-Type": "application/json"}
        if self._token:
            headers["Authorization"] = "Bearer " + self._token
        try:
            with closing(self._connection(self._host, timeout=5)) as conn:
                conn.request("POST", path, json.dumps(body, allow_nan=False).encode(), headers)
                response = conn.getresponse()
                if not 200 <= response.status < 300:
                    raise WorkerError(response.status)
                return json.loads(response.read())
        except (OSError, http.client.HTTPException, ValueError, RecursionError):
            raise WorkerError(None) from None

    def enroll(self, code):
        if sys.platform != "linux":
            raise RuntimeError("Enrollment requires a Linux host.")
        identity = self.post("/api/worker/enroll", {"code": code, "platform": "linux"})
        self._token = identity["token"]
        return identity["id"]

    def check_in(self, report):
        return self.post("/api/worker/check-in", report)
