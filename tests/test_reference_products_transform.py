"""Pure transform of the licensing CSV (``reference.products``, issue #12)."""
from __future__ import annotations

import pytest

from tests.payloads.licences.catalogue import KNOWN, PLANS, catalogue_csv
from worker.collectors.reference_products import (
    CatalogueError,
    decode_csv,
    find_csv_link,
    looks_like_html,
    parse_catalogue,
)


def test_parses_products_and_service_plans():
    cat = parse_catalogue(decode_csv(catalogue_csv(60)))
    assert len(cat.products) == 60
    assert cat.rows_skipped == 0
    by_id = {p["sku_id"]: p for p in cat.products}
    guid, string_id, name = KNOWN[0]
    assert by_id[guid]["string_id"] == string_id
    assert by_id[guid]["display_name"] == name
    assert by_id[guid]["service_plan_ids"] == [PLANS[0][0], PLANS[1][0]]
    plans = {p["service_plan_id"]: p for p in cat.service_plans}
    assert plans[PLANS[2][0]] == {
        "service_plan_id": PLANS[2][0], "service_plan_name": "CONTOSO_BI",
        "friendly_name": "Contoso BI Pro", "raw_json": None,
    }
    assert cat.rows_read == sum(1 + i % 3 for i in range(1, 61))


def test_byte_order_mark_is_optional():
    with_bom = parse_catalogue(decode_csv(catalogue_csv(60, bom=True)))
    without = parse_catalogue(decode_csv(catalogue_csv(60, bom=False)))
    assert with_bom.products == without.products


def test_windows_1252_is_decoded():
    text = decode_csv("Product_Display_Name\nCaf\xe9".encode("cp1252"))
    assert text.endswith("Café")


def test_quoted_names_with_commas_survive():
    extra = [("Contoso Suite, with extras", "CONTOSO_EXTRAS", "aaaaaaaa-0000-4000-8000-000000000999",
              "CONTOSO_MAIL", PLANS[0][0], "Contoso Mail (Plan 2)")]
    cat = parse_catalogue(decode_csv(catalogue_csv(60, extra=extra)))
    names = {p["sku_id"]: p["display_name"] for p in cat.products}
    assert names["aaaaaaaa-0000-4000-8000-000000000999"] == "Contoso Suite, with extras"


def test_guids_are_lower_cased_and_bad_rows_skipped():
    extra = [
        ("Upper", "UPPER", "AAAAAAAA-0000-4000-8000-000000000777", "P", PLANS[0][0], "X"),
        ("No guid", "NOGUID", "not-a-guid", "P", PLANS[0][0], "X"),
        ("Blank", "BLANK", "", "", "", ""),
    ]
    cat = parse_catalogue(decode_csv(catalogue_csv(60, extra=extra)))
    ids = {p["sku_id"] for p in cat.products}
    assert "aaaaaaaa-0000-4000-8000-000000000777" in ids
    assert cat.rows_skipped == 2


def test_most_common_friendly_name_wins():
    plan = "bbbbbbbb-0000-4000-8000-0000000000ff"
    extra = [
        (f"P{i}", f"P{i}", f"aaaaaaaa-0000-4000-8000-0000000008{i:02d}", "ODD", plan, name)
        for i, name in enumerate(["Odd plan", "Odd Plan", "Odd Plan", "Odd plan (old)"])
    ]
    cat = parse_catalogue(decode_csv(catalogue_csv(60, extra=extra)))
    plans = {p["service_plan_id"]: p for p in cat.service_plans}
    assert plans[plan]["friendly_name"] == "Odd Plan"


def test_missing_columns_are_refused():
    with pytest.raises(CatalogueError, match="missing"):
        parse_catalogue("Product_Display_Name,GUID\nX,aaaaaaaa-0000-4000-8000-000000000001\n")


def test_an_html_page_is_refused():
    with pytest.raises(CatalogueError):
        parse_catalogue("<!DOCTYPE html><html><body>Sorry</body></html>")


def test_too_few_products_is_not_the_real_file():
    with pytest.raises(CatalogueError, match="3 products"):
        parse_catalogue(decode_csv(catalogue_csv(3)))
    assert len(parse_catalogue(decode_csv(catalogue_csv(3)), min_products=3).products) == 3


def test_empty_file_is_refused():
    with pytest.raises(CatalogueError):
        parse_catalogue("")


def test_finds_the_csv_link_on_the_learn_page():
    html = (
        '<p>Download <a href="https://download.microsoft.com/download/1/2/3/new-guid/'
        'Product%20names%20and%20service%20plan%20identifiers%20for%20licensing.csv" '
        'data-linktype="external">the CSV</a></p>'
        '<a href="https://download.microsoft.com/other/unrelated.csv">other</a>'
    )
    assert find_csv_link(html) == (
        "https://download.microsoft.com/download/1/2/3/new-guid/"
        "Product%20names%20and%20service%20plan%20identifiers%20for%20licensing.csv"
    )
    assert find_csv_link("<p>No link here</p>") is None
    assert find_csv_link('<a href="https://evil.example/licensing.csv">x</a>') is None


def test_html_sniffing():
    assert looks_like_html(b"  <!DOCTYPE html><html>")
    assert looks_like_html(b"<html lang=en>")
    assert not looks_like_html(catalogue_csv(1))
