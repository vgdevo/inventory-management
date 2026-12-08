import math
from datetime import datetime, timedelta
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from typing import List, Optional
from pydantic import BaseModel, Field
from mock_data import inventory_items, orders, demand_forecasts, backlog_items, spending_summary, monthly_spending, category_spending, recent_transactions, purchase_orders

app = FastAPI(title="Factory Inventory Management System")

# Quarter mapping for date filtering
QUARTER_MAP = {
    'Q1-2025': ['2025-01', '2025-02', '2025-03'],
    'Q2-2025': ['2025-04', '2025-05', '2025-06'],
    'Q3-2025': ['2025-07', '2025-08', '2025-09'],
    'Q4-2025': ['2025-10', '2025-11', '2025-12']
}

def filter_by_month(items: list, month: Optional[str]) -> list:
    """Filter items by month/quarter based on order_date field"""
    if not month or month == 'all':
        return items

    if month.startswith('Q'):
        # Handle quarters
        if month in QUARTER_MAP:
            months = QUARTER_MAP[month]
            return [item for item in items if any(m in item.get('order_date', '') for m in months)]
    else:
        # Direct month match
        return [item for item in items if month in item.get('order_date', '')]

    return items

def apply_filters(items: list, warehouse: Optional[str] = None, category: Optional[str] = None,
                 status: Optional[str] = None) -> list:
    """Apply common filters to a list of items"""
    filtered = items

    if warehouse and warehouse != 'all':
        filtered = [item for item in filtered if item.get('warehouse') == warehouse]

    if category and category != 'all':
        filtered = [item for item in filtered if item.get('category', '').lower() == category.lower()]

    if status and status != 'all':
        filtered = [item for item in filtered if item.get('status', '').lower() == status.lower()]

    return filtered

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Data models
class InventoryItem(BaseModel):
    id: str
    sku: str
    name: str
    category: str
    warehouse: str
    quantity_on_hand: int
    reorder_point: int
    unit_cost: float
    location: str
    last_updated: str

class Order(BaseModel):
    id: str
    order_number: str
    customer: str
    items: List[dict]
    status: str
    order_date: str
    expected_delivery: str
    total_value: float
    actual_delivery: Optional[str] = None
    warehouse: Optional[str] = None
    category: Optional[str] = None

class DemandForecast(BaseModel):
    id: str
    item_sku: str
    item_name: str
    current_demand: int
    forecasted_demand: int
    trend: str
    period: str
    # Optional so older forecast records without pricing/stock data still validate
    category: Optional[str] = None
    warehouse: Optional[str] = None
    unit_cost: Optional[float] = None
    quantity_on_hand: Optional[int] = None

class BacklogItem(BaseModel):
    id: str
    order_id: str
    item_sku: str
    item_name: str
    quantity_needed: int
    quantity_available: int
    days_delayed: int
    priority: str
    has_purchase_order: Optional[bool] = False
    purchase_order_id: Optional[str] = None

class PurchaseOrder(BaseModel):
    id: str
    backlog_item_id: str
    supplier_name: str
    quantity: int
    unit_cost: float
    expected_delivery_date: str
    status: str
    created_date: str
    notes: Optional[str] = None

class CreatePurchaseOrderRequest(BaseModel):
    backlog_item_id: str
    supplier_name: str = Field(..., min_length=1, max_length=200)
    quantity: int = Field(..., ge=1)
    unit_cost: float = Field(..., gt=0)
    expected_delivery_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    notes: Optional[str] = Field(None, max_length=1000)

class Task(BaseModel):
    id: str
    title: str
    priority: str
    dueDate: str
    status: str

class CreateTaskRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    priority: str = Field("medium", pattern=r"^(low|medium|high)$")
    dueDate: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")

# Tasks created through the API live in memory only (reset on restart).
# IDs are prefixed strings so they never collide with the numeric IDs of
# the mock tasks the client keeps on the current user.
tasks: List[dict] = []
_task_counter = 0

# API endpoints
@app.get("/")
def root():
    return {"message": "Factory Inventory Management System API", "version": "1.0.0"}

@app.get("/api/inventory", response_model=List[InventoryItem])
def get_inventory(
    warehouse: Optional[str] = None,
    category: Optional[str] = None
):
    """Get all inventory items with optional filtering"""
    return apply_filters(inventory_items, warehouse, category)

