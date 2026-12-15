"""Data minimisation at the ingest boundary.

Public records often carry personal data that this project has no use for: the names
of FDA reviewers and company regulatory staff in the openFDA Complete Response Letter
archive, investigator names, phone numbers and e-mail addresses in ClinicalTrials.gov
contact modules, bylines and author e-mail addresses in news feeds. The product is
about drugs, companies and dates, so such fields are dropped before a raw record is
hashed and stored (``SourceAdapter.record``), and e-mail addresses are removed from
every stored string and from event titles and summaries (``SourceAdapter.event``).

Deliberately kept: names of organisations, and author strings of scientific papers
(bibliographic data needed to identify a publication).
"""

from __future__ import annotations

import re
from typing import Any

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
EMAIL_PLACEHOLDER = "[e-mail removed]"

# Keys whose values name or locate a natural person. Compared case-insensitively and
# without underscores, so ``approver_name`` and ``approverName`` are the same key.
PERSONAL_KEYS = frozenset({
    # openFDA transparency/crl (Complete Response Letters)
    "approvername", "approvertitle", "approvercenter", "companyrep", "companyaddress",
    # ClinicalTrials.gov API v2
    "contacts", "centralcontacts", "overallofficials", "investigatorfullname", "investigatortitle",
    "investigatoraffiliation", "pointofcontact",
    # generic (a bare "phone" key is not listed: in SEC company records it is the switchboard;
    # personal phone numbers sit under the contact keys above, which are dropped whole)
    "email", "emailaddress", "author", "creator", "byline", "dccreator",
})


# Query parameters that carry a credential. openFDA and several price APIs take their
# key in the URL; a URL is stored as provenance in every raw record and quoted in error
# messages that end up in the public source-health file, so the value must never survive.
_SECRET_PARAM = re.compile(r"(?i)([?&](?:api[_-]?key|apikey|access[_-]?token|token|key|secret|password)=)[^&#\s]+")
SECRET_PLACEHOLDER = "REDACTED"


def redact_url(text: str) -> str:
    """Replace credential values in URLs (anywhere in ``text``) with ``REDACTED``."""
    return _SECRET_PARAM.sub(lambda m: m.group(1) + SECRET_PLACEHOLDER, text) if "=" in text else text


def _norm(key: str) -> str:
    return re.sub(r"[^a-z]", "", key.lower())


def scrub_text(text: str) -> str:
    """Replace e-mail addresses in free text."""
    return EMAIL.sub(EMAIL_PLACEHOLDER, text) if "@" in text else text


def strip_personal(obj: Any) -> Any:
    """Copy of a JSON-like payload without personal keys and without e-mail addresses."""
    if isinstance(obj, dict):
        return {k: strip_personal(v) for k, v in obj.items() if _norm(str(k)) not in PERSONAL_KEYS}
    if isinstance(obj, list):
        return [strip_personal(v) for v in obj]
    if isinstance(obj, str):
        return scrub_text(obj)
    return obj


def find_personal(obj: Any, path: str = "") -> list[str]:
    """Paths of personal keys and e-mail addresses in a payload (used by the hygiene test)."""
    hits: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            here = f"{path}/{k}"
            if _norm(str(k)) in PERSONAL_KEYS and v not in (None, "", [], {}):
                hits.append(here)
            hits.extend(find_personal(v, here))
    elif isinstance(obj, list):
        for v in obj:
            hits.extend(find_personal(v, path + "[]"))
    elif isinstance(obj, str) and "@" in obj and EMAIL.search(obj):
        hits.append(f"{path} (e-mail)")
    return hits
