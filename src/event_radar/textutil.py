"""Small text helpers shared by source adapters."""

from __future__ import annotations

import html
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

_TAG = re.compile(r"<[^>]+>")
_BLOCK = re.compile(r"</(p|div|tr|li|h[1-6]|table|title)>|<br\s*/?>", re.IGNORECASE)
_SCRIPT = re.compile(r"<(script|style|ix:header)\b.*?</\1>", re.IGNORECASE | re.DOTALL)
_WS = re.compile(r"[ \t\r\f\v ]+")
_NON_ENGLISH = re.compile(
    r"\b(de|la|el|los|las|una|para|con|por|del|que|und|der|die|das|für|mit|le|les|des|une|pour|avec|"
    r"da|do|dos|em|uma|com|na|não|aprueba|anuncia|annonce)\b", re.IGNORECASE)
NY = ZoneInfo("America/New_York")


def html_to_text(markup: str, *, keep_lines: bool = False) -> str:
    """Strip tags and entities. With ``keep_lines`` block boundaries become newlines."""
    s = _SCRIPT.sub(" ", markup)
    if keep_lines:
        s = _BLOCK.sub("\n", s)
    s = html.unescape(_TAG.sub(" ", s))
    if keep_lines:
        lines = [_WS.sub(" ", ln).strip() for ln in s.split("\n")]
        return "\n".join(ln for ln in lines if ln)
    return re.sub(r"\s+", " ", s).strip()


def truncate(text: str, n: int) -> str:
    text = text.strip()
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + "…"


def looks_english(title: str) -> bool:
    """Cheap language screen for wire feeds that carry translated duplicates."""
    return len(_NON_ENGLISH.findall(title)) < 2


def market_date(dt: datetime) -> date:
    """Calendar date in New York, the reference clock for US-listed securities."""
    return dt.astimezone(NY).date() if dt.tzinfo else dt.date()


def is_after_close(dt: datetime | None) -> bool:
    """True if the timestamp falls at or after the 16:00 New York close."""
    if dt is None or dt.tzinfo is None:
        return False
    local = dt.astimezone(NY)
    return local.hour >= 16


_ABBREV = re.compile(r"\b(Inc|Corp|Co|Ltd|LLC|plc|No|Dr|Mr|Ms|St|vs|U\.S|U\.K|e\.g|i\.e|approx|Jan|Feb|Mar|Apr|Jun|Jul|Aug"
                     r"|Sep|Sept|Oct|Nov|Dec)\.$")


def first_sentence(text: str, max_len: int = 160) -> str:
    """First sentence of ``text`` (does not stop at "Inc.", "U.S." and similar)."""
    for m in re.finditer(r"[.!?](?=\s+[A-Z\"“(]|\s*$)", text):
        head = text[: m.end()]
        if len(head) >= 20 and not _ABBREV.search(head):
            return truncate(head, max_len)
    return truncate(text, max_len)
