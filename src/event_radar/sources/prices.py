"""Daily price data behind a pluggable provider interface.

Providers (tried in the order given by ``RADAR_PRICE_PROVIDERS``, default
``tiingo,yahoo_chart,stooq``; the first that returns data for a symbol wins):

``tiingo``       Official REST API with a free key (``TIINGO_API_KEY``). Skipped when no
                 key is set. First run live on 2026-12-15 from GitHub Actions (the
                 ``eventstudy`` workflow); see ``docs/sources.md``, "Prices".
``yahoo_chart``  Unofficial Yahoo Finance chart endpoint. Its host's robots.txt says
                 ``Disallow: /`` and the client honours robots.txt, so this provider
                 reports ``blocked`` at run time. The parser is tested against real
                 payloads captured by a GitHub Actions probe.
``stooq``        CSV download. Since 2026 it answers automated clients with a
                 JavaScript browser check; reported as ``blocked``.
``csv``          Files you place in ``data/prices/<SYMBOL>.csv`` yourself
                 (columns ``date,open,high,low,close,adj_close,volume``).

Prices are cached as CSV in ``data/prices/`` (git-ignored by default: most price
vendors do not allow redistribution; the event-study outputs are derived data).
"""

from __future__ import annotations

import io
import os
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol
from urllib.parse import quote
from zoneinfo import ZoneInfo

import pandas as pd

from ..net import Client, HttpError
from ..schema import RawRecord
from ..storage import DataStore
from ..taxonomy import SourceTier
from .base import FetchContext, SourceAdapter, SourceSkipped

COLUMNS = ["open", "high", "low", "close", "adj_close", "volume"]


class ProviderBlocked(HttpError):
    """The provider answered with a challenge page or refused automated access."""


class PriceProvider(Protocol):
    id: str

    def fetch(self, client: Client, symbol: str, start: date, end: date) -> tuple[pd.DataFrame, str]:
        """Return ``(frame indexed by date with COLUMNS, request_url)``."""
        ...


def _frame(rows: list[dict[str, Any]]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=COLUMNS, index=pd.DatetimeIndex([], name="date"))
    df["date"] = pd.to_datetime(df["date"])
    df = df.dropna(subset=["close"]).drop_duplicates("date").set_index("date").sort_index()
    for c in COLUMNS:
        if c not in df:
            df[c] = pd.NA
    return df[COLUMNS]


def parse_yahoo_chart(payload: dict[str, Any]) -> pd.DataFrame:
    """Parse a ``/v8/finance/chart`` response (daily interval)."""
    chart = payload.get("chart") or {}
    if chart.get("error"):
        raise ValueError(f"yahoo chart error: {chart['error']}")
    res = (chart.get("result") or [None])[0]
    if not res or not res.get("timestamp"):
        return _frame([])
    tz = ZoneInfo((res.get("meta") or {}).get("exchangeTimezoneName") or "America/New_York")
    quote_ = (res.get("indicators") or {}).get("quote", [{}])[0]
    adj = ((res.get("indicators") or {}).get("adjclose") or [{}])[0].get("adjclose") or []
    rows = []
    for i, ts in enumerate(res["timestamp"]):
        rows.append({
            "date": datetime.fromtimestamp(ts, tz=UTC).astimezone(tz).date().isoformat(),
            "open": quote_.get("open", [None])[i], "high": quote_.get("high", [None])[i],
            "low": quote_.get("low", [None])[i], "close": quote_.get("close", [None])[i],
            "adj_close": adj[i] if i < len(adj) else None, "volume": quote_.get("volume", [None])[i],
        })
    return _frame(rows)


def parse_tiingo(payload: list[dict[str, Any]]) -> pd.DataFrame:
    """Parse a Tiingo end-of-day response (list of daily bars)."""
    return _frame([{
        "date": str(r.get("date", ""))[:10], "open": r.get("open"), "high": r.get("high"), "low": r.get("low"),
        "close": r.get("close"), "adj_close": r.get("adjClose"), "volume": r.get("volume"),
    } for r in payload])


