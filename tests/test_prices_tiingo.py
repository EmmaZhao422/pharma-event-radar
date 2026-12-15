"""Tiingo price provider against a fake client. Payloads are SYNTHETIC, in the documented shape."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, date, datetime

import pytest

from event_radar.net import FetchFailed, HttpError, Response
from event_radar.sources import FetchContext, SourceSkipped, source_by_id
from event_radar.sources.prices import SymbolNotFound, Tiingo, load_prices
from event_radar.storage import DataStore

NOW = datetime(2026, 12, 15, 4, tzinfo=UTC)
KEY = "test-token-0123456789abcdef"  # not a real credential


def bars(n: int = 3) -> list[dict[str, object]]:
    return [{"date": f"2026-12-{d:02d}T00:00:00.000Z", "close": 10.0 + d, "adjClose": 9.0 + d, "open": 9, "high": 11,
             "low": 8, "volume": 1000, "divCash": 0.0, "splitFactor": 1.0} for d in range(1, n + 1)]


class FakeClient:
    """Answers per ticker; records what was asked."""

    def __init__(self, answers: dict[str, tuple[int, object]]) -> None:
        self.answers, self.calls, self.request_count = answers, [], 0

    def get(self, url: str, *, headers: Mapping[str, str] | None = None, min_interval: float | None = None) -> Response:
        self.request_count += 1
        self.calls.append((url, dict(headers or {})))
        ticker = url.split("/tiingo/daily/")[1].split("/")[0]
        answer = self.answers.get(ticker, (404, {"detail": "Not found."}))
        if isinstance(answer[1], Exception):
            raise answer[1]
        return Response(url, answer[0], json.dumps(answer[1]).encode())


@pytest.fixture()
def key(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("TIINGO_API_KEY", KEY)
    monkeypatch.setenv("RADAR_PRICE_PROVIDERS", "tiingo")
    monkeypatch.delenv("RADAR_PRICE_START", raising=False)
    return KEY


def test_token_travels_in_a_header_never_in_the_url(key: str) -> None:
    client = FakeClient({"lly": (200, bars())})
    df, url = Tiingo().fetch(client, "LLY", date(2023, 12, 1), date(2026, 12, 14))
    assert KEY not in url and "token" not in url.lower()
    assert url.startswith("https://api.tiingo.com/tiingo/daily/lly/prices?startDate=2023-12-01&endDate=2026-12-14")
    sent = client.calls[0][1]
    assert sent["Authorization"] == f"Token {KEY}" and sent["Content-Type"] == "application/json"
    assert list(df["adj_close"]) == [10.0, 11.0, 12.0] and str(df.index[0].date()) == "2026-12-01"


def test_unknown_ticker_and_empty_range_skip_only_that_symbol(key: str) -> None:
    with pytest.raises(SymbolNotFound, match="unknown ticker"):
        Tiingo().fetch(FakeClient({}), "NOPE", date(2026, 1, 1), date(2026, 2, 1))
    with pytest.raises(SymbolNotFound, match="no bars"):
        Tiingo().fetch(FakeClient({"lly": (200, [])}), "LLY", date(2026, 1, 1), date(2026, 2, 1))
    with pytest.raises(SymbolNotFound):
        Tiingo().fetch(FakeClient({}), "NOVO-B.CO", date(2026, 1, 1), date(2026, 2, 1))


@pytest.mark.parametrize(("status", "body"), [
    (401, {"detail": "Invalid token."}),
    (429, {"detail": f"Error: you have run over your allocation, token {KEY}"}),
    (200, {"detail": "unexpected object where a list was documented"}),
])
def test_refusals_are_errors_and_never_contain_the_token(key: str, status: int, body: object) -> None:
    with pytest.raises(HttpError) as err:
        Tiingo().fetch(FakeClient({"lly": (status, body)}), "LLY", date(2026, 1, 1), date(2026, 2, 1))
    assert not isinstance(err.value, SymbolNotFound) and KEY not in str(err.value) and f"HTTP {status}" in str(err.value)


def test_client_errors_are_scrubbed(key: str) -> None:
    client = FakeClient({"lly": (0, FetchFailed(f"https://api.tiingo.com/x?token={KEY}: HTTP 503 after 4 attempts"))})
    with pytest.raises(FetchFailed) as err:
        Tiingo().fetch(client, "LLY", date(2026, 1, 1), date(2026, 2, 1))
    assert KEY not in str(err.value) and "***" in str(err.value)


def _ctx(tmp_path, obesity, linker, client) -> FetchContext:
    return FetchContext(client=client, market=obesity, store=DataStore(tmp_path), now=NOW,
                        since=date(2026, 11, 15), linker=linker)


def test_adapter_records_coverage_and_keeps_going_after_an_unknown_ticker(key, tmp_path, obesity, linker, monkeypatch) -> None:
    monkeypatch.setenv("RADAR_PRICE_START", "2023-12-01")
    answers = {s: (200, bars()) for s in ("spy", "xbi", "lly", "nvo", "amgn", "pfe", "azn", "vktx", "gpcr", "hims")}
    client = FakeClient(answers)  # RHHBY is not served: 404
    ctx = _ctx(tmp_path, obesity, linker, client)
    records = list(source_by_id("prices").fetch(ctx))
    assert len(records) == 10 and client.request_count == 11  # one request per symbol, none repeated
    assert all("startDate=2023-12-01" in url for url, _ in client.calls)
    status = ctx.store.load_state("prices_status.json")
    assert status["requested_from"] == "2023-12-01" and status["symbols"]["LLY"] == {
        "resolved": True, "provider": "tiingo", "rows": 3, "first": "2026-12-01", "last": "2026-12-03"}
    assert status["symbols"]["RHHBY"]["resolved"] is False and "unknown ticker" in status["symbols"]["RHHBY"]["reason"]
    assert load_prices(ctx.store, "SPY") is not None and load_prices(ctx.store, "RHHBY") is None
    dumped = json.dumps(status) + json.dumps([r.model_dump(mode="json") for r in records])
    assert KEY not in dumped and '"close"' not in dumped  # provenance and coverage hold no price and no token


def test_adapter_stops_asking_after_a_refusal(key, tmp_path, obesity, linker) -> None:
    client = FakeClient({"spy": (401, {"detail": "Invalid token."})})
    client.answers.update({s: (401, {"detail": "Invalid token."}) for s in ("xbi", "lly", "nvo")})
    with pytest.raises(SourceSkipped, match="HTTP 401"):
        list(source_by_id("prices").fetch(_ctx(tmp_path, obesity, linker, client)))
    assert client.request_count == 1  # a refusing provider is not asked again in the same run
