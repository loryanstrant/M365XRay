"""Identity resolution (issue #7): normalisation, principal rows, resolution.

Pure functions first, against synthetic Contoso payloads in
``tests/payloads/principals/``; then the database lookup and the per-run
:class:`Resolver` telemetry.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from shared import principals as p

PAYLOADS = Path(__file__).parent / "payloads" / "principals"
ADELE = "11111111-aaaa-4aaa-8aaa-000000000001"
ALEX = "11111111-aaaa-4aaa-8aaa-000000000002"
MEGAN = "11111111-aaaa-4aaa-8aaa-000000000003"


def _load(name: str) -> dict:
    return json.loads((PAYLOADS / name).read_text(encoding="utf-8"))


def _all_rows() -> list[dict]:
    return [r for u in _load("users_page.json")["value"] for r in p.rows_from_user(u)]


# --- normalisation ------------------------------------------------------
def test_upn_is_lower_cased_and_trimmed() -> None:
    assert p.normalise_upn("  Adele.Vance@Contoso.COM ") == "adele.vance@contoso.com"
    assert p.normalise_upn("no-at-sign") is None
    assert p.normalise_upn(None) is None


def test_guest_upn_keeps_its_ext_marker() -> None:
    upn = "Alex.Wilber_fabrikam.com#EXT#@contoso.onmicrosoft.com"
    assert p.normalise_upn(upn) == "alex.wilber_fabrikam.com#ext#@contoso.onmicrosoft.com"


def test_email_drops_smtp_prefix_either_case() -> None:
    assert p.normalise_email("SMTP:Adele@Contoso.com") == "adele@contoso.com"
    assert p.normalise_email("smtp:adele@contoso.com") == "adele@contoso.com"
    assert p.normalise_email("not an address") is None


def test_only_smtp_proxy_addresses_are_kept_once_each() -> None:
    proxies = _load("users_page.json")["value"][0]["proxyAddresses"]
    assert p.smtp_proxy_addresses(proxies) == [
        "adele.vance@contoso.com",
        "adele@contoso.onmicrosoft.com",
    ]


@pytest.mark.parametrize(
    "url",
    [
        "https://contoso-my.sharepoint.com/personal/adele_contoso_com",
        "https://Contoso-My.SharePoint.com/personal/Adele_Contoso_Com/",
        "https://contoso-my.sharepoint.com/personal/adele_contoso_com/Documents/Plan%20A.docx?web=1#x",
    ],
)
def test_onedrive_url_reduces_to_the_personal_site_root(url: str) -> None:
    assert p.normalise_onedrive_url(url) == "https://contoso-my.sharepoint.com/personal/adele_contoso_com"


@pytest.mark.parametrize(
    "url", ["https://contoso.sharepoint.com/sites/marketing", "not a url", "", None]
)
def test_non_personal_urls_are_not_onedrive(url) -> None:
    assert p.normalise_onedrive_url(url) is None


def test_object_ids_are_lower_cased_guids() -> None:
    assert p.normalise_object_id("{11111111-AAAA-4AAA-8AAA-000000000002}") == ALEX
    assert p.normalise_object_id("not-a-guid") is None


def test_concealed_names_are_detected() -> None:
    assert p.is_concealed("3F2504E04F8911D39A0C0305E82C3301")
    assert not p.is_concealed("adele@contoso.com")
    assert not p.is_concealed(ADELE)


def test_classify() -> None:
    assert p.classify(ADELE.upper()) == (p.OBJECT_ID, ADELE)
    assert p.classify("SMTP:Adele@contoso.com") == (p.SMTP, "adele@contoso.com")
    assert p.classify("Adele@contoso.com") == (p.UPN, "adele@contoso.com")
    assert p.classify("https://contoso-my.sharepoint.com/personal/a_b/") == (
        p.ONEDRIVE_URL,
        "https://contoso-my.sharepoint.com/personal/a_b",
    )
    assert p.classify("https://contoso.sharepoint.com/sites/x") is None
    assert p.classify("   ") is None


# --- rows from payloads ---------------------------------------------------
def test_rows_from_a_member_cover_every_identifier() -> None:
    rows = p.rows_from_user(_load("users_page.json")["value"][0])
    kinds = {(r["kind"], r["identifier"]) for r in rows}
    assert kinds == {
        (p.OBJECT_ID, ADELE),
        (p.UPN, "adele.vance@contoso.onmicrosoft.com"),
        (p.SMTP, "adele.vance@contoso.com"),
        (p.PROXY, "adele.vance@contoso.com"),
        (p.PROXY, "adele@contoso.onmicrosoft.com"),
        (p.ONEDRIVE_URL, "https://contoso-my.sharepoint.com/personal/adele_vance_contoso_onmicrosoft_com"),
    }
    assert {r["object_id"] for r in rows} == {ADELE}
    assert {r["principal_type"] for r in rows} == {"user"}


def test_guest_rows_are_typed_guest_with_a_normalised_id() -> None:
    rows = p.rows_from_user(_load("users_page.json")["value"][1])
    assert {r["principal_type"] for r in rows} == {"guest"}
    assert {r["object_id"] for r in rows} == {ALEX}


def test_a_payload_without_a_valid_id_gives_no_rows() -> None:
    assert p.rows_from_user(_load("users_page.json")["value"][3]) == []
    assert p.rows_from_user({}) == []


def test_an_empty_page_gives_no_rows() -> None:
    assert [r for u in _load("users_page_empty.json")["value"] for r in p.rows_from_user(u)] == []


def test_group_and_onedrive_rows() -> None:
    gid = "22222222-bbbb-4bbb-8bbb-000000000001"
    rows = p.rows_from_group({"id": gid, "mail": "Marketing@contoso.com",
                              "proxyAddresses": ["SMTP:marketing@contoso.com"]})
    assert {(r["kind"], r["principal_type"]) for r in rows} == {
        (p.OBJECT_ID, "group"), (p.SMTP, "group"), (p.PROXY, "group")
    }
    row = p.onedrive_row(ADELE, "https://contoso-my.sharepoint.com/personal/adele_contoso_com/")
    assert row and row["kind"] == p.ONEDRIVE_URL and row["object_id"] == ADELE
    assert p.onedrive_row("bad", "https://contoso-my.sharepoint.com/personal/x") is None


# --- pure resolution --------------------------------------------------------
def _mapping(rows: list[dict]) -> dict[str, list[tuple[str, str]]]:
    m: dict[str, list[tuple[str, str]]] = {}
    for r in rows:
        m.setdefault(r["identifier"], []).append((r["kind"], r["object_id"]))
    return m


def test_resolve_usage_report_rows() -> None:
    values = [r["userPrincipalName"] for r in _load("usage_report_rows.json")["value"]]
    res = p.resolve(values, _mapping(_all_rows()))
    assert res.get("ADELE.VANCE@contoso.onmicrosoft.com") == ADELE  # UPN, any case
    assert res.get("adele@contoso.onmicrosoft.com") == ADELE  # proxy address
    assert res.get("alex.wilber_fabrikam.com#EXT#@contoso.onmicrosoft.com") == ALEX
    assert res.get("Megan.Bowen@Contoso.com") == MEGAN
    assert res.get(values[4]) == ADELE  # OneDrive URL to a file in it
    assert res.get(MEGAN) == MEGAN  # a known object ID
    assert res.concealed == ["3F2504E04F8911D39A0C0305E82C3301"]
    assert res.unresolved == ["nestor.wilke@contoso.com"]
    assert res.empty == 1
    # The duplicate Megan row is resolved once.
    assert len(res.resolved) == 6


def test_unknown_object_id_is_unresolved() -> None:
    res = p.resolve(["99999999-aaaa-4aaa-8aaa-000000000009"], {})
    assert res.unresolved == ["99999999-aaaa-4aaa-8aaa-000000000009"]


def test_object_id_kind_wins_over_a_stale_proxy() -> None:
    ident = "shared@contoso.com"
    mapping = {ident: [(p.PROXY, "old-object"), (p.UPN, "new-object")]}
    assert p.resolve([ident], mapping).get(ident) == "new-object"


# --- database ----------------------------------------------------------------
@pytest.mark.asyncio
async def test_upsert_and_resolve_through_the_database(session) -> None:
    n = await p.upsert_principals(session, _all_rows(), run_id=1)
    await session.commit()
    assert n == len(_all_rows())
    values = [r["userPrincipalName"] for r in _load("usage_report_rows.json")["value"]]
    res = await p.resolve_identifiers(session, values)
    assert res.get("Megan.Bowen@Contoso.com") == MEGAN
    assert res.unresolved == ["nestor.wilke@contoso.com"]


@pytest.mark.asyncio
async def test_upsert_is_idempotent_and_refreshes(session) -> None:
    rows = _all_rows()
    await p.upsert_principals(session, rows, run_id=1)
    moved = [{**rows[0], "object_id": MEGAN}]
    await p.upsert_principals(session, moved, run_id=2)
    await session.commit()
    res = await p.resolve_identifiers(session, [ADELE])
    assert res.get(ADELE) == MEGAN


@pytest.mark.asyncio
async def test_resolver_counts_for_run_telemetry(session) -> None:
    await p.upsert_principals(session, _all_rows())
    await session.commit()
    values = [r["userPrincipalName"] for r in _load("usage_report_rows.json")["value"]]
    resolver = p.Resolver()
    first = await resolver.resolve(session, values[:5])
    second = await resolver.resolve(session, values)  # cached values not looked up twice
    assert first["Megan.Bowen@Contoso.com"] == MEGAN
    assert len(second) == 6
    t = resolver.telemetry()
    assert t["resolved"] == 6
    assert t["unresolved"] == 1
    assert t["concealed"] == 1
    assert t["empty"] == 1
    assert t["unresolved_sample"] == ["nestor.wilke@contoso.com"]
