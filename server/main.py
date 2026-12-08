from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import threading
from datetime import date, datetime, timedelta
from typing import List, Literal, Optional
from pydantic import BaseModel, Field
import mock_data
from mock_data import inventory_items, orders, demand_forecasts, backlog_items, spending_summary, monthly_spending, category_spending, recent_transactions, purchase_orders, restock_orders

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
    unit_cost: float
    lead_time_days: int

class RestockLine(BaseModel):
    item_sku: str
    item_name: str
    quantity: int = Field(gt=0)
    unit_cost: float
    lead_time_days: int

class RestockLineRequest(BaseModel):
    # The client only chooses what and how many. Name, price and lead time are
    # looked up on the server, so they are not part of the request contract
    # (extra fields the client still sends are ignored).
    item_sku: str
    quantity: int = Field(gt=0)

class CreateRestockOrderRequest(BaseModel):
    budget: float = Field(ge=0)
    items: List[RestockLineRequest] = Field(min_length=1)

class RestockOrder(BaseModel):
    id: str
    items: List[RestockLine]
    total_cost: float
    budget: float
    lead_time_days: int
    created_date: str
    expected_delivery_date: str
    status: str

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
    # The Dashboard keys its Create PO / View PO button off this ID.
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
    supplier_name: str = Field(min_length=1)
    quantity: int = Field(gt=0)
    unit_cost: float = Field(gt=0)
    # Parsed as a date so impossible dates are rejected (422); stored as YYYY-MM-DD.
    expected_delivery_date: date
    notes: Optional[str] = None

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
    result = []
    for item in backlog_items:
        item_dict = dict(item)
        # Check if this backlog item has a purchase order
        po = next((p for p in purchase_orders if p["backlog_item_id"] == item["id"]), None)
        item_dict["has_purchase_order"] = po is not None
        item_dict["purchase_order_id"] = po["id"] if po else None
        result.append(item_dict)
    return result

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

# Sync route handlers run in FastAPI's threadpool, so two POSTs can overlap.
# This lock makes "pick next ID, append, write file" one step, so concurrent
# orders can't get the same ID or clobber each other's write.
_restock_lock = threading.Lock()

def _next_restock_id():
    # Use the highest existing number rather than len()+1, so IDs stay unique
    # even if orders are removed from (or hand-edited in) the JSON file.
    nums = [int(o["id"].split("-")[1]) for o in restock_orders
            if o.get("id", "").startswith("RST-") and o["id"].split("-")[1].isdigit()]
    return f"RST-{max(nums, default=0) + 1:04d}"

@app.get("/api/restock-orders", response_model=List[RestockOrder])
def get_restock_orders():
    """Get submitted restock orders, newest first"""
    # created_date only has one-second resolution; the ID breaks ties so orders
    # placed in the same second still come back newest first.
    return sorted(restock_orders, key=lambda o: (o["created_date"], o["id"]), reverse=True)

@app.post("/api/restock-orders", response_model=RestockOrder, status_code=201)
def create_restock_order(request: CreateRestockOrderRequest):
    """Submit a restock order built from demand forecast items"""
    forecasts_by_sku = {f["item_sku"]: f for f in demand_forecasts}

    skus = [line.item_sku for line in request.items]
    if len(skus) != len(set(skus)):
        raise HTTPException(status_code=400, detail="Each SKU may appear only once per order")

    lines = []
    for line in request.items:
        forecast = forecasts_by_sku.get(line.item_sku)
        if forecast is None:
            raise HTTPException(status_code=400, detail=f"Unknown SKU: {line.item_sku}")
        # Price, name and lead time come from the server's forecast data, not the
        # request. Otherwise a client could send a fake unit_cost and get past
        # the budget check below.
        lines.append({
            "item_sku": forecast["item_sku"],
            "item_name": forecast["item_name"],
            "quantity": line.quantity,
            "unit_cost": forecast["unit_cost"],
            "lead_time_days": forecast["lead_time_days"],
        })

    total_cost = round(sum(l["quantity"] * l["unit_cost"] for l in lines), 2)
    if total_cost > request.budget:
        raise HTTPException(
            status_code=400,
            detail=f"Order total {total_cost:.2f} USD exceeds budget {request.budget:.2f} USD",
        )

    # The order ships as one delivery, so the slowest item sets the lead time.
    lead_time_days = max(l["lead_time_days"] for l in lines)
    created = datetime.now().replace(microsecond=0)

    with _restock_lock:
        order = {
            "id": _next_restock_id(),
            "items": lines,
            "total_cost": total_cost,
            "budget": request.budget,
            "lead_time_days": lead_time_days,
            "created_date": created.isoformat(),
            "expected_delivery_date": (created + timedelta(days=lead_time_days)).date().isoformat(),
            "status": "Submitted",
        }
        restock_orders.append(order)
        mock_data.save_restock_orders(restock_orders)
    return order


