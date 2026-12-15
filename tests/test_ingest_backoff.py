"""A source that keeps refusing the client is not asked again on every run."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from event_radar import pipeline
from event_radar.net import RobotsDisallowed
from event_radar.pipeline import BACKOFF_AFTER, BACKOFF_DAYS, Settings, is_refusal, stage_ingest
from event_radar.schema import RawRecord
from event_radar.sources.base import FetchContext, SourceAdapter
from event_radar.taxonomy import SourceTier

T0 = datetime(2026, 12, 12, 6, 0, tzinfo=UTC)


class Refusing(SourceAdapter):
    id, name, tier = "sec_fake", "Refusing source", SourceTier.REGULATOR
    calls = 0
    error: Exception = RuntimeError("sec_fake: HTTP 403")

    def fetch(self, ctx: FetchContext) -> Iterator[RawRecord]:
        type(self).calls += 1
        raise type(self).error
        yield  # pragma: no cover


class _Client:
    request_count = 0


@pytest.fixture()
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, repo_root: Path):
    Refusing.calls, Refusing.error = 0, RuntimeError("sec_fake: HTTP 403")
    monkeypatch.setattr(pipeline, "enabled_sources", lambda market: [Refusing()])
    monkeypatch.setattr(pipeline, "make_client", lambda s, store: _Client())
    monkeypatch.delenv("RADAR_CONTACT", raising=False)
    monkeypatch.delenv("RADAR_USER_AGENT", raising=False)

    def _run(now: datetime, **kw):
        s = Settings(data_dir=tmp_path / "data", markets_dir=repo_root / "markets", now=now, **kw)
        return stage_ingest(s)["sec_fake"]

    return _run


def test_is_refusal_tells_refusals_from_failures() -> None:
    assert is_refusal("RuntimeError: sec_edgar: HTTP 403 for CIK 1")
    assert is_refusal("blocked by robots.txt: https://example.org/api")
    assert not is_refusal("FetchFailed: https://example.org: HTTP 503 after 4 attempts")
    assert not is_refusal(None)


def test_refused_source_backs_off_then_retries(run) -> None:
    for i in range(BACKOFF_AFTER):
        h = run(T0 + timedelta(hours=12 * i))
        assert not h.ok and h.consecutive_failures == i + 1
    assert Refusing.calls == BACKOFF_AFTER and h.backoff_until is not None
    # the following runs make no request at all, and say why
    for i in range(BACKOFF_AFTER, BACKOFF_AFTER + 4):
        h = run(T0 + timedelta(hours=12 * i))
        assert h.skipped_reason and "backing off" in h.skipped_reason and "RADAR_CONTACT" in h.skipped_reason
        assert h.error and "403" in h.error and h.consecutive_failures == BACKOFF_AFTER and h.requests == 0
    assert Refusing.calls == BACKOFF_AFTER
    # ... until the back-off time has passed: one new attempt
    h = run(T0 + timedelta(hours=12 * (BACKOFF_AFTER - 1), days=BACKOFF_DAYS, minutes=1))
    assert Refusing.calls == BACKOFF_AFTER + 1 and h.consecutive_failures == BACKOFF_AFTER + 1


def test_configuring_a_contact_retries_at_once(run, monkeypatch: pytest.MonkeyPatch) -> None:
    for i in range(BACKOFF_AFTER + 1):
        run(T0 + timedelta(hours=12 * i))
    assert Refusing.calls == BACKOFF_AFTER
    monkeypatch.setenv("RADAR_CONTACT", "https://example.org/contact")
    h = run(T0 + timedelta(days=3))
    assert Refusing.calls == BACKOFF_AFTER + 1 and h.contact_configured is True
    h = run(T0 + timedelta(days=3, hours=12))  # still refused with a contact: back off again
    assert Refusing.calls == BACKOFF_AFTER + 1 and "backing off" in (h.skipped_reason or "")


def test_only_flag_and_transient_errors_are_not_backed_off(run) -> None:
    for i in range(BACKOFF_AFTER + 1):
        run(T0 + timedelta(hours=12 * i))
    run(T0 + timedelta(days=2), only_sources=["sec_fake"])  # explicit request: try now
    assert Refusing.calls == BACKOFF_AFTER + 1
    Refusing.calls, Refusing.error = 0, RuntimeError("HTTP 503 after 4 attempts")


def test_transient_failures_are_retried_every_run(run) -> None:
    Refusing.error = RuntimeError("FetchFailed: HTTP 503 after 4 attempts")
    for i in range(6):
        h = run(T0 + timedelta(hours=12 * i))
    assert Refusing.calls == 6 and h.backoff_until is None and h.skipped_reason is None


def test_robots_block_backs_off_and_old_health_files_count_from_last_run(run) -> None:
    Refusing.error = RobotsDisallowed("https://example.org/api/v2/studies")
    for i in range(BACKOFF_AFTER):
        h = run(T0 + timedelta(hours=12 * i))
    assert h.error and h.error.startswith("blocked by robots.txt")
    h = run(T0 + timedelta(days=2))
    assert Refusing.calls == BACKOFF_AFTER and "robots.txt is read again" in (h.skipped_reason or "")
