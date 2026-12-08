"""
Tests for the tasks and purchase-order API endpoints.
"""
import pytest

import main


@pytest.fixture(autouse=True)
def reset_in_memory_state():
    """Tasks and purchase orders live in module-level lists; reset them around each test."""
    main.tasks.clear()
    main.purchase_orders.clear()
    yield
    main.tasks.clear()
    main.purchase_orders.clear()


VALID_TASK = {"title": "Check Q4 stock", "priority": "high", "dueDate": "2026-12-31"}


def valid_po(backlog_item_id="1"):
    return {
        "backlog_item_id": backlog_item_id,
        "supplier_name": "Acme Supplies",
        "quantity": 350,
        "unit_cost": 12.5,
        "expected_delivery_date": "2026-12-20",
        "notes": "Rush order",
    }


class TestTasksEndpoints:
    """Test suite for /api/tasks."""

    def test_get_all_tasks_empty(self, client):
        """Test listing tasks when none have been created."""
        response = client.get("/api/tasks")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_task(self, client):
        """Test creating a task returns it with a string id and pending status."""
        response = client.post("/api/tasks", json=VALID_TASK)
        assert response.status_code == 201

        task = response.json()
        assert isinstance(task["id"], str)
        assert task["title"] == VALID_TASK["title"]
        assert task["priority"] == "high"
        assert task["dueDate"] == "2026-12-31"
        assert task["status"] == "pending"

    def test_create_task_newest_first(self, client):
        """Test new tasks are listed first."""
        client.post("/api/tasks", json={**VALID_TASK, "title": "First"})
        client.post("/api/tasks", json={**VALID_TASK, "title": "Second"})

        titles = [t["title"] for t in client.get("/api/tasks").json()]
        assert titles == ["Second", "First"]

    @pytest.mark.parametrize("payload", [
        {**VALID_TASK, "title": ""},
        {**VALID_TASK, "priority": "urgent"},
        {**VALID_TASK, "dueDate": "31/12/2026"},
        {"priority": "low", "dueDate": "2026-12-31"},
    ])
    def test_create_task_invalid_input(self, client, payload):
        """Test invalid task payloads are rejected."""
        response = client.post("/api/tasks", json=payload)
        assert response.status_code == 422

    def test_toggle_task(self, client):
        """Test toggling a task flips pending <-> completed."""
        task_id = client.post("/api/tasks", json=VALID_TASK).json()["id"]

        response = client.patch(f"/api/tasks/{task_id}")
        assert response.status_code == 200
        assert response.json()["status"] == "completed"

        response = client.patch(f"/api/tasks/{task_id}")
        assert response.json()["status"] == "pending"

    def test_delete_task(self, client):
        """Test deleting a task removes it from the list."""
        task_id = client.post("/api/tasks", json=VALID_TASK).json()["id"]

        response = client.delete(f"/api/tasks/{task_id}")
        assert response.status_code == 200
        assert client.get("/api/tasks").json() == []

    @pytest.mark.parametrize("method", ["patch", "delete"])
    def test_nonexistent_task(self, client, method):
        """Test toggling or deleting an unknown task returns 404."""
        response = getattr(client, method)("/api/tasks/task-999")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()


class TestPurchaseOrderEndpoints:
    """Test suite for /api/purchase-orders and the backlog PO fields."""

    def test_create_purchase_order(self, client):
        """Test creating a PO for a backlog item."""
        response = client.post("/api/purchase-orders", json=valid_po())
        assert response.status_code == 201

        po = response.json()
        assert po["id"].startswith("PO-")
        assert po["backlog_item_id"] == "1"
        assert po["supplier_name"] == "Acme Supplies"
        assert po["quantity"] == 350
        assert abs(po["unit_cost"] - 12.5) < 0.01
        assert po["status"] == "pending"
        assert "T" in po["created_date"]

    def test_get_purchase_order_by_backlog_item(self, client):
        """Test fetching the PO created for a backlog item."""
        created = client.post("/api/purchase-orders", json=valid_po()).json()

        response = client.get("/api/purchase-orders/1")
        assert response.status_code == 200
        assert response.json() == created

    def test_get_nonexistent_purchase_order(self, client):
        """Test fetching a PO for a backlog item without one returns 404."""
        response = client.get("/api/purchase-orders/1")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_create_purchase_order_unknown_backlog_item(self, client):
        """Test creating a PO for an unknown backlog item returns 404."""
        response = client.post("/api/purchase-orders", json=valid_po("nonexistent-999"))
        assert response.status_code == 404

    def test_create_duplicate_purchase_order(self, client):
        """Test a backlog item can only have one PO."""
        client.post("/api/purchase-orders", json=valid_po())
        response = client.post("/api/purchase-orders", json=valid_po())
        assert response.status_code == 409

    @pytest.mark.parametrize("override", [
        {"quantity": 0},
        {"unit_cost": 0},
        {"supplier_name": ""},
        {"expected_delivery_date": "20-12-2026"},
        {"expected_delivery_date": "2026-13-45"},
    ])
    def test_create_purchase_order_invalid_input(self, client, override):
        """Test invalid PO payloads are rejected."""
        response = client.post("/api/purchase-orders", json={**valid_po(), **override})
        assert response.status_code == 422

    def test_backlog_purchase_order_fields(self, client):
        """Test /api/backlog reports purchase_order_id once a PO exists."""
        backlog = client.get("/api/backlog").json()
        assert all(item["purchase_order_id"] is None for item in backlog)
        assert all(item["has_purchase_order"] is False for item in backlog)

        po_id = client.post("/api/purchase-orders", json=valid_po()).json()["id"]

        backlog = {item["id"]: item for item in client.get("/api/backlog").json()}
        assert backlog["1"]["purchase_order_id"] == po_id
        assert backlog["1"]["has_purchase_order"] is True
        assert backlog["2"]["purchase_order_id"] is None
