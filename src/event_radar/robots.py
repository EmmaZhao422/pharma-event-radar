"""robots.txt parsing and matching per RFC 9309, independent of the Python version.

Why this module exists: ``urllib.robotparser`` in Python 3.11 and 3.12 throws away a
group when a blank line follows its ``User-agent`` line. ClinicalTrials.gov writes its
file exactly that way::

    User-agent: *

    Disallow: /api/

so the standard-library parser on 3.11/3.12 saw *no rules at all* and allowed
``/api/``, while 3.13 blocked it. The first scheduled run of this project (Python
3.12) therefore fetched an endpoint the README said was blocked. A crawler's
obedience must not depend on the interpreter, so the rules are parsed here
(see ``docs/reviews/2026-12-12-round1.md``, finding C1).

Implemented (RFC 9309 section 2.2):

* groups: one or more ``User-agent`` lines followed by ``Allow`` / ``Disallow`` rules;
  blank lines, comments and unknown records (``Crawl-delay``, ``Sitemap``) never end
  or split a group;
* the group whose product token matches ours applies; otherwise the ``*`` group;
  several matching groups are merged;
* the longest matching rule wins; on a tie ``Allow`` wins; ``*`` matches any sequence
  and a trailing ``$`` anchors the end of the path;
* ``/robots.txt`` itself is always fetchable; no applicable rule means allowed.

Deliberately conservative choices: rules are matched against both the raw and the
percent-decoded path, and a ``Disallow`` that matches either form counts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit

MAX_BYTES = 512 * 1024  # RFC 9309 s2.5: parsers must handle at least 500 kibibytes

DISALLOW_ALL = "User-agent: *\nDisallow: /\n"


def product_token(user_agent: str) -> str:
    """``event-radar/0.1 (contact)`` -> ``event-radar``."""
    head = user_agent.strip().split("/", 1)[0].split()
    return head[0].lower() if head else ""


@dataclass
class _Group:
    agents: list[str] = field(default_factory=list)
    rules: list[tuple[bool, str]] = field(default_factory=list)  # (allow, pattern)


def _compile(pattern: str) -> re.Pattern[str]:
    anchored = pattern.endswith("$")
    body = pattern[:-1] if anchored else pattern
    rx = "".join(".*" if ch == "*" else re.escape(ch) for ch in body)
    return re.compile(rx + ("$" if anchored else ""), re.DOTALL)


class RobotsRules:
    """Parsed robots.txt; ``allowed(user_agent, url)`` answers the only question we ask."""

    def __init__(self, text: str) -> None:
        self.groups: list[_Group] = []
        self._parse(text[:MAX_BYTES])

    def _parse(self, text: str) -> None:
        current: _Group | None = None
        last_was_agent = False
        # A UTF-8 byte-order mark must not hide the first ``User-agent`` line. It arrives
        # either decoded (U+FEFF) or, when the file is served as text/plain without a
        # charset and the HTTP library falls back to ISO-8859-1, as the three characters
        # "\u00ef\u00bb\u00bf". trialsearch.who.int serves exactly that in front of
        # ``Disallow: /`` (found 2026-12-14; regression fixture in tests/fixtures/misc).
        text = text.lstrip("\ufeff")
        if text.startswith("\u00ef\u00bb\u00bf"):
            text = text[3:]
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line or ":" not in line:
                continue  # blank lines and junk never terminate a group
            key, value = (part.strip() for part in line.split(":", 1))
            key = key.lower()
            if key in ("user-agent", "useragent"):
                if current is None or not last_was_agent:
                    current = _Group()
                    self.groups.append(current)
                current.agents.append(value.lower())
                last_was_agent = True
            elif key in ("allow", "disallow"):
                last_was_agent = False
                if current is None:
                    continue  # a rule before any User-agent line belongs to no group
                if value:  # an empty Disallow/Allow matches nothing
                    current.rules.append((key == "allow", value))
            # any other record (Crawl-delay, Sitemap, Host, ...) is ignored and, unlike a
            # rule line, does not close the run of User-agent lines

    def _rules_for(self, user_agent: str) -> list[tuple[bool, str]]:
        token = product_token(user_agent)
        specific = [g for g in self.groups
                    if any(a != "*" and a and (a == token or a in token) for a in g.agents)]
        chosen = specific or [g for g in self.groups if "*" in g.agents]
        return [rule for g in chosen for rule in g.rules]

    def allowed(self, user_agent: str, url: str) -> bool:
        parts = urlsplit(url)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        if (parts.path or "/") == "/robots.txt":
            return True
        candidates = {path, unquote(path)}
        best_allow = best_disallow = -1
        for allow, pattern in self._rules_for(user_agent):
            for pat in {pattern, unquote(pattern)}:
                rx = _compile(pat)
                if any(rx.match(c) for c in candidates):
                    if allow:
                        best_allow = max(best_allow, len(pat))
                    else:
                        best_disallow = max(best_disallow, len(pat))
        return best_disallow < 0 or best_allow >= best_disallow

    def has_rules(self) -> bool:
        return any(g.rules for g in self.groups)
