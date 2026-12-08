"""
Tests for restock order API endpoints.
"""
import json
from datetime import date, datetime, timedelta

import pytest

import mock_data


@pytest.fixture(autouse=True)
def isolated_restock_store(tmp_path, monkeypatch):
    """Point persistence at a temp file and start every test with no orders.

    main.py and mock_data share the same restock_orders list object, so it is
    emptied in place (not reassigned) and restored afterwards.
    """
    store_file = tmp_path / "restock_orders.json"
    monkeypatch.setattr(mock_data, "RESTOCK_ORDERS_FILE", str(store_file))
    saved = list(mock_data.restock_orders)
    mock_data.restock_orders.clear()
    yield store_file
    mock_data.restock_orders.clear()
    mock_data.restock_orders.extend(saved)


def _forecast(client, sku):
    forecasts = client.get("/api/demand").json()
    return next(f for f in forecasts if f["item_sku"] == sku)


class TestRestockOrderEndpoints:
    """Test suite for restock order endpoints."""

    def test_demand_forecasts_have_cost_and_lead_time(self, client):
        """Test that every forecast carries the fields restocking needs."""
        response = client.get("/api/demand")
        assert response.status_code == 200

        for forecast in response.json():
            assert isinstance(forecast["unit_cost"], (int, float))
            assert forecast["unit_cost"] > 0
            assert isinstance(forecast["lead_time_days"], int)
            assert forecast["lead_time_days"] > 0

    def test_get_restock_orders_empty(self, client):
        """Test that the list is empty before anything is submitted."""
        response = client.get("/api/restock-orders")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_restock_order(self, client):
        """Test the happy path: totals, lead time and delivery date."""
        wdg = _forecast(client, "WDG-001")
        flt = _forecast(client, "FLT-405")
        payload = {
            "budget": 100000,
            "items": [
                {**{k: wdg[k] for k in ("item_sku", "item_name", "unit_cost", "lead_time_days")}, "quantity": 10},
                {**{k: flt[k] for k in ("item_sku", "item_name", "unit_cost", "lead_time_days")}, "quantity": 20},
            ],
        }
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 201

        order = response.json()
        assert order["id"] == "RST-0001"
        assert order["status"] == "Submitted"
        assert len(order["items"]) == 2

        expected_total = 10 * wdg["unit_cost"] + 20 * flt["unit_cost"]
        assert abs(order["total_cost"] - expected_total) < 0.01

        # The slowest line sets the lead time for the whole order.
        assert order["lead_time_days"] == max(wdg["lead_time_days"], flt["lead_time_days"])

        created = datetime.fromisoformat(order["created_date"]).date()
        expected = date.fromisoformat(order["expected_delivery_date"])
        assert expected - created == timedelta(days=order["lead_time_days"])

    def test_restock_order_persisted_and_listed(self, client, isolated_restock_store):
        """Test that a submitted order is written to disk and returned by GET."""
        gsk = _forecast(client, "GSK-203")
        payload = {
            "budget": 5000,
            "items": [{"item_sku": "GSK-203", "item_name": gsk["item_name"], "quantity": 5,
                       "unit_cost": gsk["unit_cost"], "lead_time_days": gsk["lead_time_days"]}],
        }
        created = client.post("/api/restock-orders", json=payload).json()

        on_disk = json.loads(isolated_restock_store.read_text())
        assert [o["id"] for o in on_disk] == [created["id"]]

        listed = client.get("/api/restock-orders").json()
        assert [o["id"] for o in listed] == [created["id"]]

    def test_restock_order_over_budget(self, client):
        """Test that an order costing more than the budget is rejected."""
        mtr = _forecast(client, "MTR-304")
        payload = {
            "budget": mtr["unit_cost"] * 2 - 1,
            "items": [{"item_sku": "MTR-304", "item_name": mtr["item_name"], "quantity": 2,
                       "unit_cost": mtr["unit_cost"], "lead_time_days": mtr["lead_time_days"]}],
        }
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 400
        assert "exceeds budget" in response.json()["detail"]
        assert client.get("/api/restock-orders").json() == []

    def test_restock_order_unknown_sku(self, client):
        """Test that a SKU missing from the forecasts is rejected."""
        payload = {
            "budget": 1000,
            "items": [{"item_sku": "NOPE-999", "item_name": "Ghost", "quantity": 1,
                       "unit_cost": 1, "lead_time_days": 1}],
        }
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 400
        assert "unknown sku" in response.json()["detail"].lower()

    def test_restock_order_empty_items(self, client):
        """Test that an order with no lines fails validation."""
        response = client.post("/api/restock-orders", json={"budget": 1000, "items": []})
        assert response.status_code == 422

    def test_restock_order_non_positive_quantity(self, client):
        """Test that zero or negative quantities fail validation."""
        payload = {
            "budget": 1000,
            "items": [{"item_sku": "WDG-001", "item_name": "x", "quantity": 0,
                       "unit_cost": 1, "lead_time_days": 1}],
        }
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 422

    def test_restock_order_ignores_client_unit_cost(self, client):
        """Test that the server prices lines itself, so a fake cost can't beat the budget."""
        wdg = _forecast(client, "WDG-001")
        payload = {
            "budget": 100,
            "items": [{"item_sku": "WDG-001", "item_name": wdg["item_name"], "quantity": 10,
                       "unit_cost": 0.01, "lead_time_days": 1}],
        }
        # The real cost (10 x unit_cost) is well over 100, so this must be refused.
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 400

    def test_restock_order_minimal_request(self, client):
        """Test that SKU and quantity alone are enough; the server fills in the rest."""
        flt = _forecast(client, "FLT-405")
        response = client.post("/api/restock-orders",
                               json={"budget": 1000, "items": [{"item_sku": "FLT-405", "quantity": 3}]})
        assert response.status_code == 201
        line = response.json()["items"][0]
        assert line["item_name"] == flt["item_name"]
        assert line["unit_cost"] == flt["unit_cost"]
        assert line["lead_time_days"] == flt["lead_time_days"]

    def test_restock_order_total_equal_to_budget(self, client):
        """Test the boundary: a total exactly equal to the budget is accepted."""
        gsk = _forecast(client, "GSK-203")
        budget = round(7 * gsk["unit_cost"], 2)
        response = client.post("/api/restock-orders",
                               json={"budget": budget, "items": [{"item_sku": "GSK-203", "quantity": 7}]})
        assert response.status_code == 201
        assert abs(response.json()["total_cost"] - budget) < 0.01

    def test_restock_order_zero_budget(self, client):
        """Test that a valid line with a budget of 0 is rejected."""
        response = client.post("/api/restock-orders",
                               json={"budget": 0, "items": [{"item_sku": "GSK-203", "quantity": 1}]})
        assert response.status_code == 400

    def test_restock_order_duplicate_skus(self, client):
        """Test that the same SKU twice in one order is rejected."""
        payload = {"budget": 10000, "items": [{"item_sku": "GSK-203", "quantity": 1},
                                              {"item_sku": "GSK-203", "quantity": 2}]}
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 400
        assert "once" in response.json()["detail"].lower()

    def test_restock_order_ids_unique_after_removal(self, client):
        """Test that IDs continue from the highest one, not from the list length."""
        payload = {"budget": 10000, "items": [{"item_sku": "GSK-203", "quantity": 1}]}
        first = client.post("/api/restock-orders", json=payload).json()["id"]
        second = client.post("/api/restock-orders", json=payload).json()["id"]
        # Simulate an order being removed from the file by hand.
        mock_data.restock_orders[:] = [o for o in mock_data.restock_orders if o["id"] != first]
        third = client.post("/api/restock-orders", json=payload).json()["id"]
        assert third not in (first, second)
        assert third == "RST-0003"

    def test_restock_orders_newest_first_same_second(self, client):
        """Test that orders placed within the same second still list newest first."""
        payload = {"budget": 10000, "items": [{"item_sku": "GSK-203", "quantity": 1}]}
        ids = [client.post("/api/restock-orders", json=payload).json()["id"] for _ in range(3)]
        listed = [o["id"] for o in client.get("/api/restock-orders").json()]
        assert listed == list(reversed(ids))
