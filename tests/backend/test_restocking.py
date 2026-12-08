"""
Tests for restocking API endpoints.
"""
from datetime import datetime

import pytest

import main


@pytest.fixture(autouse=True)
def reset_restocking_orders():
    """Clear the in-memory restocking orders so tests don't depend on each other."""
    main.restocking_orders.clear()
    yield
    main.restocking_orders.clear()


def _line(sku, quantity, unit_cost=0.01, lead_time_days=1, name="x"):
    return {
        "sku": sku,
        "name": name,
        "quantity": quantity,
        "unit_cost": unit_cost,
        "lead_time_days": lead_time_days,
    }


class TestRestockingEndpoints:
    """Test suite for restocking-related endpoints."""

    def test_demand_forecast_has_pricing_fields(self, client):
        """Test that demand forecasts expose unit_cost and lead_time_days."""
        response = client.get("/api/demand")
        assert response.status_code == 200

        data = response.json()
        assert len(data) > 0
        for forecast in data:
            assert isinstance(forecast["unit_cost"], (int, float))
            assert forecast["unit_cost"] > 0
            assert isinstance(forecast["lead_time_days"], int)
            assert forecast["lead_time_days"] > 0

    def test_get_restocking_orders_empty(self, client):
        """Test that no restocking orders exist before any are submitted."""
        response = client.get("/api/restocking-orders")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_restocking_order(self, client):
        """Test submitting a valid restocking order."""
        # WDG-001: $12.50, 10 days. GSK-203: $4.25, 5 days.
        payload = {
            "items": [_line("WDG-001", 10), _line("GSK-203", 20)],
            "budget": 1000,
        }
        response = client.post("/api/restocking-orders", json=payload)
        assert response.status_code == 201

        order = response.json()
        assert order["order_number"] == "RST-0001"
        assert order["status"] == "Submitted"
        assert abs(order["total_value"] - (10 * 12.5 + 20 * 4.25)) < 0.01
        assert order["lead_time_days"] == 10

        order_date = datetime.fromisoformat(order["order_date"])
        expected = datetime.fromisoformat(order["expected_delivery"])
        assert (expected - order_date).days == 10

    def test_create_restocking_order_uses_server_prices(self, client):
        """Test that client-supplied prices and names are ignored."""
        payload = {
            "items": [_line("WDG-001", 10, unit_cost=0.01, lead_time_days=1, name="fake")],
            "budget": 1000,
        }
        response = client.post("/api/restocking-orders", json=payload)
        assert response.status_code == 201

        line = response.json()["items"][0]
        assert line["unit_cost"] == 12.5
        assert line["lead_time_days"] == 10
        assert line["name"] == "Industrial Widget Type A"

    def test_create_restocking_order_over_budget(self, client):
        """Test that an order exceeding the budget is rejected."""
        payload = {"items": [_line("WDG-001", 100)], "budget": 100}
        response = client.post("/api/restocking-orders", json=payload)
        assert response.status_code == 400
        assert "budget" in response.json()["detail"].lower()

    def test_create_restocking_order_unknown_sku(self, client):
        """Test that an unknown SKU is rejected."""
        payload = {"items": [_line("NOPE-999", 1)], "budget": 1000}
        response = client.post("/api/restocking-orders", json=payload)
        assert response.status_code == 400
        assert "unknown sku" in response.json()["detail"].lower()

    def test_create_restocking_order_empty_items(self, client):
        """Test that an order with no items is rejected."""
        response = client.post("/api/restocking-orders", json={"items": [], "budget": 1000})
        assert response.status_code == 400

    @pytest.mark.parametrize("quantity", [0, -5])
    def test_create_restocking_order_non_positive_quantity(self, client, quantity):
        """Test that zero or negative quantities are rejected."""
        payload = {"items": [_line("WDG-001", quantity)], "budget": 1000}
        response = client.post("/api/restocking-orders", json=payload)
        assert response.status_code == 400

    def test_rejected_order_is_not_stored(self, client):
        """Test that a rejected order does not appear in the list."""
        client.post("/api/restocking-orders", json={"items": [_line("WDG-001", 100)], "budget": 1})
        assert client.get("/api/restocking-orders").json() == []

    def test_get_restocking_orders_newest_first(self, client):
        """Test that submitted orders are listed newest first."""
        for _ in range(2):
            response = client.post(
                "/api/restocking-orders",
                json={"items": [_line("GSK-203", 1)], "budget": 100},
            )
            assert response.status_code == 201

        data = client.get("/api/restocking-orders").json()
        assert [o["order_number"] for o in data] == ["RST-0002", "RST-0001"]
