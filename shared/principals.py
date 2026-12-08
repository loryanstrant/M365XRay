"""Identity resolution: every known identifier → Entra object ID.

``docs/plan/architecture.md`` → Identity resolution. Sources that give a UPN,
an email address or a OneDrive URL (usage reports, search results, Power BI,
Bookings) resolve it here at ingest. The original value is kept by the caller;
what could not be resolved is counted in the run telemetry
(:meth:`Resolver.telemetry` → ``CollectorResult.detail["principals"]``).

The normalisation and resolution logic are pure functions (unit-tested against
``tests/payloads/principals/``); the database part is a bulk lookup and a bulk
upsert on the ``principals`` table.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote, urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.history_models import Principal
from shared.upsert import bulk_upsert

OBJECT_ID = "object_id"
UPN = "upn"
SMTP = "smtp"
PROXY = "proxy"
ONEDRIVE_URL = "onedrive_url"
#: When one identifier maps to different objects under different kinds, the
#: earlier kind wins (an object ID is authoritative; a stale proxy is not).
KIND_PRIORITY = (OBJECT_ID, UPN, SMTP, PROXY, ONEDRIVE_URL)

_GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
# Concealed usage-report names (admin/reportSettings displayConcealedNames) are
# 32-character upper-case hex hashes in place of the UPN / display name.
_CONCEALED = re.compile(r"^[0-9A-F]{32}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_LOOKUP_CHUNK = 1000


# ---------------------------------------------------------------------------
# Normalisation (pure)
# ---------------------------------------------------------------------------
def normalise_object_id(value: str | None) -> str | None:
    """A lower-case GUID, or None if ``value`` is not one."""
    if not value:
        return None
    v = value.strip().strip("{}").lower()
    return v if _GUID.match(v) else None


def normalise_upn(value: str | None) -> str | None:
    """UPNs compare case-insensitively: trimmed and lower-cased (guest ``#EXT#`` kept)."""
    if not value:
        return None
    v = value.strip().lower()
    return v if "@" in v else None


def normalise_email(value: str | None) -> str | None:
    """An SMTP address, lower-cased, with any ``smtp:`` proxy prefix removed."""
    if not value:
        return None
    v = value.strip()
    if v[:5].lower() == "smtp:":
        v = v[5:]
    v = v.strip().lower()
    return v if _EMAIL.match(v) else None


def smtp_proxy_addresses(proxy_addresses: Iterable[str] | None) -> list[str]:
    """The SMTP addresses among ``proxyAddresses`` (X500:, SIP:, SPO: … ignored)."""
    out: list[str] = []
    for p in proxy_addresses or []:
        if isinstance(p, str) and p[:5].lower() == "smtp:":
            addr = normalise_email(p)
            if addr and addr not in out:
                out.append(addr)
    return out


def normalise_onedrive_url(value: str | None) -> str | None:
    """The personal-site root of a OneDrive URL, lower-cased, no trailing slash.

    ``https://contoso-my.sharepoint.com/personal/adele_contoso_com/Documents/x.docx``
    → ``https://contoso-my.sharepoint.com/personal/adele_contoso_com``. Query,
    fragment and percent-encoding are dropped. None if it is not a personal site.
    """
    if not value:
        return None
    try:
        parts = urlsplit(value.strip())
    except ValueError:
        return None
    if not parts.scheme or not parts.netloc:
        return None
    segments = [s for s in unquote(parts.path).split("/") if s]
    if len(segments) < 2 or segments[0].lower() != "personal":
        return None
    return f"https://{parts.netloc.lower()}/personal/{segments[1].lower()}"


def is_concealed(value: str | None) -> bool:
    """True for a concealed usage-report identifier (a 32-hex-digit hash)."""
    return bool(value) and bool(_CONCEALED.match(value.strip()))


def classify(value: str | None) -> tuple[str, str] | None:
    """Guess the kind of a raw identifier and normalise it: ``(kind, normalised)``.

    Object ID → URL → address. An address is returned as ``upn``; lookup tries
    it under every address kind, because a source rarely says whether it gave
    a UPN or a primary SMTP address.
    """
    if not value or not value.strip():
        return None
    if oid := normalise_object_id(value):
        return OBJECT_ID, oid
    v = value.strip()
    if v.lower().startswith(("http://", "https://")):
        url = normalise_onedrive_url(v)
        return (ONEDRIVE_URL, url) if url else None
    if v[:5].lower() == "smtp:":
        addr = normalise_email(v)
        return (SMTP, addr) if addr else None
    if upn := normalise_upn(v):
        return UPN, upn
    return None


# ---------------------------------------------------------------------------
# Principal rows from directory payloads (pure)
# ---------------------------------------------------------------------------
def _row(identifier: str, kind: str, object_id: str, ptype: str, source: str | None) -> dict:
    return {
        "identifier": identifier,
        "kind": kind,
        "object_id": object_id,
        "principal_type": ptype,
        "source": source,
    }


def rows_from_user(user: Mapping[str, Any], *, source: str | None = "entra.users") -> list[dict]:
    """``principals`` rows for one Graph ``user`` (members and guests).

    Reads ``id``, ``userPrincipalName``, ``mail``, ``proxyAddresses``,
    ``userType`` and, when the collector selected it, ``mySite`` (the OneDrive
    URL). Returns nothing for a payload without a valid ``id``.
    """
    oid = normalise_object_id(user.get("id"))
    if not oid:
        return []
    ptype = "guest" if (user.get("userType") or "").lower() == "guest" else "user"
    rows = [_row(oid, OBJECT_ID, oid, ptype, source)]
    if upn := normalise_upn(user.get("userPrincipalName")):
        rows.append(_row(upn, UPN, oid, ptype, source))
    if mail := normalise_email(user.get("mail")):
        rows.append(_row(mail, SMTP, oid, ptype, source))
    for addr in smtp_proxy_addresses(user.get("proxyAddresses")):
        rows.append(_row(addr, PROXY, oid, ptype, source))
    if url := normalise_onedrive_url(user.get("mySite")):
        rows.append(_row(url, ONEDRIVE_URL, oid, ptype, source))
    return _dedupe(rows)


def rows_from_group(group: Mapping[str, Any], *, source: str | None = "entra.groups") -> list[dict]:
    """``principals`` rows for a Graph ``group`` (object ID, mail, SMTP proxies)."""
    oid = normalise_object_id(group.get("id"))
    if not oid:
        return []
    rows = [_row(oid, OBJECT_ID, oid, "group", source)]
    if mail := normalise_email(group.get("mail")):
        rows.append(_row(mail, SMTP, oid, "group", source))
    for addr in smtp_proxy_addresses(group.get("proxyAddresses")):
        rows.append(_row(addr, PROXY, oid, "group", source))
    return _dedupe(rows)


def onedrive_row(
    owner_object_id: str, url: str, *, source: str | None = "onedrive.accounts"
) -> dict | None:
    """A ``principals`` row mapping a OneDrive URL to its owner, or None."""
    oid = normalise_object_id(owner_object_id)
    norm = normalise_onedrive_url(url)
    return _row(norm, ONEDRIVE_URL, oid, "user", source) if oid and norm else None


def _dedupe(rows: list[dict]) -> list[dict]:
    seen: dict[tuple[str, str], dict] = {}
    for r in rows:
        seen.setdefault((r["identifier"], r["kind"]), r)
    return list(seen.values())


# ---------------------------------------------------------------------------
# Resolution (pure)
# ---------------------------------------------------------------------------
@dataclass
class ResolveResult:
    """The outcome of resolving a batch of raw identifiers.

    ``resolved`` maps each *original* value to its object ID. ``unresolved``
    and ``concealed`` keep the original values, in first-seen order.
    """

    resolved: dict[str, str] = field(default_factory=dict)
    unresolved: list[str] = field(default_factory=list)
    concealed: list[str] = field(default_factory=list)
    empty: int = 0

    def get(self, value: str | None) -> str | None:
        return self.resolved.get(value) if value else None


def lookup_candidates(value: str | None) -> list[str]:
    """The normalised identifiers to look a raw value up under."""
    c = classify(value)
    return [c[1]] if c else []


def pick(matches: Sequence[tuple[str, str]]) -> str | None:
    """Choose one object ID from ``(kind, object_id)`` matches by kind priority."""
    rank = {k: i for i, k in enumerate(KIND_PRIORITY)}
    best = sorted(matches, key=lambda m: rank.get(m[0], len(rank)))
    return best[0][1] if best else None


def resolve(
    values: Iterable[str | None],
    mapping: Mapping[str, Sequence[tuple[str, str]]],
) -> ResolveResult:
    """Resolve raw identifiers against ``mapping`` (normalised identifier →
    ``[(kind, object_id), …]``). Pure: the database lookup builds ``mapping``.

    An object ID resolves only when ``principals`` knows it: an ID never seen
    is unresolved, so a deleted or foreign object is not silently treated as
    known.
    """
    result = ResolveResult()
    seen: set[str] = set()
    for raw in values:
        if raw is None or not str(raw).strip():
            result.empty += 1
            continue
        raw = str(raw)
        if raw in seen:
            continue
        seen.add(raw)
        if is_concealed(raw):
            result.concealed.append(raw)
            continue
        oid = None
        for cand in lookup_candidates(raw):
            oid = pick(mapping.get(cand, ()))
            if oid:
                break
        if oid:
            result.resolved[raw] = oid
        else:
            result.unresolved.append(raw)
    return result


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
async def load_mapping(
    session: AsyncSession, identifiers: Iterable[str]
) -> dict[str, list[tuple[str, str]]]:
    """Bulk-read ``principals`` for normalised ``identifiers``."""
    ids = list(dict.fromkeys(i for i in identifiers if i))
    out: dict[str, list[tuple[str, str]]] = {}
    for start in range(0, len(ids), _LOOKUP_CHUNK):
        chunk = ids[start:start + _LOOKUP_CHUNK]
        rows = await session.execute(
            select(Principal.identifier, Principal.kind, Principal.object_id).where(
                Principal.identifier.in_(chunk)
            )
        )
        for ident, kind, oid in rows.all():
            out.setdefault(ident, []).append((kind, oid))
    return out


async def resolve_identifiers(
    session: AsyncSession, values: Iterable[str | None]
) -> ResolveResult:
    """Resolve raw identifiers (UPNs, addresses, OneDrive URLs, object IDs)."""
    values = list(values)
    candidates = [c for v in values if v for c in lookup_candidates(str(v))]
    return resolve(values, await load_mapping(session, candidates))


async def upsert_principals(
    session: AsyncSession, rows: Sequence[dict], *, run_id: int | None = None
) -> int:
    """Insert or refresh ``principals`` rows (from :func:`rows_from_user` etc.)."""
    if run_id is not None:
        rows = [{**r, "last_seen_run_id": run_id} for r in rows]
    update = ["object_id", "principal_type", "source"]
    if run_id is not None:
        update.append("last_seen_run_id")
    return await bulk_upsert(
        session, Principal, rows, index_elements=["identifier", "kind"], update_keys=update
    )


class Resolver:
    """Resolves identifiers for one collector run and keeps the counts.

    Caches results, so a collector can call :meth:`resolve` per page.
    Put :meth:`telemetry` in ``CollectorResult.detail["principals"]``.
    """

    #: How many unresolved values to keep as a sample in the telemetry.
    SAMPLE = 20

    def __init__(self) -> None:
        self._cache: dict[str, str | None] = {}
        self.unresolved: list[str] = []
        self.concealed = 0
        self.empty = 0

    async def resolve(self, session: AsyncSession, values: Iterable[str | None]) -> dict[str, str]:
        """Resolve ``values``; return original → object ID for the resolved ones."""
        values = list(values)
        todo = [v for v in values if v and str(v).strip() and v not in self._cache]
        if todo:
            res = await resolve_identifiers(session, todo)
            for raw in todo:
                if raw in self._cache:
                    continue
                self._cache[raw] = res.resolved.get(raw)
                if raw in res.concealed:
                    self.concealed += 1
                elif raw not in res.resolved:
                    self.unresolved.append(raw)
        self.empty += sum(1 for v in values if v is None or not str(v).strip())
        return {v: self._cache[v] for v in values if v and self._cache.get(v)}

    def telemetry(self) -> dict[str, Any]:
        resolved = sum(1 for v in self._cache.values() if v)
        return {
            "identifiers": len(self._cache),
            "resolved": resolved,
            "unresolved": len(self.unresolved),
            "concealed": self.concealed,
            "empty": self.empty,
            "unresolved_sample": self.unresolved[: self.SAMPLE],
        }