@app.get("/api/inventory/{item_id}", response_model=InventoryItem)
def get_inventory_item(item_id: str):
    """Get a specific inventory item"""
    item = next((item for item in inventory_items if item["id"] == item_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    return item

@app.get("/api/orders", response_model=List[Order])
def get_orders(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get all orders with optional filtering"""
    filtered_orders = apply_filters(orders, warehouse, category, status)
    filtered_orders = filter_by_month(filtered_orders, month)
    return filtered_orders

@app.get("/api/orders/{order_id}", response_model=Order)
def get_order(order_id: str):
    """Get a specific order"""
    order = next((order for order in orders if order["id"] == order_id), None)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return order

@app.get("/api/demand", response_model=List[DemandForecast])
def get_demand_forecasts():
    """Get demand forecasts"""
    return demand_forecasts

@app.get("/api/backlog", response_model=List[BacklogItem])
def get_backlog():
    """Get backlog items with purchase order status"""
    # Add has_purchase_order flag to each backlog item
    po_by_backlog_id = {po["backlog_item_id"]: po["id"] for po in purchase_orders}
    result = []
    for item in backlog_items:
        item_dict = dict(item)
        po_id = po_by_backlog_id.get(item["id"])
        item_dict["has_purchase_order"] = po_id is not None
        item_dict["purchase_order_id"] = po_id
        result.append(item_dict)
    return result

@app.post("/api/purchase-orders", response_model=PurchaseOrder, status_code=201)
def create_purchase_order(request: CreatePurchaseOrderRequest):
    """Create a purchase order for a backlog item (one PO per backlog item)"""
    if not any(b["id"] == request.backlog_item_id for b in backlog_items):
        raise HTTPException(status_code=404, detail="Backlog item not found")
    if any(po["backlog_item_id"] == request.backlog_item_id for po in purchase_orders):
        raise HTTPException(status_code=409, detail="This backlog item already has a purchase order")
    try:
        datetime.strptime(request.expected_delivery_date, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=422, detail="expected_delivery_date is not a valid date")

    po = {
        "id": f"PO-{len(purchase_orders) + 1:04d}",
        "backlog_item_id": request.backlog_item_id,
        "supplier_name": request.supplier_name.strip(),
        "quantity": request.quantity,
        "unit_cost": request.unit_cost,
        "expected_delivery_date": request.expected_delivery_date,
        "status": "pending",
        "created_date": datetime.now().replace(microsecond=0).isoformat(),
        "notes": request.notes,
    }
    purchase_orders.append(po)
    return po

@app.get("/api/purchase-orders/{backlog_item_id}", response_model=PurchaseOrder)
def get_purchase_order_by_backlog_item(backlog_item_id: str):
    """Get the purchase order created for a backlog item"""
    for po in purchase_orders:
        if po["backlog_item_id"] == backlog_item_id:
            return po
    raise HTTPException(status_code=404, detail="Purchase order not found")

@app.get("/api/tasks", response_model=List[Task])
def get_tasks():
    """List tasks created through the API, newest first"""
    return tasks

@app.post("/api/tasks", response_model=Task, status_code=201)
def create_task(request: CreateTaskRequest):
    """Create a task"""
    global _task_counter
    _task_counter += 1
    task = {
        "id": f"task-{_task_counter}",
        "title": request.title.strip(),
        "priority": request.priority,
        "dueDate": request.dueDate,
        "status": "pending",
    }
    tasks.insert(0, task)
    return task

@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: str):
    """Delete a task"""
    for i, task in enumerate(tasks):
        if task["id"] == task_id:
            tasks.pop(i)
            return {"deleted": task_id}
    raise HTTPException(status_code=404, detail="Task not found")

@app.patch("/api/tasks/{task_id}", response_model=Task)
def toggle_task(task_id: str):
    """Toggle a task between pending and completed"""
    for task in tasks:
        if task["id"] == task_id:
            task["status"] = "completed" if task["status"] == "pending" else "pending"
            return task
    raise HTTPException(status_code=404, detail="Task not found")

@app.get("/api/dashboard/summary")
def get_dashboard_summary(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get summary statistics for dashboard with optional filtering"""
    # Filter inventory
    filtered_inventory = apply_filters(inventory_items, warehouse, category)

    # Filter orders
    filtered_orders = apply_filters(orders, warehouse, category, status)
    filtered_orders = filter_by_month(filtered_orders, month)

    total_inventory_value = sum(item["quantity_on_hand"] * item["unit_cost"] for item in filtered_inventory)
    low_stock_items = len([item for item in filtered_inventory if item["quantity_on_hand"] <= item["reorder_point"]])
    pending_orders = len([order for order in filtered_orders if order["status"] in ["Processing", "Backordered"]])
    total_backlog_items = len(backlog_items)

    return {
        "total_inventory_value": round(total_inventory_value, 2),
        "low_stock_items": low_stock_items,
        "pending_orders": pending_orders,
        "total_backlog_items": total_backlog_items,
        "total_orders_value": sum(order["total_value"] for order in filtered_orders)
    }

@app.get("/api/spending/summary")
def get_spending_summary():
    """Get spending summary statistics"""
    return spending_summary

@app.get("/api/spending/monthly")
def get_monthly_spending():
    """Get monthly spending breakdown"""
    return monthly_spending

@app.get("/api/spending/categories")
def get_category_spending():
    """Get spending by category"""
    return category_spending

@app.get("/api/spending/transactions")
def get_recent_transactions():
    """Get recent transactions"""
    return recent_transactions

@app.get("/api/reports/quarterly")
def get_quarterly_reports():
    """Get quarterly performance reports"""
    # Calculate quarterly statistics from orders
    quarters = {}

    for order in orders:
        order_date = order.get('order_date', '')
        # Determine quarter
        if '2025-01' in order_date or '2025-02' in order_date or '2025-03' in order_date:
            quarter = 'Q1-2025'
        elif '2025-04' in order_date or '2025-05' in order_date or '2025-06' in order_date:
            quarter = 'Q2-2025'
        elif '2025-07' in order_date or '2025-08' in order_date or '2025-09' in order_date:
            quarter = 'Q3-2025'
        elif '2025-10' in order_date or '2025-11' in order_date or '2025-12' in order_date:
            quarter = 'Q4-2025'
        else:
            continue

        if quarter not in quarters:
            quarters[quarter] = {
                'quarter': quarter,
                'total_orders': 0,
                'total_revenue': 0,
                'delivered_orders': 0,
                'avg_order_value': 0
            }

        quarters[quarter]['total_orders'] += 1
        quarters[quarter]['total_revenue'] += order.get('total_value', 0)
        if order.get('status') == 'Delivered':
            quarters[quarter]['delivered_orders'] += 1

    # Calculate averages and fulfillment rate
    result = []
    for q, data in quarters.items():
        if data['total_orders'] > 0:
            data['avg_order_value'] = round(data['total_revenue'] / data['total_orders'], 2)
            data['fulfillment_rate'] = round((data['delivered_orders'] / data['total_orders']) * 100, 1)
        result.append(data)

    # Sort by quarter
    result.sort(key=lambda x: x['quarter'])
    return result

@app.get("/api/reports/monthly-trends")
def get_monthly_trends():
    """Get month-over-month trends"""
    months = {}

    for order in orders:
        order_date = order.get('order_date', '')
        if not order_date:
            continue

        # Extract month (format: YYYY-MM-DD)
        month = order_date[:7]  # Gets YYYY-MM

        if month not in months:
            months[month] = {
                'month': month,
                'order_count': 0,
                'revenue': 0,
                'delivered_count': 0
            }

        months[month]['order_count'] += 1
        months[month]['revenue'] += order.get('total_value', 0)
        if order.get('status') == 'Delivered':
            months[month]['delivered_count'] += 1

    # Convert to list and sort
    result = list(months.values())
    result.sort(key=lambda x: x['month'])
    return result

# ---------------------------------------------------------------------------
# Restocking
# ---------------------------------------------------------------------------

# Supplier lead time per product category, in days. The sample data has no
# supplier information, so these are fixed demo values.
CATEGORY_LEAD_TIME_DAYS = {
    "circuit boards": 14,
    "sensors": 7,
    "actuators": 10,
    "controllers": 12,
    "power supplies": 5,
}
DEFAULT_LEAD_TIME_DAYS = 10

# Lower value = restocked first. Rising demand is the most urgent to cover.
TREND_PRIORITY = {"increasing": 0, "stable": 1, "decreasing": 2}

# Submitted restocking orders. Held in memory only: they are lost when the
# server restarts, like every other change in this demo.
restock_orders: list = []


def get_lead_time_days(category: Optional[str]) -> int:
    """Lead time for a category (case-insensitive), with a default for unknown ones."""
    return CATEGORY_LEAD_TIME_DAYS.get((category or "").lower(), DEFAULT_LEAD_TIME_DAYS)


def get_shortfall(forecast: dict) -> int:
    """Units missing to cover the forecasted demand; never negative."""
    return max(0, forecast.get("forecasted_demand", 0) - (forecast.get("quantity_on_hand") or 0))


class RestockRecommendationItem(BaseModel):
    item_sku: str
    item_name: str
    category: Optional[str] = None
    warehouse: Optional[str] = None
    trend: str
    shortfall: int
    quantity: int
    unit_cost: float
    line_total: float
    lead_time_days: int


class RestockRecommendation(BaseModel):
    budget: float
    total_cost: float
    remaining_budget: float
    max_useful_budget: float
    items: List[RestockRecommendationItem]


class RestockOrderLine(BaseModel):
    item_sku: str
    quantity: int = Field(gt=0)


class CreateRestockOrderRequest(BaseModel):
    items: List[RestockOrderLine] = Field(min_length=1)
    budget: float = Field(ge=0)


class RestockOrderItem(BaseModel):
    item_sku: str
    item_name: str
    category: Optional[str] = None
    warehouse: Optional[str] = None
    quantity: int
    unit_cost: float
    line_total: float
    lead_time_days: int


class RestockOrder(BaseModel):
    id: str
    order_number: str
    items: List[RestockOrderItem]
    total_value: float
    budget: float
    status: str
    submitted_date: str
    lead_time_days: int
    expected_delivery: str


def build_recommendations(budget: float, warehouse: Optional[str] = None,
                          category: Optional[str] = None) -> dict:
    """Pick forecast items to restock within the budget."""
    # Only priced items with a real shortfall can be recommended
    candidates = [
        f for f in apply_filters(demand_forecasts, warehouse, category)
        if f.get("unit_cost") and get_shortfall(f) > 0
    ]

    # Priority: rising demand first, then the largest shortfall.
    # SKU as last key keeps the order stable between calls.
    candidates.sort(key=lambda f: (TREND_PRIORITY.get(f.get("trend", "").lower(), 99),
                                   -get_shortfall(f), f["item_sku"]))

    # Cost of covering every shortfall: used as the slider's upper bound
    max_useful_budget = round(sum(get_shortfall(f) * f["unit_cost"] for f in candidates), 2)

    items = []
    remaining = budget
    for f in candidates:
        shortfall = get_shortfall(f)
        # Greedy fill: take the whole shortfall if it fits, otherwise as many
        # units as the remaining money buys. The small epsilon avoids losing a
        # unit to float rounding (e.g. 24.99 / 24.99 = 0.9999...).
        quantity = min(shortfall, math.floor(remaining / f["unit_cost"] + 1e-9))
        if quantity <= 0:
            # Too expensive for what is left; a cheaper item further down may still fit
            continue
        line_total = round(quantity * f["unit_cost"], 2)
        remaining = round(remaining - line_total, 2)
        items.append({
            "item_sku": f["item_sku"],
            "item_name": f["item_name"],
            "category": f.get("category"),
            "warehouse": f.get("warehouse"),
            "trend": f["trend"],
            "shortfall": shortfall,
            "quantity": quantity,
            "unit_cost": f["unit_cost"],
            "line_total": line_total,
            "lead_time_days": get_lead_time_days(f.get("category")),
        })

    total_cost = round(sum(i["line_total"] for i in items), 2)
    return {
        "budget": budget,
        "total_cost": total_cost,
        "remaining_budget": round(budget - total_cost, 2),
        "max_useful_budget": max_useful_budget,
        "items": items,
    }


@app.get("/api/restocking/recommendations", response_model=RestockRecommendation)
def get_restock_recommendations(
    budget: float = Query(..., ge=0),
    warehouse: Optional[str] = None,
    category: Optional[str] = None
):
    """Recommend demand-forecast items to restock within a budget"""
    return build_recommendations(budget, warehouse, category)


@app.post("/api/restocking/orders", response_model=RestockOrder, status_code=201)
def create_restock_order(request: CreateRestockOrderRequest):
    """Submit a restocking order"""
    forecasts_by_sku = {f["item_sku"]: f for f in demand_forecasts}

    order_items = []
    for line in request.items:
        forecast = forecasts_by_sku.get(line.item_sku)
        if not forecast or not forecast.get("unit_cost"):
            raise HTTPException(status_code=404, detail=f"Item {line.item_sku} not found")
        # Price and category come from server data, never from the client,
        # so a modified request cannot change what the order costs.
        line_total = round(line.quantity * forecast["unit_cost"], 2)
        order_items.append({
            "item_sku": forecast["item_sku"],
            "item_name": forecast["item_name"],
            "category": forecast.get("category"),
            "warehouse": forecast.get("warehouse"),
            "quantity": line.quantity,
            "unit_cost": forecast["unit_cost"],
            "line_total": line_total,
            "lead_time_days": get_lead_time_days(forecast.get("category")),
        })

    total_value = round(sum(i["line_total"] for i in order_items), 2)
    if total_value > request.budget:
        raise HTTPException(
            status_code=400,
            detail=f"Order total {total_value} exceeds budget {request.budget}"
        )

    # The order arrives when its slowest item arrives
    lead_time_days = max(i["lead_time_days"] for i in order_items)
    now = datetime.now().replace(microsecond=0)
    order_id = len(restock_orders) + 1
    order = {
        "id": f"RST-{order_id}",
        "order_number": f"RST-{order_id:04d}",
        "items": order_items,
        "total_value": total_value,
        "budget": request.budget,
        "status": "Submitted",
        "submitted_date": now.isoformat(),
        "lead_time_days": lead_time_days,
        "expected_delivery": (now + timedelta(days=lead_time_days)).isoformat(),
    }
    restock_orders.append(order)
    return order


@app.get("/api/restocking/orders", response_model=List[RestockOrder])
def get_restock_orders():
    """List submitted restocking orders, newest first"""
    return list(reversed(restock_orders))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
