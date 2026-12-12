"""robots.txt rules (RFC 9309) must give the same answer on every Python version.

Regression for review finding C1 (docs/reviews/2026-12-12-round1.md): with
``urllib.robotparser`` the ClinicalTrials.gov file below allowed ``/api/`` on Python
3.11/3.12 and blocked it on 3.13, so the scheduled run fetched a disallowed endpoint.
"""

from __future__ import annotations

import pytest

from event_radar.net import NetworkDisabled, PoliteClient, RobotsDisallowed
from event_radar.robots import RobotsRules, product_token

from .test_net import FakeResp, FakeSession

UA = "event-radar/0.1 (https://github.com/example/repo)"


def test_clinicaltrials_gov_file_blocks_the_api(fixtures_dir) -> None:
    # real file, captured 2026-12-12; note the blank line between User-agent and Disallow
    text = (fixtures_dir / "misc" / "robots_clinicaltrials_gov.txt").read_text()
    assert text.startswith("User-agent: *\n\nDisallow: /api/")
    rules = RobotsRules(text)
    assert not rules.allowed(UA, "https://clinicaltrials.gov/api/v2/studies?query.cond=Obesity&pageSize=200")
    assert not rules.allowed(UA, "https://clinicaltrials.gov/api/v2/version")
    assert rules.allowed(UA, "https://clinicaltrials.gov/api/int/studies")  # explicit, longer Allow
    assert rules.allowed(UA, "https://clinicaltrials.gov/study/NCT07845500")
    assert not rules.allowed(UA, "https://clinicaltrials.gov/search?cond=obesity")
    assert rules.allowed(UA, "https://clinicaltrials.gov/robots.txt")


def test_blank_lines_comments_and_other_records_do_not_split_a_group() -> None:
    rules = RobotsRules("# policy\nUser-agent: *\n\n# why\nCrawl-delay: 1\n\nDisallow: /private/\n\nAllow: /private/open/\n")
    assert not rules.allowed(UA, "https://h.example/private/x")
    assert rules.allowed(UA, "https://h.example/private/open/x")
    assert rules.allowed(UA, "https://h.example/public")


def test_specific_group_replaces_star_group_and_groups_merge() -> None:
    text = ("User-agent: *\nDisallow: /\n\n"
            "User-agent: event-radar\nUser-agent: otherbot\nDisallow: /a/\n\n"
            "User-agent: Event-Radar\nDisallow: /b/\n")
    rules = RobotsRules(text)
    assert product_token(UA) == "event-radar"
    assert rules.allowed(UA, "https://h.example/c")          # the * group no longer applies
    assert not rules.allowed(UA, "https://h.example/a/1")
    assert not rules.allowed(UA, "https://h.example/b/1")    # second matching group is merged
    assert not rules.allowed("somebot/2.0", "https://h.example/c")


def test_longest_match_wins_and_allow_wins_ties() -> None:
    rules = RobotsRules("User-agent: *\nDisallow: /feed\nAllow: /feed/public\nDisallow: /x\nAllow: /x\n")
    assert not rules.allowed(UA, "https://h.example/feed/private")
    assert rules.allowed(UA, "https://h.example/feed/public/1")
    assert rules.allowed(UA, "https://h.example/x")


def test_wildcards_end_anchor_query_strings_and_percent_encoding() -> None:
    rules = RobotsRules("User-agent: *\nDisallow: /*.json$\nDisallow: /q?\nDisallow: /caf%C3%A9/\n")
    assert not rules.allowed(UA, "https://h.example/data/a.json")
    assert rules.allowed(UA, "https://h.example/data/a.json?x=1")   # '$' anchors the end
    assert not rules.allowed(UA, "https://h.example/q?term=1")
    assert rules.allowed(UA, "https://h.example/q")
    assert not rules.allowed(UA, "https://h.example/café/menu")      # decoded form of the rule
    assert not rules.allowed(UA, "https://h.example/caf%C3%A9/menu")


def test_empty_disallow_and_empty_file_allow_everything() -> None:
    assert RobotsRules("User-agent: *\nDisallow:\n").allowed(UA, "https://h.example/anything")
    assert RobotsRules("").allowed(UA, "https://h.example/anything")
    assert RobotsRules("Disallow: /\n").allowed(UA, "https://h.example/x")  # rule outside any group


def test_yahoo_style_disallow_all() -> None:
    rules = RobotsRules("User-agent: *\nDisallow: /\n")
    assert not rules.allowed(UA, "https://query1.example/v8/finance/chart/SPY?interval=1d")


def _client(robots: FakeResp) -> tuple[PoliteClient, FakeSession]:
    s = FakeSession(robots=robots)
    s.queue.append(FakeResp(200, b"{}"))
    return PoliteClient(session=s, sleep=lambda _x: None, clock=lambda: 0.0, user_agent=UA), s


def test_client_blocks_clinicaltrials_api_with_the_real_file(fixtures_dir) -> None:
    body = (fixtures_dir / "misc" / "robots_clinicaltrials_gov.txt").read_bytes()
    client, s = _client(FakeResp(200, body))
    with pytest.raises(RobotsDisallowed):
        client.get("https://clinicaltrials.gov/api/v2/studies?pageSize=200")
    assert [u for u, _ in s.calls] == ["https://clinicaltrials.gov/robots.txt"]  # nothing else was requested


@pytest.mark.parametrize("robots", [
    FakeResp(200, b"<!DOCTYPE html><html><body>Checking your browser...</body></html>"),
    FakeResp(200, b"  <HTML><HEAD><TITLE>Access Denied</TITLE></HEAD></HTML>"),
    FakeResp(429, b"slow down"),
    FakeResp(503, b""),
    FakeResp(302, b""),
])
def test_client_treats_access_checks_and_backoff_as_disallow(robots) -> None:
    client, _ = _client(robots)
    with pytest.raises(RobotsDisallowed):
        client.get("https://h.example/data.json")


def test_client_allows_when_no_robots_file_exists() -> None:
    client, _ = _client(FakeResp(404, b""))
    assert client.get("https://h.example/data.json").status == 200


def test_no_network_switch_refuses_before_any_request(monkeypatch) -> None:
    client, s = _client(FakeResp(404, b""))
    monkeypatch.setenv("RADAR_NO_NETWORK", "1")
    with pytest.raises(NetworkDisabled):
        client.get("https://h.example/data.json")
    assert s.calls == []