def parse_stooq_csv(text: str) -> pd.DataFrame:
    """Parse Stooq's CSV; raise :class:`ProviderBlocked` for the browser-check page."""
    head = text.lstrip()[:200].lower()
    if head.startswith("<!doctype") or "<html" in head or not head.startswith("date,"):
        raise ProviderBlocked("stooq returned a non-CSV page (browser check / API key notice)")
    df = pd.read_csv(io.StringIO(text))
    df.columns = [c.strip().lower() for c in df.columns]
    df["adj_close"] = df["close"]
    return _frame(df.to_dict("records"))


class YahooChart:
    id = "yahoo_chart"

    def fetch(self, client: Client, symbol: str, start: date, end: date) -> tuple[pd.DataFrame, str]:
        p1 = int(datetime(start.year, start.month, start.day, tzinfo=UTC).timestamp())
        p2 = int((datetime(end.year, end.month, end.day, tzinfo=UTC) + timedelta(days=1)).timestamp())
        url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(symbol)}"
               f"?period1={p1}&period2={p2}&interval=1d&events=div%2Csplits")
        resp = client.get(url, min_interval=2.0)
        if not resp.ok:
            raise HttpError(f"yahoo_chart: HTTP {resp.status} for {symbol}")
        return parse_yahoo_chart(resp.json()), url


class SymbolNotFound(SourceSkipped):
    """The provider is working but does not serve this symbol (the other symbols still do)."""


def _scrub(text: str, secret: str) -> str:
    """Make sure a credential can never reach a log line, an error or a stored record."""
    return text.replace(secret, "***") if secret else text


class Tiingo:
    """Tiingo end-of-day API (https://www.tiingo.com/documentation/end-of-day).

    ``GET /tiingo/daily/<ticker>/prices?startDate=&endDate=`` returns a JSON list of
    daily bars with ``close`` and ``adjClose`` (adjusted for splits and dividends).
    The token travels in the ``Authorization`` header, never in a URL, and is scrubbed
    from every message this class raises. Statuses: 404 = unknown ticker (only that
    symbol is skipped); 401/403 = token rejected; 429 = request allowance used up (the
    client has already retried with backoff) -- both stop the provider for this run.
    """

    id = "tiingo"

    def fetch(self, client: Client, symbol: str, start: date, end: date) -> tuple[pd.DataFrame, str]:
        key = (os.environ.get("TIINGO_API_KEY") or "").strip()
        if not key:
            raise SourceSkipped("TIINGO_API_KEY not set")
        if "." in symbol:
            raise SymbolNotFound(f"tiingo has no non-US listing {symbol}")
        url = (f"https://api.tiingo.com/tiingo/daily/{quote(symbol.lower())}/prices"
               f"?startDate={start.isoformat()}&endDate={end.isoformat()}&format=json&resampleFreq=daily")
        headers = {"Authorization": f"Token {key}", "Content-Type": "application/json"}
        try:
            resp = client.get(url, headers=headers, min_interval=1.5)
        except HttpError as exc:
            raise type(exc)(_scrub(str(exc), key)) from None
        if resp.status == 404:
            raise SymbolNotFound(f"tiingo: unknown ticker {symbol} (HTTP 404)")
        try:
            payload = resp.json()
        except ValueError:
            payload = None
        if not resp.ok or not isinstance(payload, list):
            detail = payload.get("detail") if isinstance(payload, dict) else None
            note = f": {_scrub(str(detail), key)[:160]}" if detail else ""
            raise HttpError(f"tiingo: HTTP {resp.status} for {symbol}{note}")
        df = parse_tiingo(payload)
        if df.empty:
            raise SymbolNotFound(f"tiingo: no bars for {symbol} between {start} and {end}")
        return df, url


class Stooq:
    id = "stooq"

    def fetch(self, client: Client, symbol: str, start: date, end: date) -> tuple[pd.DataFrame, str]:
        if "." in symbol:
            raise SourceSkipped(f"no stooq mapping for {symbol}")
        url = f"https://stooq.com/q/d/l/?s={quote(symbol.lower())}.us&i=d"
        resp = client.get(url, min_interval=2.0)
        if not resp.ok:
            raise HttpError(f"stooq: HTTP {resp.status} for {symbol}")
        df = parse_stooq_csv(resp.text)
        return df[(df.index >= pd.Timestamp(start)) & (df.index <= pd.Timestamp(end))], url


