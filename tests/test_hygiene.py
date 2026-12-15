"""Data hygiene: no personal data in what the repository stores and publishes.

Guards review round 1 findings H2/H3 (docs/reviews/2026-12-12-round1.md): an
investigator's phone number and e-mail sat in a ClinicalTrials.gov fixture, journalist
e-mail addresses in a feed fixture. The repository scan below fails the build if that
kind of data comes back.
"""

from __future__ import annotations

import gzip
import json
import re
from pathlib import Path

import pytest

from event_radar.privacy import EMAIL, EMAIL_PLACEHOLDER, find_personal, scrub_text, strip_personal
from event_radar.sources import source_by_id

ROOT = Path(__file__).resolve().parents[1]
PHONE = re.compile(r"(?<![\d.])\+\d{1,3}[ -]?\(?\d{2,4}\)?[ -]?\d{3}[ -]?\d{4}(?!\d)")  # international format
ALLOWED_EMAILS = {"ops@example.org", "you@example.org"}  # documentation placeholders (RFC 2606 domains)


def test_strip_personal_drops_names_contacts_and_emails() -> None:
    # SYNTHETIC record shaped like an openFDA Complete Response Letter entry and a CT.gov contact module
    payload = {
        "letter_date": "01/02/2026", "company_name": "Example Pharma Inc.", "company_rep": "Jane Roe",
        "approver_name": ["John Doe, M.D."], "approver_title": ["Director"], "application_number": ["NDA 000000"],
        "text": "Dear Ms. Roe: ... contact jane.roe@example.com or the division.",
        "contactsLocationsModule": {"centralContacts": [{"name": "A B", "phone": "+1 555 010 0000", "email": "a@b.org"}],
                                    "locations": [{"facility": "Example Hospital", "city": "Durham",
                                                   "contacts": [{"name": "C D", "phone": "+1 555 010 0001"}]}]},
        "responsibleParty": {"type": "PRINCIPAL_INVESTIGATOR", "investigatorFullName": "C D"},
        "authorString": "Roe J, Doe J.",  # bibliographic data is kept
    }
    clean = strip_personal(payload)
    assert "company_rep" not in clean and "approver_name" not in clean and "approver_title" not in clean
    assert clean["company_name"] == "Example Pharma Inc." and clean["application_number"] == ["NDA 000000"]
    assert EMAIL_PLACEHOLDER in clean["text"] and "@" not in clean["text"]
    assert clean["contactsLocationsModule"] == {"locations": [{"facility": "Example Hospital", "city": "Durham"}]}
    assert clean["responsibleParty"] == {"type": "PRINCIPAL_INVESTIGATOR"}
    assert clean["authorString"] == "Roe J, Doe J."
    assert find_personal(clean) == [] and find_personal(payload)
    assert payload["company_rep"] == "Jane Roe"  # input is not mutated


def test_scrub_text() -> None:
    assert scrub_text("Contact: ir@corp.example.com.") == f"Contact: {EMAIL_PLACEHOLDER}."
    assert scrub_text("no address here @ all") == "no address here @ all"


def test_adapters_strip_personal_data_at_ingest_and_in_events(tmp_path, obesity, fixtures_dir) -> None:
    from datetime import UTC, date, datetime

    from event_radar.entities import EntityLinker
    from event_radar.net import ReplayClient, Response
    from event_radar.sources.base import FetchContext
    from event_radar.storage import DataStore

    now = datetime(2026, 12, 12, tzinfo=UTC)
    ctx = FetchContext(client=ReplayClient(fixtures_dir, now=now), market=obesity, store=DataStore(tmp_path),
                       now=now, since=date(2024, 12, 1), linker=EntityLinker(obesity), offline=True)
    adapter = source_by_id("statnews")
    rec = adapter.record(ctx, Response("https://x.test/feed", 200, b""), "id-1", "rss_item",
                         {"title": "T", "author": "A Reporter", "description": "write to a.reporter@x.test"})
    assert "author" not in rec.payload and "@" not in rec.payload["description"]
    ev = adapter.event(rec, title="Mail someone@x.test", summary="or other@x.test", url="https://x.test/a",
                       event_date=now.date())
    assert "@" not in ev.title and "@" not in ev.summary


def _text_files(base: Path) -> list[Path]:
    return [p for p in sorted(base.rglob("*")) if p.is_file() and p.suffix in
            {".json", ".xml", ".htm", ".html", ".csv", ".yaml", ".yml", ".txt", ".md"}]


def test_fixtures_contain_no_emails_or_personal_contact_fields() -> None:
    problems: list[str] = []
    for p in _text_files(ROOT / "tests" / "fixtures"):
        text = p.read_text("utf-8", errors="replace")
        for m in set(EMAIL.findall(text)) - ALLOWED_EMAILS:
            problems.append(f"{p.relative_to(ROOT)}: e-mail {m}")
        if p.suffix == ".json":
            for hit in find_personal(json.loads(text)):
                problems.append(f"{p.relative_to(ROOT)}: {hit}")
        if p.parts[-2] == "ctgov" and PHONE.search(text):
            problems.append(f"{p.relative_to(ROOT)}: phone number")
    assert not problems, "\n".join(problems[:20])


