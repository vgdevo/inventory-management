"""
Tests for the restocking endpoints: budget-based recommendations and
submitted restocking orders.
"""
from datetime import datetime, timedelta

import pytest

import main


@pytest.fixture(autouse=True)
def clear_restock_orders():
    """Submitted orders live in a module-level list; reset it around each test."""
    main.restock_orders.clear()
    yield
    main.restock_orders.clear()


LARGE_BUDGET = 1_000_000


class TestRestockRecommendationEndpoints:
    """Test suite for GET /api/restocking/recommendations."""

    def test_get_recommendations_structure(self, client):
        """Response has the summary fields and well-typed item lines."""
        response = client.get("/api/restocking/recommendations?budget=5000")
        assert response.status_code == 200

        data = response.json()
        for field in ["budget", "total_cost", "remaining_budget", "max_useful_budget", "items"]:
            assert field in data
        assert isinstance(data["items"], list)
        assert len(data["items"]) > 0

        item = data["items"][0]
        for field in ["item_sku", "item_name", "category", "warehouse", "trend",
                      "shortfall", "quantity", "unit_cost", "line_total", "lead_time_days"]:
            assert field in item
        assert isinstance(item["quantity"], int)
        assert isinstance(item["unit_cost"], (int, float))
        assert isinstance(item["lead_time_days"], int)

    def test_get_recommendations_within_budget(self, client):
        """Total cost never exceeds the budget, and the totals add up."""
        budget = 5000
        data = client.get(f"/api/restocking/recommendations?budget={budget}").json()

        assert data["total_cost"] <= budget
        assert abs(data["total_cost"] + data["remaining_budget"] - budget) < 0.01
        assert abs(sum(i["line_total"] for i in data["items"]) - data["total_cost"]) < 0.01
        for item in data["items"]:
            assert 0 < item["quantity"] <= item["shortfall"]
            assert abs(item["quantity"] * item["unit_cost"] - item["line_total"]) < 0.01

    def test_get_recommendations_zero_budget(self, client):
        """A zero budget recommends nothing."""
        data = client.get("/api/restocking/recommendations?budget=0").json()
        assert data["items"] == []
        assert data["total_cost"] == 0

    def test_get_recommendations_large_budget_covers_all(self, client):
        """With enough money every shortfall is fully covered."""
        data = client.get(f"/api/restocking/recommendations?budget={LARGE_BUDGET}").json()

        assert len(data["items"]) > 0
        for item in data["items"]:
            assert item["quantity"] == item["shortfall"]
        assert abs(data["total_cost"] - data["max_useful_budget"]) < 0.01

    def test_get_recommendations_excludes_items_without_shortfall(self, client):
        """Items whose stock already covers the forecast are not recommended."""
        data = client.get(f"/api/restocking/recommendations?budget={LARGE_BUDGET}").json()
        skus = {i["item_sku"] for i in data["items"]}

        # MTR-304 (decreasing demand) and PSU-501 have enough stock in the sample data
        assert "MTR-304" not in skus
        assert "PSU-501" not in skus

    def test_get_recommendations_increasing_trend_first(self, client):
        """Items with an increasing trend come before all others."""
        data = client.get(f"/api/restocking/recommendations?budget={LARGE_BUDGET}").json()
        trends = [i["trend"].lower() for i in data["items"]]

        assert "increasing" in trends
        first_other = next((idx for idx, t in enumerate(trends) if t != "increasing"), len(trends))
        assert all(t != "increasing" for t in trends[first_other:])

    def test_get_recommendations_by_warehouse(self, client):
        """Warehouse filter limits recommendations to that warehouse."""
        data = client.get(
            f"/api/restocking/recommendations?budget={LARGE_BUDGET}&warehouse=Tokyo"
        ).json()

        assert len(data["items"]) > 0
        assert all(i["warehouse"] == "Tokyo" for i in data["items"])

    def test_get_recommendations_by_category(self, client):
        """Category filter is case-insensitive and limits the results."""
        data = client.get(
            f"/api/restocking/recommendations?budget={LARGE_BUDGET}&category=actuators"
        ).json()

        assert len(data["items"]) > 0
        assert all(i["category"].lower() == "actuators" for i in data["items"])

    def test_get_recommendations_negative_budget(self, client):
        """A negative budget is rejected by validation."""
        response = client.get("/api/restocking/recommendations?budget=-1")
        assert response.status_code == 422

    def test_get_recommendations_missing_budget(self, client):
        """Budget is a required parameter."""
        response = client.get("/api/restocking/recommendations")
        assert response.status_code == 422