# --- Purchase orders (Create PO / View PO on the Overview shortages table) ---
# Kept in memory only, like the rest of the demo data: a restart reloads
# purchase_orders.json. (Restock orders are the one thing written to disk.)

_po_lock = threading.Lock()

def _next_po_id():
    # Highest existing number + 1, not len()+1, so IDs stay unique if the
    # seed file ever contains gaps.
    nums = [int(p["id"].split("-")[1]) for p in purchase_orders
            if p.get("id", "").startswith("PO-") and p["id"].split("-")[1].isdigit()]
    return f"PO-{max(nums, default=0) + 1:04d}"

@app.post("/api/purchase-orders", response_model=PurchaseOrder, status_code=201)
def create_purchase_order(request: CreatePurchaseOrderRequest):
    """Create a purchase order for a backlog (shortage) item."""
    if not any(b["id"] == request.backlog_item_id for b in backlog_items):
        raise HTTPException(status_code=404, detail=f"Backlog item {request.backlog_item_id} not found")

    with _po_lock:
        # One PO per shortage: the UI swaps Create PO for View PO once one
        # exists, so a second PO would be unreachable and double-order stock.
        if any(p["backlog_item_id"] == request.backlog_item_id for p in purchase_orders):
            raise HTTPException(status_code=400, detail="A purchase order already exists for this backlog item")
        po = {
            "id": _next_po_id(),
            "backlog_item_id": request.backlog_item_id,
            "supplier_name": request.supplier_name.strip(),
            "quantity": request.quantity,
            "unit_cost": request.unit_cost,
            "expected_delivery_date": request.expected_delivery_date.isoformat(),
            "status": "Pending",
            "created_date": datetime.now().replace(microsecond=0).isoformat(),
            "notes": request.notes,
        }
        purchase_orders.append(po)
    return po

@app.get("/api/purchase-orders/{backlog_item_id}", response_model=PurchaseOrder)
def get_purchase_order_by_backlog_item(backlog_item_id: str):
    """Get the purchase order for a backlog item."""
    # Keyed by backlog item, not PO id, because the Dashboard only knows which
    # shortage row was clicked (see api.getPurchaseOrderByBacklogItem).
    po = next((p for p in purchase_orders if p["backlog_item_id"] == backlog_item_id), None)
    if not po:
        raise HTTPException(status_code=404, detail=f"Purchase order for backlog item {backlog_item_id} not found")
    return po


# --- Tasks (used by the Tasks modal in App.vue) ---

class Task(BaseModel):
    id: str
    title: str
    priority: Literal["high", "medium", "low"]
    dueDate: str
    status: Literal["pending", "completed"]

class CreateTaskRequest(BaseModel):
    title: str = Field(min_length=1)
    priority: Literal["high", "medium", "low"] = "medium"
    # Validated as a real calendar date, but kept as a YYYY-MM-DD string because
    # that is the format the client sends and displays.
    dueDate: date

# Tasks are in-memory only, like the rest of the demo data: a restart clears them.
tasks: List[dict] = []
_tasks_lock = threading.Lock()
_task_counter = 0

def _find_task(task_id: str) -> dict:
    task = next((t for t in tasks if t["id"] == task_id), None)
    if not task:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")
    return task

@app.get("/api/tasks", response_model=List[Task])
def get_tasks():
    """Get all API-created tasks, newest first."""
    # Newest first matches the client, which unshifts newly created tasks.
    return list(reversed(tasks))

@app.post("/api/tasks", response_model=Task, status_code=201)
def create_task(request: CreateTaskRequest):
    """Create a task. New tasks always start as pending."""
    global _task_counter
    with _tasks_lock:
        # String IDs ("TASK-0001") so API tasks can never collide with the
        # client's mock tasks, which use numeric IDs 1-4 (composables/useAuth.js).
        # A monotonic counter, not len(tasks), so deleted IDs are never reused.
        _task_counter += 1
        task = {
            "id": f"TASK-{_task_counter:04d}",
            "title": request.title.strip(),
            "priority": request.priority,
            "dueDate": request.dueDate.isoformat(),
            "status": "pending",
        }
        tasks.append(task)
    return task

@app.patch("/api/tasks/{task_id}", response_model=Task)
def toggle_task(task_id: str):
    """Toggle a task between pending and completed (no body, matching api.toggleTask)."""
    with _tasks_lock:
        task = _find_task(task_id)
        task["status"] = "completed" if task["status"] == "pending" else "pending"
        return task

@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: str):
    """Delete a task."""
    with _tasks_lock:
        task = _find_task(task_id)
        tasks.remove(task)
    return {"message": f"Task {task_id} deleted"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
