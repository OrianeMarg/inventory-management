"""
Tests for purchase order API endpoints (Create PO / View PO on Overview).
"""
import pytest

import main


@pytest.fixture(autouse=True)
def isolated_purchase_orders():
    """Empty PO list per test; cleared in place since main holds the reference."""
    saved = list(main.purchase_orders)
    main.purchase_orders.clear()
    yield
    main.purchase_orders.clear()
    main.purchase_orders.extend(saved)


def _po_payload(backlog_item_id="1", **overrides):
    payload = {
        "backlog_item_id": backlog_item_id,
        "supplier_name": "Acme Filters",
        "quantity": 350,
        "unit_cost": 12.95,
        "expected_delivery_date": "2026-12-22",
        "notes": "Rush",
    }
    payload.update(overrides)
    return payload


class TestPurchaseOrderEndpoints:
    """Test suite for purchase order endpoints."""

    def test_create_purchase_order(self, client):
        """Test creating a PO returns it as Pending with a PO- ID."""
        response = client.post("/api/purchase-orders", json=_po_payload())
        assert response.status_code == 201

        po = response.json()
        assert po["id"] == "PO-0001"
        assert po["backlog_item_id"] == "1"
        assert po["supplier_name"] == "Acme Filters"
        assert po["quantity"] == 350
        assert abs(po["unit_cost"] - 12.95) < 0.01
        assert po["expected_delivery_date"] == "2026-12-22"
        assert po["status"] == "Pending"
        assert "T" in po["created_date"]
        assert po["notes"] == "Rush"

    def test_get_purchase_order_by_backlog_item(self, client):
        """Test fetching a PO by the backlog item it was created for."""
        created = client.post("/api/purchase-orders", json=_po_payload()).json()

        response = client.get("/api/purchase-orders/1")
        assert response.status_code == 200
        assert response.json() == created

    def test_get_nonexistent_purchase_order(self, client):
        """Test fetching a PO for a backlog item that has none."""
        response = client.get("/api/purchase-orders/1")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_create_po_unknown_backlog_item(self, client):
        """Test creating a PO for a backlog item that doesn't exist."""
        response = client.post("/api/purchase-orders", json=_po_payload("nonexistent-999"))
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_create_duplicate_po_rejected(self, client):
        """Test that a backlog item can have only one PO."""
        assert client.post("/api/purchase-orders", json=_po_payload()).status_code == 201

        response = client.post("/api/purchase-orders", json=_po_payload())
        assert response.status_code == 400
        assert "already exists" in response.json()["detail"]

    def test_ids_increment_across_items(self, client):
        """Test that POs for different backlog items get distinct IDs."""
        first = client.post("/api/purchase-orders", json=_po_payload("1")).json()
        second = client.post("/api/purchase-orders", json=_po_payload("2")).json()
        assert (first["id"], second["id"]) == ("PO-0001", "PO-0002")

    @pytest.mark.parametrize("overrides", [
        {"quantity": 0},
        {"unit_cost": 0},
        {"supplier_name": ""},
        {"expected_delivery_date": "2026-02-30"},
    ])
    def test_create_po_invalid(self, client, overrides):
        """Test that invalid PO payloads are rejected."""
        response = client.post("/api/purchase-orders", json=_po_payload(**overrides))
        assert response.status_code == 422

    def test_backlog_reflects_purchase_order(self, client):
        """Test that the backlog shows the PO flag and ID after creation."""
        backlog = {b["id"]: b for b in client.get("/api/backlog").json()}
        assert backlog["1"]["has_purchase_order"] is False
        assert backlog["1"]["purchase_order_id"] is None

        po = client.post("/api/purchase-orders", json=_po_payload()).json()

        backlog = {b["id"]: b for b in client.get("/api/backlog").json()}
        assert backlog["1"]["has_purchase_order"] is True
        assert backlog["1"]["purchase_order_id"] == po["id"]
        assert backlog["2"]["purchase_order_id"] is None
