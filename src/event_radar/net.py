"""Polite HTTP client and offline replay client.

``PoliteClient`` is the only place in the code base that touches the network:

* identifies itself with an honest ``User-Agent`` (set ``RADAR_USER_AGENT`` /
  ``RADAR_CONTACT``; SEC EDGAR asks for a contact address),
* per-host minimum interval between requests (rate limit),
* retries with exponential backoff on 429/5xx and connection errors, honouring
  ``Retry-After``,
* conditional GET with an on-disk ETag / Last-Modified cache (a 304 is served from cache),
* ``robots.txt`` is always honoured: a disallowed URL raises :class:`RobotsDisallowed`
  and the source is reported as blocked. Handling follows RFC 9309 (a 4xx answer for
  robots.txt means "no restrictions", a 5xx or network failure means "disallow all"),
* hard timeouts,
* never raises on HTTP error statuses by itself: callers inspect ``Response.status``.

``ReplayClient`` serves saved fixture files for URLs matched by a manifest, so the
whole pipeline can run offline (tests and ``radar run-all --offline``).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.robotparser
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

import requests
import yaml

from .schema import utcnow

DEFAULT_UA = "event-radar/0.1 (public-data research pipeline; set RADAR_CONTACT)"


def default_user_agent() -> str:
    """User-Agent from the environment.

    ``RADAR_USER_AGENT`` wins. Otherwise ``RADAR_CONTACT`` (an e-mail address or URL
    where the operator can be reached) is embedded. In GitHub Actions the repository
    URL is used as the contact when nothing else is set.
    """
    ua = os.environ.get("RADAR_USER_AGENT")
    if ua:
        return ua
    contact = os.environ.get("RADAR_CONTACT")
    if not contact and os.environ.get("GITHUB_REPOSITORY"):
        contact = f"https://github.com/{os.environ['GITHUB_REPOSITORY']}"
    return f"event-radar/0.1 ({contact})" if contact else DEFAULT_UA


class HttpError(Exception):
    """Base class for client errors."""


class RobotsDisallowed(HttpError):
    """robots.txt forbids fetching this URL with our user agent."""


class FixtureMissing(HttpError):
    """Offline replay has no fixture for this URL."""


class FetchFailed(HttpError):
    """All retries exhausted without a usable response."""


@dataclass
class Response:
    url: str
    status: int
    content: bytes
    headers: dict[str, str] = field(default_factory=dict)
    fetched_at: datetime = field(default_factory=utcnow)
    from_cache: bool = False
    from_fixture: bool = False
    synthetic: bool = False

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.content.decode("utf-8", errors="replace"))

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.content).hexdigest()

    @property
    def etag(self) -> str | None:
        return self.headers.get("etag")

    @property
    def last_modified(self) -> str | None:
        return self.headers.get("last-modified")


class Client(Protocol):
    def get(self, url: str, *, headers: Mapping[str, str] | None = None,
            min_interval: float | None = None) -> Response: ...


def _lower(headers: Mapping[str, str]) -> dict[str, str]:
    return {k.lower(): v for k, v in headers.items()}


class PoliteClient:
    """Rate-limited, caching, retrying, robots-aware GET client."""

    RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})

    def __init__(
        self,
        *,
        user_agent: str | None = None,
        cache_dir: str | Path | None = None,
        default_interval: float = 1.0,
        max_retries: int = 3,
        backoff: float = 2.0,
        max_backoff: float = 60.0,
        timeout: float = 30.0,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.user_agent = user_agent or default_user_agent()
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.default_interval = default_interval
        self.max_retries = max_retries
        self.backoff = backoff
        self.max_backoff = max_backoff
        self.timeout = timeout
        self.session = session or requests.Session()
        self._sleep = sleep
        self._clock = clock
        self._last_request: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self.request_count = 0

    # ---------------------------------------------------------------- rate limiting

    def _throttle(self, host: str, interval: float) -> None:
        last = self._last_request.get(host)
        if last is not None:
            wait = interval - (self._clock() - last)
            if wait > 0:
                self._sleep(wait)
        self._last_request[host] = self._clock()

    # ---------------------------------------------------------------- robots.txt

    def allowed_by_robots(self, url: str) -> bool:
        """True if robots.txt allows the URL (or cannot be retrieved / parsed)."""
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            parser: urllib.robotparser.RobotFileParser | None = urllib.robotparser.RobotFileParser()
            try:
                self._throttle(parts.netloc, self.default_interval)
                r = self.session.get(f"{origin}/robots.txt", headers={"User-Agent": self.user_agent},
                                     timeout=self.timeout)
                self.request_count += 1
                assert parser is not None
                if r.status_code == 200 and "<html" not in r.text[:500].lower():
                    parser.parse(r.text.splitlines())
                elif r.status_code >= 500:
                    # RFC 9309 s2.3.1.4: robots.txt "unreachable" -> assume complete disallow
                    parser.parse(["User-agent: *", "Disallow: /"])
                else:
                    parser = None  # RFC 9309 s2.3.1.3: 4xx "unavailable" -> no restrictions
            except requests.RequestException:
                assert parser is not None
                parser.parse(["User-agent: *", "Disallow: /"])
            self._robots[origin] = parser
        rp = self._robots[origin]
        return True if rp is None else rp.can_fetch(self.user_agent, url)

    # ---------------------------------------------------------------- cache

    def _cache_paths(self, url: str) -> tuple[Path, Path] | None:
        if self.cache_dir is None:
            return None
        key = hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]
        return self.cache_dir / f"{key}.meta.json", self.cache_dir / f"{key}.body"

    def _load_cache(self, url: str) -> tuple[dict[str, str], bytes] | None:
        paths = self._cache_paths(url)
        if paths is None or not paths[0].exists() or not paths[1].exists():
            return None
        try:
            return json.loads(paths[0].read_text("utf-8")), paths[1].read_bytes()
        except (OSError, ValueError):
            return None

    def _store_cache(self, url: str, headers: dict[str, str], body: bytes) -> None:
        paths = self._cache_paths(url)
        if paths is None or not (headers.get("etag") or headers.get("last-modified")):
            return
        paths[0].parent.mkdir(parents=True, exist_ok=True)
        meta = {"url": url, "etag": headers.get("etag", ""), "last-modified": headers.get("last-modified", ""),
                "content-type": headers.get("content-type", "")}
        paths[1].write_bytes(body)
        paths[0].write_text(json.dumps(meta), "utf-8")

    # ---------------------------------------------------------------- GET

    def get(self, url: str, *, headers: Mapping[str, str] | None = None,
            min_interval: float | None = None) -> Response:
        """GET with throttling, conditional caching and retries.

        robots.txt is always enforced; there is deliberately no switch to skip it.
        Returns the final :class:`Response` even for 4xx statuses. Raises
        :class:`RobotsDisallowed` or :class:`FetchFailed`.
        """
        if not self.allowed_by_robots(url):
            raise RobotsDisallowed(url)
        host = urlsplit(url).netloc
        interval = self.default_interval if min_interval is None else min_interval
        hdrs = {"User-Agent": self.user_agent, "Accept-Encoding": "gzip, deflate", **(headers or {})}
        cached = self._load_cache(url)
        if cached:
            if cached[0].get("etag"):
                hdrs["If-None-Match"] = cached[0]["etag"]
            if cached[0].get("last-modified"):
                hdrs["If-Modified-Since"] = cached[0]["last-modified"]

        last_error: str = ""
        for attempt in range(self.max_retries + 1):
            self._throttle(host, interval)
            try:
                r = self.session.get(url, headers=hdrs, timeout=self.timeout)
                self.request_count += 1
            except requests.RequestException as exc:
                last_error = f"{type(exc).__name__}: {exc}"
            else:
                rh = _lower(r.headers)
                if r.status_code == 304 and cached:
                    return Response(url, 200, cached[1], {**cached[0]}, from_cache=True)
                if r.status_code not in self.RETRY_STATUSES:
                    if r.status_code == 200:
                        self._store_cache(url, rh, r.content)
                    return Response(url, r.status_code, r.content, rh)
                last_error = f"HTTP {r.status_code}"
                retry_after = rh.get("retry-after", "")
                if retry_after.isdigit() and attempt < self.max_retries:
                    self._sleep(min(float(retry_after), self.max_backoff))
                    continue
            if attempt < self.max_retries:
                self._sleep(min(self.backoff ** (attempt + 1), self.max_backoff))
        raise FetchFailed(f"{url}: {last_error} after {self.max_retries + 1} attempts")


class ReplayClient:
    """Serve fixture files for URLs matched by ``manifest.yaml`` (offline mode).

    The manifest is a list of entries ``{pattern, file, status?, synthetic?}`` where
    ``pattern`` is a regular expression searched in the URL. The first match wins.
    A URL without a fixture gets an HTTP 404 response flagged ``from_fixture`` (and is
    recorded in ``misses``).
    """

    def __init__(self, fixtures_dir: str | Path, now: datetime | None = None) -> None:
        self.dir = Path(fixtures_dir)
        with open(self.dir / "manifest.yaml", encoding="utf-8") as fh:
            manifest = yaml.safe_load(fh) or {}
        self.captured_at: str | None = manifest.get("captured_at")
        self.entries: list[dict[str, Any]] = manifest.get("fixtures", [])
        self._compiled = [(re.compile(e["pattern"]), e) for e in self.entries]
        self.now = now
        self.request_count = 0
        self.user_agent = "replay"
        self.misses: list[str] = []

    def get(self, url: str, *, headers: Mapping[str, str] | None = None,
            min_interval: float | None = None) -> Response:
        self.request_count += 1
        for rx, entry in self._compiled:
            if rx.search(url):
                body = (self.dir / entry["file"]).read_bytes()
                return Response(url, int(entry.get("status", 200)), body, {},
                                fetched_at=self.now or utcnow(), from_fixture=True,
                                synthetic=bool(entry.get("synthetic", False)))
        # No fixture: answer like a server that has nothing for this query, so adapters
        # that loop over several drugs/companies simply get an empty result for the rest.
        self.misses.append(url)
        return Response(url, 404, b'{"error":{"code":"NOT_FOUND","message":"no offline fixture"}}', {},
                        fetched_at=self.now or utcnow(), from_fixture=True)
