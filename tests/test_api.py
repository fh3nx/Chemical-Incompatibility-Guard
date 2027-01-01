"""End-to-end API tests covering seeded safety, demo pairs, fail-closed, and atomic store."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chem_guard.config import Settings
from chem_guard.main import create_app


@pytest.fixture()
def client(tmp_path: Path):
    db_file = tmp_path / "test_chem_guard.db"
    settings = Settings(database_url=f"sqlite:///{db_file}", auto_seed=True, allow_demo_reset=True)
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client


def test_seeded_facility_has_zero_conflicts(client: TestClient) -> None:
    resp = client.get("/api/v1/placements/audit-scan")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "HEALTHY"
    assert data["conflict_count"] == 0
    assert data["items_scanned"] >= 8


@pytest.mark.parametrize(
    ("chemical", "zone", "expected_verdict", "expected_rule_kind"),
    [
        ("Nitric Acid", "CAB-A-S1", "BLOCK", "GROUP_RULE"),
        ("Bleach", "CAB-C-S1", "BLOCK", "CAS_OVERRIDE"),
        ("Sulfuric Acid", "CAB-C-S1", "BLOCK", "GROUP_RULE"),
        ("Nitric Acid", "CAB-B-S1", "BLOCK", "CAS_OVERRIDE"),
        ("Sodium Metal", "CAB-F-S1", "BLOCK", "GROUP_RULE"),
        ("Sodium Cyanide", "CAB-B-S1", "BLOCK", "GROUP_RULE"),
        ("Sodium Chloride", "CAB-F-S1", "ALLOW", None),
        ("Mystery Reagent X", "CAB-F-S1", "MANUAL_REVIEW", "FAIL_CLOSED"),
        ("7664-93-8", "CAB-B-S1", "MANUAL_REVIEW", "FAIL_CLOSED"),
    ],
)
def test_presentation_and_safety_cases(
    client: TestClient,
    chemical: str,
    zone: str,
    expected_verdict: str,
    expected_rule_kind: str | None,
) -> None:
    resp = client.post("/api/v1/placements/check", json={"chemical_query": chemical, "zone_code": zone})
    assert resp.status_code == 200
    body = resp.json()
    assert body["verdict"] == expected_verdict
    if expected_rule_kind:
        assert any(f["rule_kind"] == expected_rule_kind for f in body["findings"])


def test_atomic_store_blocks_unsafe_and_routes_to_safe_zone(client: TestClient) -> None:
    blocked = client.post("/api/v1/placements/store", json={"chemical_query": "Nitric Acid", "zone_code": "CAB-A-S1"})
    assert blocked.status_code == 409
    assert "CAB-E-S1" in [r["zone_code"] for r in blocked.json()["recommendations"]]

    ok = client.post(
        "/api/v1/placements/store",
        json={"chemical_query": "Nitric Acid", "zone_code": "CAB-E-S1", "container_label": "BOT-HNO3-DEMO"},
    )
    assert ok.status_code == 201
    assert ok.json()["stored_item_id"] is not None
    assert client.get("/api/v1/placements/audit-scan").json()["conflict_count"] == 0

    actions = {entry["action"] for entry in client.get("/api/v1/audit?limit=10").json()}
    assert {"STORE_REJECTED", "STORED"} <= actions


def test_register_chemical_rejects_bad_cas_and_fails_closed_without_groups(client: TestClient) -> None:
    assert client.post("/api/v1/chemicals", json={"cas_number": "67-63-9", "name": "Bad Isopropanol"}).status_code == 422

    created = client.post(
        "/api/v1/chemicals",
        json={"cas_number": "67-63-0", "name": "Isopropanol (Unreviewed)", "formula": "C3H8O"},
    )
    assert created.status_code == 201

    chk = client.post("/api/v1/placements/check", json={"chemical_query": "67-63-0", "zone_code": "CAB-F-S2"})
    assert chk.status_code == 200
    assert chk.json()["verdict"] == "MANUAL_REVIEW"


def test_reset_demo_restores_clean_state(client: TestClient) -> None:
    client.post("/api/v1/placements/store", json={"chemical_query": "Sodium Metal", "zone_code": "CAB-G-S1"})
    assert client.post("/api/v1/demo/reset").status_code == 200
    zones = {z["code"]: z for z in client.get("/api/v1/zones").json()}
    assert zones["CAB-G-S1"]["current_items"] == 0
