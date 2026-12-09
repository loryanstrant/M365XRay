"""Pure transform and comparison for the cross-tenant policy (issue #28)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from shared.cross_tenant import (
    TransformError,
    compare_partner,
    compare_setting,
    describe,
    normalise_b2b,
    partner_status,
    transform_default,
    transform_partner,
    transform_tenant_info,
)

P = Path(__file__).parent / "payloads" / "cross_tenant"


def load(name):
    return json.loads((P / f"{name}.json").read_text(encoding="utf-8"))


def test_default_transform():
    d = transform_default(load("default"))
    assert d["id"] == "default"
    assert d["b2b_direct_inbound"]["users"] == {"access": "blocked", "targets": ["AllUsers"]}
    assert d["trust_mfa"] is False and d["auto_redeem_outbound"] is False


def test_partner_transform_keeps_nulls_as_inherited_and_lowercases_the_id():
    items = load("partners")["value"]
    a = transform_partner(items[0])
    assert a["tenant_id"] == "aaaaaaaa-0000-0000-0000-000000000001"
    assert a["b2b_collab_inbound"] is None
    assert a["b2b_direct_inbound"]["apps"]["targets"] == ["Office365"]
    assert a["trust_mfa"] is True and a["trust_hybrid_joined"] is None
    assert a["auto_redeem_inbound"] is True and a["auto_redeem_outbound"] is None
    bare = transform_partner(items[2])
    assert all(bare[k] is None for k in ("b2b_collab_inbound", "trust_mfa", "auto_redeem_inbound"))
    assert transform_partner(items[1])["is_in_multi_tenant_organization"] is True


def test_bad_payloads():
    with pytest.raises(TransformError):
        transform_partner({})
    with pytest.raises(TransformError):
        normalise_b2b("nope")
    with pytest.raises(TransformError):
        transform_default([])  # type: ignore[arg-type]


def test_tenant_info():
    assert transform_tenant_info(
        {"tenantId": "x", "displayName": "Contoso", "defaultDomainName": "contoso.example",
         "federationBrandName": None}
    ) == {"display_name": "Contoso", "default_domain_name": "contoso.example",
          "federation_brand_name": None}


def test_describe():
    s = {"users": {"access": "allowed", "targets": ["AllUsers"]},
         "apps": {"access": "blocked", "targets": ["a", "b"]}}
    assert describe("b2b_collab_inbound", s) == "Users allowed (all) · Apps blocked (2 selected)"
    assert describe("b2b_collab_inbound", None) == "Not set"
    assert describe("trust_mfa", True) == "Yes" and describe("trust_mfa", False) == "No"


def test_compare_states():
    d = {"trust_mfa": False}
    assert compare_setting("trust_mfa", None, False)["state"] == "inherits"
    assert compare_setting("trust_mfa", False, False)["state"] == "matches"
    assert compare_setting("trust_mfa", True, False)["state"] == "differs"
    # A default left null means off.
    assert compare_setting("trust_mfa", False, d.get("missing"))["state"] == "matches"
    blocked = normalise_b2b({"usersAndGroups": {"accessType": "blocked", "targets": [{"target": "AllUsers"}]}})
    allowed = normalise_b2b({"usersAndGroups": {"accessType": "allowed", "targets": [{"target": "AllUsers"}]}})
    c = compare_setting("b2b_collab_inbound", blocked, allowed)
    assert c["state"] == "differs" and "blocked" in c["partner"] and "allowed" in c["default"]
    assert compare_setting("b2b_collab_inbound", None, allowed)["effective"] == c["default"]


def test_target_order_does_not_matter():
    a = normalise_b2b({"applications": {"accessType": "allowed", "targets": [{"target": "b"}, {"target": "a"}]}})
    b = normalise_b2b({"applications": {"accessType": "allowed", "targets": [{"target": "a"}, {"target": "b"}]}})
    assert a == b


def test_partner_status():
    default = transform_default(load("default"))
    items = load("partners")["value"]
    assert partner_status(compare_partner(transform_partner(items[0]), default)) == "differs"
    assert partner_status(compare_partner(transform_partner(items[2]), default)) == "default"
    same = {**transform_partner(items[2]), "trust_mfa": False}
    assert partner_status(compare_partner(same, default)) == "customised"