class CsvDirectory:
    """Read ``<dir>/<SYMBOL>.csv`` (offline demo prices and user-supplied files)."""

    def __init__(self, directory: str | os.PathLike[str], provider_id: str = "csv") -> None:
        self.dir = os.fspath(directory)
        self.id = provider_id

    def fetch(self, client: Client, symbol: str, start: date, end: date) -> tuple[pd.DataFrame, str]:
        path = os.path.join(self.dir, f"{symbol}.csv")
        if not os.path.exists(path):
            raise SourceSkipped(f"no file {path}")
        df = pd.read_csv(path, comment="#", parse_dates=["date"]).set_index("date").sort_index()
        for c in COLUMNS:
            if c not in df:
                df[c] = df["close"] if c == "adj_close" else pd.NA
        return df[COLUMNS], f"file:{os.path.basename(path)}"


PROVIDERS: dict[str, type] = {"tiingo": Tiingo, "yahoo_chart": YahooChart, "stooq": Stooq}
PRICE_STATUS_FILE = "prices_status.json"


def price_start(ctx: FetchContext, end: date) -> date:
    """First date to request.

    ``RADAR_PRICE_START`` (YYYY-MM-DD) fixes it, so that a routine 30-day ingest asks
    for the same history as the event-study workflow. Otherwise: 400 days before the
    ingest look-back (room for the estimation window), at most ``LOOKBACK_DAYS`` back.
    """
    fixed = (os.environ.get("RADAR_PRICE_START") or "").strip()
    if fixed:
        return min(date.fromisoformat(fixed), end)
    start = min(ctx.since, end) - timedelta(days=400)  # estimation window before the first event
    return max(start, end - timedelta(days=Prices.LOOKBACK_DAYS + 400))


def market_symbols(ctx: FetchContext) -> list[str]:
    syms = [ctx.market.benchmark_symbol, *([ctx.market.sector_symbol] if ctx.market.sector_symbol else [])]
    for c in ctx.market.companies:
        lst = c.event_study_listing
        if lst and lst.symbol:
            syms.append(lst.symbol)
    return list(dict.fromkeys(syms))


def price_path(store: DataStore, symbol: str) -> str:
    return os.path.join(store.prices_dir, f"{symbol}.csv")


def load_prices(store: DataStore, symbol: str) -> pd.DataFrame | None:
    """Cached prices for a symbol, or ``None``. Index is a DatetimeIndex."""
    path = price_path(store, symbol)
    if not os.path.exists(path):
        return None
    df = pd.read_csv(path, comment="#", parse_dates=["date"]).set_index("date").sort_index()
    return df if not df.empty else None


def save_prices(store: DataStore, symbol: str, new: pd.DataFrame, provider: str) -> pd.DataFrame:
    """Merge new rows into the cached CSV (new rows win) and write it back."""
    old = load_prices(store, symbol)
    new = new.copy()
    new["provider"] = provider
    merged = new if old is None else pd.concat([old[~old.index.isin(new.index)], new]).sort_index()
    os.makedirs(store.prices_dir, exist_ok=True)
    merged.index.name = "date"
    with open(price_path(store, symbol), "w", encoding="utf-8") as fh:
        if provider.startswith("synthetic"):
            fh.write("# SYNTHETIC demo prices - not market data\n")
        merged.to_csv(fh, date_format="%Y-%m-%d", float_format="%.6g")
    return merged


