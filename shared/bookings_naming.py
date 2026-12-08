"""The Bookings naming check (issue #20, ``docs/plan/insights.md``).

A Bookings calendar is *named after the organisation* when its display name
contains the organisation's name or one of the acronyms an administrator sets
in Settings. Pure functions, so the page, the API and (from phase 2) the
Concerns engine all apply the same rule.

* The organisation name is compared without legal suffixes ("Pty Ltd", "Inc"
  …), bracketed text and punctuation, so "Contoso Pty Ltd" matches a calendar
  called "Contoso bookings".
* Acronyms match whole words only, so "IT" matches "IT help desk" but not
  "Fitness classes".
* Matching ignores case and accents.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

#: Legal-entity words dropped from the end of the organisation name.
LEGAL_SUFFIXES = frozenset({
    "ab", "ag", "as", "asa", "bv", "co", "company", "corp", "corporation", "gmbh", "inc",
    "incorporated", "kk", "limited", "llc", "llp", "lp", "ltd", "nv", "oy", "plc", "pte",
    "pty", "sa", "sarl", "sas", "spa", "srl",
})
#: Longest acronym list and acronym accepted (Settings validates against these).
MAX_ACRONYMS = 20
MAX_ACRONYM_LENGTH = 40

_BRACKETS = re.compile(r"[\(\[\{][^\)\]\}]*[\)\]\}]")
_NON_WORD = re.compile(r"[^\w]+", re.UNICODE)


def _fold(text: str) -> str:
    """Lower case, accents removed, punctuation to single spaces."""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(_NON_WORD.sub(" ", stripped.casefold()).replace("_", " ").split())


def core_organisation_name(name: str | None) -> str:
    """The organisation name as matched: folded, no brackets, no legal suffix."""
    if not name:
        return ""
    words = _fold(_BRACKETS.sub(" ", name)).split()
    while words and words[-1] in LEGAL_SUFFIXES:
        words.pop()
    return " ".join(words)


def parse_acronyms(value: str | Iterable[str] | None) -> list[str]:
    """``"CTS, cts , HR"`` → ``["CTS", "HR"]``: trimmed, de-duplicated (case-insensitive)."""
    if value is None:
        return []
    parts = value.replace(";", ",").replace("\n", ",").split(",") if isinstance(value, str) else value
    out: list[str] = []
    seen: set[str] = set()
    for part in parts:
        text = " ".join(str(part).split())
        if not text or _fold(text) in seen:
            continue
        seen.add(_fold(text))
        out.append(text)
    return out


@dataclass(frozen=True)
class NamingResult:
    named_after_organisation: bool
    #: What matched: the organisation name or an acronym, as configured.
    matched: str | None = None


def check_name(
    display_name: str | None, organisation_name: str | None, acronyms: Iterable[str] = ()
) -> NamingResult:
    """Does ``display_name`` contain the organisation name or an acronym?"""
    folded = _fold(display_name or "")
    if not folded:
        return NamingResult(False)
    padded = f" {folded} "
    core = core_organisation_name(organisation_name)
    # The name matches anywhere (tenants often glue it onto a word, as in
    # "ContosoCare"); acronyms are short and ambiguous, so they need word edges.
    if core and core in folded:
        return NamingResult(True, organisation_name)
    for acronym in acronyms:
        a = _fold(acronym)
        if a and f" {a} " in padded:
            return NamingResult(True, acronym)
    return NamingResult(False)