@pytest.mark.parametrize("pattern", ["data/raw/*/*.jsonl.gz", "data/derived/*.jsonl.gz"])
def test_committed_data_contains_no_personal_fields(pattern: str) -> None:
    problems: list[str] = []
    for p in sorted(ROOT.glob(pattern)):
        with gzip.open(p, "rt", encoding="utf-8") as fh:
            for i, line in enumerate(fh):
                if not line.strip():
                    continue
                obj = json.loads(line)
                for hit in find_personal(obj.get("payload", obj)):
                    problems.append(f"{p.relative_to(ROOT)} line {i + 1}: {hit}")
    assert not problems, "\n".join(problems[:20])


def test_published_site_contains_no_email_addresses() -> None:
    site = ROOT / "site" / "dist"
    if not site.exists():
        pytest.skip("no built site in this checkout")
    problems = [f"{p.relative_to(ROOT)}: {m}" for p in _text_files(site)
                for m in set(EMAIL.findall(p.read_text("utf-8", errors="replace"))) - ALLOWED_EMAILS]
    assert not problems, "\n".join(problems[:20])


def test_copyrighted_feeds_store_only_market_relevant_short_excerpts(repo_root: Path) -> None:
    """Review round 1, M5 (closed in round 2): no off-topic article of a copyrighted feed is
    kept in ``data/raw``, and no stored excerpt exceeds the adapter's cap."""
    from event_radar.entities import EntityLinker
    from event_radar.market import find_market
    from event_radar.sources import ALL_SOURCES
    from event_radar.storage import DataStore

    store = DataStore(repo_root / "data")
    linkers: dict[str, EntityLinker] = {}
    checked = 0
    for cls in ALL_SOURCES:
        if not getattr(cls, "copyrighted", False) or not getattr(cls, "relevance_filter", True):
            continue
        for rec in store.iter_raw(cls.id):
            if rec.market not in linkers:
                linkers[rec.market] = EntityLinker(find_market(rec.market, repo_root / "markets"))
            title, desc = rec.payload.get("title", ""), rec.payload.get("description") or ""
            assert linkers[rec.market].is_relevant(title, desc), f"off-topic record stored: {cls.id} {rec.record_id}"
            assert len(desc) <= cls.PRESS_EXCERPT_CHARS, f"excerpt too long: {cls.id} {rec.record_id}"
            checked += 1
    assert checked or not (repo_root / "data" / "raw" / "statnews").exists()


def test_credentials_in_urls_never_reach_stored_provenance_or_health(tmp_path: Path, monkeypatch) -> None:
    """Review round 2, H2: openFDA takes its key as a URL parameter; the URL is stored with
    every raw record and quoted in errors that land in the public source-health file."""
    from datetime import UTC, datetime

    from event_radar import pipeline
    from event_radar.net import Response
    from event_radar.privacy import redact_url
    from event_radar.sources.openfda import DrugsFda

    assert redact_url("https://api.fda.gov/x.json?search=a:b&api_key=SECRET123&limit=1") == \
        "https://api.fda.gov/x.json?search=a:b&api_key=REDACTED&limit=1"
    assert redact_url("HTTP 500 for https://h/p?token=abc after 4 attempts") == "HTTP 500 for https://h/p?token=REDACTED after 4 attempts"
    assert redact_url("https://h/p?monkey=1&q=key") == "https://h/p?monkey=1&q=key"

    class Client:
        request_count = 0

        def get(self, url: str, **kw: object) -> Response:
            self.request_count += 1
            assert "api_key=SECRET123" in url  # the key is sent ...
            if "drugsfda" in url:
                return Response(url, 500, b"boom")
            return Response(url, 200, b'{"results": []}')

    monkeypatch.setenv("OPENFDA_API_KEY", "SECRET123")
    monkeypatch.setattr(pipeline, "make_client", lambda s, store: Client())
    monkeypatch.setattr(pipeline, "enabled_sources", lambda market: [DrugsFda()])
    s = pipeline.Settings(data_dir=tmp_path / "data", markets_dir=ROOT / "markets",
                          now=datetime(2026, 12, 14, tzinfo=UTC))
    health = pipeline.stage_ingest(s)
    stored = (tmp_path / "data" / "state" / "source_health.json").read_text("utf-8")
    assert health["openfda_drugsfda"].error and "SECRET123" not in stored  # ... but never written down
    rec = DrugsFda().record(pipeline.FetchContext(client=Client(), market=s.market(), store=s.store(), now=s.now,
                                                  since=s.ingest_since, linker=None),  # type: ignore[arg-type]
                            Response("https://api.fda.gov/drug/drugsfda.json?search=x&api_key=SECRET123", 200, b"{}"),
                            "id1", "kind", {"a": 1})
    assert "SECRET123" not in rec.model_dump_json() and "api_key=REDACTED" in rec.provenance.request_url
