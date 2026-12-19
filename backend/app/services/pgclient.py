"""Polite HTTP client for Project Gutenberg.

Project Gutenberg asks automated clients to use its feeds, mirrors and harvest
endpoints and to wait between requests (their own wget example waits 2 seconds).
Every request from this application to gutenberg.org goes through this client,
which enforces a process-wide minimum interval and a descriptive User-Agent.
"""
from __future__ import annotations

import email.utils
import os
import threading
import time
from pathlib import Path

import httpx

from ..config import get_settings

_lock = threading.Lock()
_last_request = 0.0


def _wait_turn() -> None:
    global _last_request
    interval = get_settings().pg_request_interval
    with _lock:
        delta = time.monotonic() - _last_request
        if delta < interval:
            time.sleep(interval - delta)
        _last_request = time.monotonic()


def client(timeout: float = 60.0) -> httpx.Client:
    s = get_settings()
    return httpx.Client(
        timeout=timeout,
        follow_redirects=True,
        headers={"User-Agent": s.pg_user_agent},
        verify=os.environ.get("SSL_CERT_FILE") or os.environ.get("REQUESTS_CA_BUNDLE") or True,
    )


def get(url: str, **kw) -> httpx.Response:
    _wait_turn()
    with client() as c:
        return c.get(url, **kw)


def head(url: str) -> httpx.Response:
    _wait_turn()
    with client(timeout=30) as c:
        return c.head(url)


def download(url: str, dest: Path, if_newer_than: Path | None = None) -> tuple[bool, str | None]:
    """Stream url to dest. Returns (downloaded, last_modified header).

    Uses If-Modified-Since against `if_newer_than` (or dest) so unchanged feeds are not
    downloaded again.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    headers = {}
    ref = if_newer_than or dest
    if ref.exists():
        headers["If-Modified-Since"] = email.utils.formatdate(ref.stat().st_mtime, usegmt=True)
    _wait_turn()
    tmp = dest.with_suffix(dest.suffix + ".part")
    with client(timeout=600) as c, c.stream("GET", url, headers=headers) as r:
        if r.status_code == 304:
            return False, r.headers.get("Last-Modified")
        r.raise_for_status()
        with open(tmp, "wb") as fh:
            for chunk in r.iter_bytes(1 << 20):
                fh.write(chunk)
        lm = r.headers.get("Last-Modified")
    tmp.replace(dest)
    if lm:
        ts = email.utils.parsedate_to_datetime(lm).timestamp()
        os.utime(dest, (ts, ts))
    return True, lm
