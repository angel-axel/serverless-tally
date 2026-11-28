"""Create purchase order (behind API Gateway, POST /orders).

Lets a person create a purchase order from the orders page. Every new order
starts open (pending invoices), with nothing invoiced yet; only the decision
Lambda changes that afterwards.

Why this is guarded:

- Orders are what the agent matches against and what the decision Lambda
  compares prices and quantities with. Whoever creates an order decides what
  can later be paid automatically, so only members of one Cognito group may
  do it (the group arrives in the access token, which API Gateway already
  validated).
- Every field is checked here: RFC and order ID formats, positive quantities
  and prices with bounded decimals, short single-line texts, at most
  MAX_LINES lines and a total below the configured limit.
- An existing order is never overwritten: the write is conditional on the
  key not existing, and the IAM role may only PutItem the order attributes
  below.
"""

import json
import os
import re
import secrets
import unicodedata
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

import boto3
from botocore.exceptions import ClientError

dynamodb = boto3.resource("dynamodb")
purchase_orders = dynamodb.Table(os.environ["PURCHASE_ORDERS_TABLE"])

CREATOR_GROUP = os.environ["ORDER_CREATORS_GROUP"]
MAX_LINES = int(os.environ.get("MAX_LINES", "50"))
MAX_ORDER_TOTAL = Decimal(os.environ.get("MAX_ORDER_TOTAL", "1000000"))
MAX_BODY_BYTES = 32 * 1024

ROUTE = "POST /orders"
RFC_PATTERN = re.compile(r"^[A-ZÑ&]{3,4}[0-9]{6}[A-Z0-9]{3}$")
ORDER_ID_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9-]{0,39}$")
CURRENCIES = {"MXN"}


class Invalid(ValueError):
    """A request that cannot become an order; the message is shown to the user."""


def response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps(body, ensure_ascii=False),
    }


def claims(event: dict) -> dict:
    return (((event.get("requestContext") or {}).get("authorizer") or {}).get("jwt") or {}).get("claims") or {}


def groups(claim_set: dict) -> set[str]:
    raw = claim_set.get("cognito:groups") or ""
    if isinstance(raw, list):
        return {str(group) for group in raw}
    return {group for group in re.split(r"[\s,\[\]]+", str(raw)) if group}


def clean_text(value, field: str, limit: int) -> str:
    if not isinstance(value, str):
        raise Invalid(f"{field} must be text.")
    text = unicodedata.normalize("NFC", value)
    text = "".join(ch for ch in text if unicodedata.category(ch)[0] != "C" or ch == " ")
    text = " ".join(text.split())
    if not text:
        raise Invalid(f"{field} is required.")
    if len(text) > limit:
        raise Invalid(f"{field} must be at most {limit} characters.")
    return text


def amount(value, field: str, places: int) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise Invalid(f"{field} must be a number.")
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        raise Invalid(f"{field} must be a number.") from None
    if not number.is_finite() or number <= 0:
        raise Invalid(f"{field} must be greater than zero.")
    if -number.as_tuple().exponent > places:
        raise Invalid(f"{field} may have at most {places} decimals.")
    if number >= Decimal("1000000000"):
        raise Invalid(f"{field} is too large.")
    return number


def new_order_id(now: datetime) -> str:
    return f"OC-{now:%Y%m%d}-{secrets.token_hex(3).upper()}"


def build_order(body: dict, user: dict, now: datetime) -> dict:
    if not isinstance(body, dict):
        raise Invalid("The request must be a JSON object.")

    rfc = str(body.get("supplier_rfc") or "").strip().upper()
    if not RFC_PATTERN.match(rfc):
        raise Invalid("Supplier RFC is not a valid RFC.")

    order_id = str(body.get("order_id") or "").strip().upper()
    if not order_id:
        order_id = new_order_id(now)
    elif not ORDER_ID_PATTERN.match(order_id):
        raise Invalid("Order ID may only use letters, digits and hyphens (up to 40).")

    currency = str(body.get("currency") or "MXN").strip().upper()
    if currency not in CURRENCIES:
        raise Invalid("Only MXN orders can be created.")

    raw_lines = body.get("lines")
    if not isinstance(raw_lines, list) or not raw_lines:
        raise Invalid("An order needs at least one line.")
    if len(raw_lines) > MAX_LINES:
        raise Invalid(f"An order may have at most {MAX_LINES} lines.")

    lines, total = [], Decimal(0)
    for index, raw in enumerate(raw_lines, start=1):
        if not isinstance(raw, dict):
            raise Invalid(f"Line {index} is not valid.")
        quantity = amount(raw.get("quantity"), f"Line {index} quantity", 3)
        unit_price = amount(raw.get("unit_price"), f"Line {index} unit price", 2)
        lines.append({
            "line": index,
            "description": clean_text(raw.get("description"), f"Line {index} description", 200),
            "unit": clean_text(raw.get("unit"), f"Line {index} unit", 40).lower(),
            "quantity": quantity,
            "unit_price": unit_price,
        })
        total += quantity * unit_price

    if total > MAX_ORDER_TOTAL:
        raise Invalid(f"The order total {total:.2f} is above the limit of {MAX_ORDER_TOTAL:.2f}.")

    return {
        "supplier_rfc": rfc,
        "order_id": order_id,
        "status": "open",
        "currency": currency,
        "created_at": now.date().isoformat(),
        "created_by": user.get("username") or user.get("sub") or "",
        "lines": lines,
        "invoiced_quantities": {},
    }


def handler(event, context):
    event = event or {}
    if event.get("routeKey") != ROUTE:
        return response(404, {"error": "Not found."})

    user = claims(event)
    if CREATOR_GROUP not in groups(user):
        print(json.dumps({"result": "forbidden", "user": user.get("sub")}))
        return response(403, {"error": "Your account may not create orders."})

    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        return response(400, {"error": "The request must be JSON."})
    if len(raw.encode("utf-8")) > MAX_BODY_BYTES:
        return response(413, {"error": "The request is too large."})

    try:
        order = build_order(json.loads(raw), user, datetime.now(timezone.utc))
    except json.JSONDecodeError:
        return response(400, {"error": "The request must be JSON."})
    except Invalid as error:
        return response(400, {"error": str(error)})

    try:
        purchase_orders.put_item(
            Item=order,
            ConditionExpression="attribute_not_exists(supplier_rfc) AND attribute_not_exists(order_id)",
        )
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return response(409, {"error": f"Order {order['order_id']} already exists for this supplier."})
        raise

    print(json.dumps({"result": "created", "user": user.get("sub"), "supplier_rfc": order["supplier_rfc"],
                      "order_id": order["order_id"], "lines": len(order["lines"])}))
    return response(201, {"supplier_rfc": order["supplier_rfc"], "order_id": order["order_id"],
                          "status": order["status"]})