class TestRestockOrderEndpoints:
    """Test suite for POST and GET /api/restocking/orders."""

    def test_create_restock_order(self, client):
        """A valid order is stored with server-side prices and a lead time."""
        payload = {
            "budget": 10000,
            "items": [
                {"item_sku": "SNR-420", "quantity": 10},  # Sensors: 7 days
                {"item_sku": "CTL-330", "quantity": 5},   # Controllers: 12 days
            ],
        }
        response = client.post("/api/restocking/orders", json=payload)
        assert response.status_code == 201

        order = response.json()
        assert order["status"] == "Submitted"
        assert order["order_number"].startswith("RST-")
        assert len(order["items"]) == 2
        assert abs(order["total_value"] - (10 * 32.5 + 5 * 145.0)) < 0.01

        # The order's lead time is that of its slowest item
        assert order["lead_time_days"] == 12

        submitted = datetime.fromisoformat(order["submitted_date"])
        expected = datetime.fromisoformat(order["expected_delivery"])
        assert expected - submitted == timedelta(days=order["lead_time_days"])

    def test_created_order_is_listed(self, client):
        """Submitted orders are returned by GET, newest first."""
        client.post("/api/restocking/orders",
                    json={"budget": 1000, "items": [{"item_sku": "SNR-420", "quantity": 1}]})
        client.post("/api/restocking/orders",
                    json={"budget": 1000, "items": [{"item_sku": "CTL-330", "quantity": 1}]})

        response = client.get("/api/restocking/orders")
        assert response.status_code == 200

        orders = response.json()
        assert isinstance(orders, list)
        assert len(orders) == 2
        assert orders[0]["items"][0]["item_sku"] == "CTL-330"

    def test_get_restock_orders_empty(self, client):
        """No orders submitted means an empty list."""
        response = client.get("/api/restocking/orders")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_restock_order_unknown_sku(self, client):
        """An unknown SKU returns 404 and stores nothing."""
        response = client.post("/api/restocking/orders",
                               json={"budget": 1000, "items": [{"item_sku": "NOPE-999", "quantity": 1}]})
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()
        assert main.restock_orders == []

    def test_create_restock_order_zero_quantity(self, client):
        """Quantities must be positive."""
        response = client.post("/api/restocking/orders",
                               json={"budget": 1000, "items": [{"item_sku": "SNR-420", "quantity": 0}]})
        assert response.status_code == 422

    def test_create_restock_order_empty_items(self, client):
        """An order needs at least one line."""
        response = client.post("/api/restocking/orders", json={"budget": 1000, "items": []})
        assert response.status_code == 422

    def test_create_restock_order_over_budget(self, client):
        """An order costing more than its budget is rejected."""
        response = client.post("/api/restocking/orders",
                               json={"budget": 100, "items": [{"item_sku": "CTL-330", "quantity": 1}]})
        assert response.status_code == 400
        assert main.restock_orders == []

    def test_recommendations_can_be_ordered(self, client):
        """Cross-check: an order built from a recommendation is accepted."""
        budget = 3000
        rec = client.get(f"/api/restocking/recommendations?budget={budget}").json()
        payload = {
            "budget": budget,
            "items": [{"item_sku": i["item_sku"], "quantity": i["quantity"]} for i in rec["items"]],
        }

        response = client.post("/api/restocking/orders", json=payload)
        assert response.status_code == 201
        assert abs(response.json()["total_value"] - rec["total_cost"]) < 0.01
