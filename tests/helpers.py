"""Plain test helpers (no pytest fixtures) shared by the suite."""

from __future__ import annotations

import base64
import json
import time
from pathlib import Path

import requests


def make_jwt(exp: int | None = None, **claims) -> str:
    """Build an unsigned JWT-shaped token (only the payload is ever decoded)."""
    payload = {"exp": exp if exp is not None else int(time.time()) + 3600}
    payload.update(claims)
    encoded = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ).rstrip(b"=").decode("ascii")
    return f"header.{encoded}.signature"


def write_cookies(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


class FakeResponse:
    """Minimal requests.Response stand-in used across unit/integration tests."""

    def __init__(self, *, status_code=200, json_data=None, text="", headers=None, lines=None):
        self.status_code = status_code
        self._json_data = json_data
        self.text = text
        self.headers = headers or {"Content-Type": "application/json"}
        self._lines = lines or []
        self.closed = False
        self.raise_for_status_called = False

    def json(self):
        if self._json_data is None:
            raise ValueError("No JSON body")
        return self._json_data

    def iter_lines(self, decode_unicode=False):
        for line in self._lines:
            yield line

    def raise_for_status(self):
        self.raise_for_status_called = True
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"HTTP {self.status_code}")

    def close(self):
        self.closed = True


class BlockedSession:
    """requests.Session replacement that refuses every network request."""

    def __init__(self):
        self.headers = {}
        self.cookies = {}
        self.verify = None

    def request(self, *args, **kwargs):
        raise AssertionError(f"Blocked live HTTP request: {args!r}")

    def get(self, *args, **kwargs):
        raise AssertionError(f"Blocked live HTTP GET: {args!r}")

    def post(self, *args, **kwargs):
        raise AssertionError(f"Blocked live HTTP POST: {args!r}")

    def close(self):
        pass
