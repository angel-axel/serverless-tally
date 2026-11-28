"""Orders API (behind API Gateway, read-only).

Answers GET /orders for the orders web page: every purchase order with its
status, what was ordered, what has been invoiced and what is still pending,
plus the invoices linked to it and their current status.

- API Gateway only lets requests through with a valid Cognito token; this
  function never sees an anonymous call.
- Its IAM role may only Scan the two tables, and only the attributes named
  below (the role's policy repeats this list).
- It returns nothing the supplier wrote and nothing the model wrote: no
  invoice descriptions and no agent notes. Order descriptions come from the
  business's own purchase orders. The decision reasons are fixed texts
  written by the decision Lambda.
"""

import json
import os
from decimal import Decimal

import boto3

dynamodb = boto3.resource("dynamodb")
invoices = dynamodb.Table(os.environ["INVOICES_TABLE"])
purchase_orders = dynamodb.Table(os.environ["PURCHASE_ORDERS_TABLE"])

# The IAM policy allows exactly these attributes; keep both lists in step.
ORDER_ATTRIBUTES = ["supplier_rfc", "order_id", "status", "currency", "created_at", "lines", "invoiced_quantities"]
INVOICE_ATTRIBUTES = ["uuid", "issuer_rfc", "status", "total", "received_at", "decided_at", "decision_reasons",
                      "match_proposal"]

MAX_ITEMS = int(os.environ.get("MAX_ITEMS", "1000"))
ROUTE = "GET /orders"


def scan(table, attributes: list[str], projection: list[str]) -> tuple[list[dict], bool]:
    """Read up to MAX_ITEMS items with only the given attributes. Returns (items, truncated)."""
    names = {f"#a{index}": name for index, name in enumerate(attributes)}
    by_name = {name: alias for alias, name in names.items()}
    expression = ", ".join(
        ".".join(by_name[part] if part in by_name else part for part in path.split(".")) for path in projection)
    # Select is explicit: the IAM policy requires SPECIFIC_ATTRIBUTES.
    arguments = {"Select": "SPECIFIC_ATTRIBUTES", "ProjectionExpression": expression, "ExpressionAttributeNames": names}
    items = []
    while True:
        page = table.scan(**arguments)
        items.extend(page.get("Items", []))
        if len(items) >= MAX_ITEMS:
            return items[:MAX_ITEMS], True
        if "LastEvaluatedKey" not in page:
            return items, False
        arguments["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def number(value) -> float | int:
    value = Decimal(value)
    return int(value) if value == value.to_integral_value() else float(value)


def text(value, limit: int = 300) -> str:
    return " ".join(str(value or "").split())[:limit]


def order_view(order: dict) -> dict:
    invoiced = order.get("invoiced_quantities") or {}
    lines = []
    for line in order.get("lines") or []:
        number_ = int(line["line"])
        ordered = Decimal(line.get("quantity", 0))
        billed = Decimal(invoiced.get(str(number_), 0))
        lines.append({
            "line": number_,
            "description": text(line.get("description")),
            "unit": text(line.get("unit"), 40),
            "quantity": number(ordered),
            "unit_price": number(line.get("unit_price", 0)),
            "invoiced": number(billed),
            "pending": number(max(ordered - billed, Decimal(0))),
        })
    return {
        "supplier_rfc": order["supplier_rfc"],
        "order_id": order["order_id"],
        "status": order.get("status", ""),
        "currency": order.get("currency", "MXN"),
        "created_at": order.get("created_at", ""),
        "lines": sorted(lines, key=lambda line: line["line"]),
        "invoices": [],
    }


def invoice_view(invoice: dict) -> dict:
    return {
        "uuid": invoice["uuid"],
        "issuer_rfc": invoice.get("issuer_rfc", ""),
        "status": invoice.get("status", ""),
        "total": number(invoice["total"]) if invoice.get("total") is not None else None,
        "received_at": invoice.get("received_at", ""),
        "decided_at": invoice.get("decided_at", ""),
        "reasons": [text(reason, 500) for reason in invoice.get("decision_reasons") or []],
    }


def list_orders() -> dict:
    orders, orders_truncated = scan(purchase_orders, ORDER_ATTRIBUTES, ORDER_ATTRIBUTES)
    invoice_projection = [name for name in INVOICE_ATTRIBUTES if name != "match_proposal"] + ["match_proposal.order_id"]
    stored_invoices, invoices_truncated = scan(invoices, INVOICE_ATTRIBUTES, invoice_projection)

    views = {(order["supplier_rfc"], order["order_id"]): order_view(order) for order in orders}
    unlinked = []
    for invoice in stored_invoices:
        order_id = (invoice.get("match_proposal") or {}).get("order_id")
        view = views.get((invoice.get("issuer_rfc"), order_id)) if order_id else None
        (view["invoices"] if view else unlinked).append(invoice_view(invoice))

    for view in views.values():
        view["invoices"].sort(key=lambda invoice: invoice["received_at"], reverse=True)
    unlinked.sort(key=lambda invoice: invoice["received_at"], reverse=True)
    return {
        "orders": sorted(views.values(), key=lambda order: (order["created_at"], order["order_id"]), reverse=True),
        "invoices_without_order": unlinked,
        "truncated": orders_truncated or invoices_truncated,
    }


def response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps(body, ensure_ascii=False),
    }


def handler(event, context):
    route = (event or {}).get("routeKey")
    if route != ROUTE:
        return response(404, {"error": "Not found."})
    result = list_orders()
    print(json.dumps({
        "route": route,
        "user": (((event.get("requestContext") or {}).get("authorizer") or {}).get("jwt") or {})
        .get("claims", {}).get("sub"),
        "orders": len(result["orders"]),
        "invoices_without_order": len(result["invoices_without_order"]),
        "truncated": result["truncated"],
    }))
    return response(200, result)
