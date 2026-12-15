"""HTTP client behaviour, tested with a fake session (no network)."""

from __future__ import annotations

from collections import deque

import pytest
import requests

from event_radar.net import (
    FetchFailed,
    PoliteClient,
    ReplayClient,
    RobotsDisallowed,
    default_user_agent,
)


class FakeResp:
    def __init__(self, status=200, body=b"ok", headers=None):
        self.status_code, self.content, self.headers = status, body, headers or {}
        self.text = body.decode("utf-8", "replace")


class FakeSession:
    def __init__(self, robots: FakeResp | Exception | None = None):
        self.queue: deque = deque()
        self.calls: list[tuple[str, dict]] = []
        self.robots = robots if robots is not None else FakeResp(404, b"")

    def get(self, url, headers=None, timeout=None):
        self.calls.append((url, dict(headers or {})))
        if url.endswith("/robots.txt"):
            if isinstance(self.robots, Exception):
                raise self.robots
            return self.robots
        item = self.queue.popleft()
        if isinstance(item, Exception):
            raise item
        return item


def make(session, tmp_path=None, **kw):
    sleeps: list[float] = []
    t = {"now": 0.0}

    def sleep(s):
        sleeps.append(s)
        t["now"] += s

    client = PoliteClient(user_agent="test-agent/1.0", session=session, sleep=sleep, clock=lambda: t["now"],
                          cache_dir=tmp_path, **kw)
    return client, sleeps


def test_user_agent_is_sent_and_per_host_rate_limit_applies() -> None:
    s = FakeSession()
    s.queue.extend([FakeResp(), FakeResp()])
    c, sleeps = make(s, default_interval=2.0)
    c.get("https://a.test/x")
    c.get("https://a.test/y")
    assert all(h["User-Agent"] == "test-agent/1.0" for _, h in s.calls)
    assert sleeps and max(sleeps) == pytest.approx(2.0)  # waited the full interval between requests


def test_retries_with_backoff_then_succeeds() -> None:
    s = FakeSession()
    s.queue.extend([FakeResp(503), requests.ConnectionError("boom"), FakeResp(200, b"fine")])
    c, sleeps = make(s, default_interval=0.0, backoff=2.0)
    r = c.get("https://a.test/x")
    assert r.status == 200 and r.content == b"fine"
    assert 2.0 in sleeps and 4.0 in sleeps  # exponential backoff


def test_retry_after_header_is_honoured_and_failure_raises() -> None:
    s = FakeSession()
    s.queue.extend([FakeResp(429, headers={"Retry-After": "7"}), FakeResp(429), FakeResp(429)])
    c, sleeps = make(s, default_interval=0.0, max_retries=2)
    with pytest.raises(FetchFailed, match="HTTP 429"):
        c.get("https://a.test/x")
    assert 7.0 in sleeps


def test_client_errors_are_returned_not_retried() -> None:
    s = FakeSession()
    s.queue.append(FakeResp(403, b"denied"))
    c, _ = make(s, default_interval=0.0)
    r = c.get("https://a.test/x")
    assert r.status == 403 and not r.ok
    assert len([u for u, _ in s.calls if not u.endswith("robots.txt")]) == 1


def test_conditional_get_serves_304_from_cache(tmp_path) -> None:
    s = FakeSession()
    s.queue.extend([FakeResp(200, b"payload", {"ETag": 'W/"abc"'}), FakeResp(304, b"")])
    c, _ = make(s, tmp_path, default_interval=0.0)
    first = c.get("https://a.test/data")
    second = c.get("https://a.test/data")
    assert first.content == second.content == b"payload"
    assert second.from_cache and not first.from_cache
    assert s.calls[-1][1]["If-None-Match"] == 'W/"abc"'
    assert first.content_hash == second.content_hash


def test_robots_disallow_blocks_request() -> None:
    s = FakeSession(robots=FakeResp(200, b"User-agent: *\nDisallow: /api/\n"))
    s.queue.append(FakeResp())
    c, _ = make(s, default_interval=0.0)
    with pytest.raises(RobotsDisallowed):
        c.get("https://a.test/api/v2/things")
    assert c.get("https://a.test/public").ok


def test_robots_unavailable_4xx_allows_and_5xx_or_network_error_disallows() -> None:
    ok = FakeSession(robots=FakeResp(403, b"<html>denied</html>"))
    ok.queue.append(FakeResp())
    assert make(ok, default_interval=0.0)[0].get("https://a.test/x").ok  # RFC 9309: 4xx -> no restrictions
    for robots in (FakeResp(503, b""), requests.ConnectionError("down")):
        s = FakeSession(robots=robots)
        with pytest.raises(RobotsDisallowed):
            make(s, default_interval=0.0)[0].get("https://a.test/x")


def test_there_is_no_way_to_skip_robots() -> None:
    import inspect

    assert "check_robots" not in inspect.signature(PoliteClient.get).parameters


def test_default_user_agent_from_environment(monkeypatch) -> None:
    for k in ("RADAR_USER_AGENT", "RADAR_CONTACT", "GITHUB_REPOSITORY"):
        monkeypatch.delenv(k, raising=False)
    assert "event-radar" in default_user_agent()
    monkeypatch.setenv("RADAR_CONTACT", "ops@example.org")
    assert "ops@example.org" in default_user_agent()
    monkeypatch.setenv("RADAR_USER_AGENT", "custom/2")
    assert default_user_agent() == "custom/2"


def test_replay_client_matches_manifest_and_404s_otherwise(fixtures_dir) -> None:
    c = ReplayClient(fixtures_dir)
    r = c.get("https://www.fda.gov/about-fda/contact-fda/stay-informed/rss-feeds/press-releases/rss.xml")
    assert r.ok and r.from_fixture and b"<rss" in r.content
    miss = c.get("https://nowhere.test/none")
    assert miss.status == 404 and miss.from_fixture and c.misses == ["https://nowhere.test/none"]
    assert c.captured_at.startswith("2026-12-12")


def test_replay_scopes_query_fixtures_to_their_market(fixtures_dir) -> None:
    """A capture of one market's keyword search must not answer another market's search."""
    url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=anything&format=json"
    feed = "https://www.statnews.com/feed/"
    assert ReplayClient(fixtures_dir).get(url).status == 200                      # no market given: legacy behaviour
    assert ReplayClient(fixtures_dir, market="obesity").get(url).status == 200
    other = ReplayClient(fixtures_dir, market="migraine")
    assert other.get(url).status == 404 and other.misses == [url]
    assert other.get(feed).status == 200                                          # general feeds serve every market
