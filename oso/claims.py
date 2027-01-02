"""Shared confirmation-claim and flag rules (standard library only).

Used by review-queue sanitizing, triage validation and the CI export scanner so
all three apply the same rule. A negative guard such as "not a planet
confirmation" or "never confirms a planet" is allowed; positive confirmation
wording, truthy confirmation/promotion flags and unknown confirmation statuses
are rejected.
"""

from __future__ import annotations

import re
from typing import Any

ALLOWED_PIXEL_VERDICTS = frozenset({
    "on_target", "off_target", "inconclusive", "no_data", "not_checked", "not_applicable",
})
SAFE_CONFIRMATION_STATUSES = frozenset({
    "not_a_planet_confirmation", "off_target_not_a_planet_confirmation",
})
FALSE_ONLY_KEYS = frozenset({
    "planet_confirmation", "promoted", "pixel_planet_confirmation",
})
SAFE_TOKENS = re.compile(r"(?:off_target_)?not_a_planet_confirmation", re.IGNORECASE)
SAFE_NEGATIONS = (
    re.compile(r"\bnot\s+a\s+planet\s+confirmation\b", re.IGNORECASE),
    re.compile(r"\bnever\s+a\s+planet\s+confirmation\b", re.IGNORECASE),
    re.compile(
        r"\bno\s+(?:entry|dip|signal|candidate|object|row|star)\b[^.;]*?"
        r"\bis\s+a\s+planet\s+confirmation\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bnever\s+(?:promoted\s+(?:or\s+)?)?(?:shown\s+as\s+)?planet\s+confirmations?\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bnot\s+shown\s+as\s+planet\s+confirmations?\b", re.IGNORECASE),
    re.compile(r"\bnever\s+confirms?\b", re.IGNORECASE),
    re.compile(r"\bnot\s+confirm(?:ed|s)?\b", re.IGNORECASE),
    re.compile(r"\bunconfirmed\b", re.IGNORECASE),
    re.compile(r"\bnot\s+promoted\b", re.IGNORECASE),
    re.compile(r"\bconfirmation\s+guard\b", re.IGNORECASE),
    re.compile(r"\bno\s+planet\s+confirmation\b", re.IGNORECASE),
    re.compile(r"\b(?:can|could|do|does|did)\s+not\s+confirm\b", re.IGNORECASE),
    re.compile(r"\bcannot\s+confirm\b", re.IGNORECASE),
)
POSITIVE_CLAIM = re.compile(
    r"\bconfirm(?:s|ed|ing)?\b|\bconfirmation\b|\bplanet\s+confirmation\b|"
    r"\bconfirmation\s+of\s+a\s+planet\b|\bconfirmed\s+planet\b|"
    r"(?:planet|dip|signal|object)[_ -]?(?:confirmed|confirmation)\b|"
    r"\b(?:confirmed|confirmation)[_ -]?(?:planet|candidate|dip|signal)\b",
    re.IGNORECASE,
)
FLAG_KEY_RE = re.compile(
    r"(?:^|_)(?:confirm(?:ed|s|ation)?|promot(?:ed|ion)?)(?:_|$)", re.IGNORECASE,
)
TRUTHY_STRINGS = frozenset({
    "true", "yes", "1", "confirmed", "promoted", "planet confirmation", "confirmed planet",
})
FALSEY_STRINGS = frozenset({"", "false", "no", "0", "none", "null"})


def text_has_confirmation_claim(text: Any) -> bool:
    """Return True if text contains a positive confirmation claim."""
    if not isinstance(text, str) or not text.strip():
        return False
    cleaned = SAFE_TOKENS.sub(" ", text)
    for pattern in SAFE_NEGATIONS:
        cleaned = pattern.sub(" ", cleaned)
    return bool(POSITIVE_CLAIM.search(cleaned))


def _truthy_flag(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        text = value.strip().lower()
        if text in FALSEY_STRINGS or text in SAFE_CONFIRMATION_STATUSES:
            return False
        if text_has_confirmation_claim(value):
            return True
        return text in TRUTHY_STRINGS
    if isinstance(value, (list, dict)):
        return bool(value)
    return value is not None


def find_confirmation_claims(obj: Any, path: str = "$") -> list[str]:
    """Return problems for positive claims, truthy flags or unsafe statuses."""
    issues: list[str] = []
    if isinstance(obj, str):
        if text_has_confirmation_claim(obj):
            issues.append(f"{path}: positive confirmation claim in {obj!r}")
        return issues
    if isinstance(obj, dict):
        for key, value in obj.items():
            here = f"{path}.{key}"
            key_l = str(key).lower()
            if key_l in FALSE_ONLY_KEYS:
                if value is not False:
                    issues.append(f"{here}: {key} must be false, found {value!r}")
                continue
            if key_l == "n_planet_confirmations":
                if value not in (0, None):
                    issues.append(f"{here}: {key} must be 0, found {value!r}")
                continue
            if key_l == "confirmation_status":
                if not (isinstance(value, str) and value in SAFE_CONFIRMATION_STATUSES):
                    issues.append(
                        f"{here}: confirmation_status must be a not-a-planet-confirmation value, "
                        f"found {value!r}"
                    )
                continue
            if key_l in ("verdict", "pixel_verdict") and isinstance(value, str):
                if value not in ALLOWED_PIXEL_VERDICTS:
                    issues.append(f"{here}: unexpected pixel verdict {value!r}")
                continue
            if FLAG_KEY_RE.search(key_l):
                if _truthy_flag(value):
                    issues.append(f"{here}: truthy confirmation/promotion flag {key}={value!r}")
                continue
            if isinstance(value, str):
                if text_has_confirmation_claim(value):
                    issues.append(f"{here}: positive confirmation claim in {value!r}")
            else:
                issues.extend(find_confirmation_claims(value, here))
    elif isinstance(obj, list):
        for idx, value in enumerate(obj):
            here = f"{path}[{idx}]"
            if isinstance(value, str):
                if text_has_confirmation_claim(value):
                    issues.append(f"{here}: positive confirmation claim in {value!r}")
            else:
                issues.extend(find_confirmation_claims(value, here))
    return issues