class Prices(SourceAdapter):
    """Dataset adapter: refresh cached prices for the market's symbols."""

    id = "prices"
    name = "Daily prices (pluggable providers)"
    tier = SourceTier.AGGREGATOR
    kind = "dataset"
    homepage = "https://www.tiingo.com/documentation/end-of-day"
    docs_url = "https://www.tiingo.com/documentation/end-of-day"
    license_note = ("Vendor terms apply; raw prices are not redistributed (data/prices/ is git-ignored). "
                    "Only derived abnormal returns are published.")
    status = "untested-live"
    status_note = ("No keyless price source permits automated access: Yahoo's chart host disallows all robots "
                   "(robots.txt) and Stooq serves a JavaScript browser check. The Tiingo provider needs a free "
                   "API key and was written from documentation (no key was available to test). The Yahoo and "
                   "Stooq parsers are tested against real payloads/pages captured on 2026-12-12.")
    backfill_note = "Provider dependent (Tiingo: 30+ years of daily bars)."
    LOOKBACK_DAYS = 365 * 3 + 30

    def providers(self, ctx: FetchContext) -> list[PriceProvider]:
        extra = ctx.options.get("price_providers")
        if extra:
            return list(extra)
        names = os.environ.get("RADAR_PRICE_PROVIDERS", "tiingo,yahoo_chart,stooq").split(",")
        return [PROVIDERS[n.strip()]() for n in names if n.strip() in PROVIDERS]

    def fetch(self, ctx: FetchContext) -> Iterator[RawRecord]:
        end = ctx.now.date()
        start = price_start(ctx, end)
        problems: dict[str, str] = {}
        got = 0
        blocked: set[str] = set()
        coverage: dict[str, dict[str, Any]] = {}
        for symbol in market_symbols(ctx):
            cached = load_prices(ctx.store, symbol)
            frm = start
            if cached is not None and cached.index.min().date() <= start + timedelta(days=7):
                frm = max(start, cached.index.max().date() - timedelta(days=7))  # incremental refresh
            done = False
            why: list[str] = []
            for prov in self.providers(ctx):
                if prov.id in blocked:
                    why.append(f"{prov.id}: not asked again after an earlier refusal in this run")
                    continue
                try:
                    df, url = prov.fetch(ctx.client, symbol, frm, end)
                except SymbolNotFound as exc:
                    why.append(str(exc)[:160])  # this symbol only; the provider stays in use
                    continue
                except SourceSkipped as exc:
                    problems.setdefault(prov.id, f"skipped: {exc}")
                    why.append(f"{prov.id}: skipped ({str(exc)[:100]})")
                    continue
                except HttpError as exc:
                    problems[prov.id] = f"{type(exc).__name__}: {str(exc)[:160]}"
                    why.append(problems[prov.id])
                    blocked.add(prov.id)  # do not hammer a provider that refuses us
                    continue
                if df.empty:
                    why.append(f"{prov.id}: no rows")
                    continue
                merged = save_prices(ctx.store, symbol, df, prov.id)
                got += 1
                done = True
                coverage[symbol] = {"resolved": True, "provider": prov.id, "rows": len(merged),
                                    "first": f"{merged.index.min():%Y-%m-%d}",
                                    "last": f"{merged.index.max():%Y-%m-%d}"}
                fake = _Resp(url, ctx.now, synthetic=prov.id.startswith("synthetic"))
                yield self.record(ctx, fake, f"{symbol}|{merged.index.max():%Y-%m-%d}", "price_refresh", {  # type: ignore[arg-type]
                    "symbol": symbol, "provider": prov.id, "rows_total": len(merged), "rows_fetched": len(df),
                    "first": f"{merged.index.min():%Y-%m-%d}", "last": f"{merged.index.max():%Y-%m-%d}",
                })
                break
            if not done:
                problems.setdefault("_symbols", "")
                problems["_symbols"] += f"{symbol} "
                coverage[symbol] = {"resolved": False, "reason": "; ".join(why)[:400] or "no provider configured"}
        # Which symbols resolved, with whom and over which dates: metadata, no price.
        ctx.store.save_state(PRICE_STATUS_FILE, {"checked_at": ctx.now.isoformat(), "requested_from": start.isoformat(),
                                                 "requested_to": end.isoformat(), "symbols": coverage})
        if got == 0:
            detail = "; ".join(f"{k}: {v}" for k, v in problems.items() if k != "_symbols")
            raise SourceSkipped(f"no price provider available ({detail})")


class _Resp:
    """Minimal response stand-in so price refreshes get a provenance record."""

    def __init__(self, url: str, now: datetime, synthetic: bool = False) -> None:
        self.url, self.status, self.fetched_at = url, 200, now
        self.from_cache = self.from_fixture = False
        self.synthetic = synthetic
        self.etag = self.last_modified = None
        self.content_hash = ""
