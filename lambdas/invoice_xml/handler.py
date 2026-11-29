"""Invoice XML download (behind API Gateway, GET /invoices/{uuid}/xml).

Returns the CFDI XML of an invoice that was matched with a purchase order, so
an administrator can download it from the orders page.

Why this is guarded:

- API Gateway only invokes this function with a valid access token from the
  orders user pool.
- Only invoices with status "matched" can be downloaded: the file the page
  offers is always the one that matched an order. Invoices in review or
  rejected are not served here.
- The file path comes from the invoice record, never from the request, and it
  must sit under invoices/pending/<UUID>/. The IAM role may only read that
  prefix and only three attributes of the invoice record.
- The file is returned as bytes (base64 through API Gateway) with an
  attachment disposition and nosniff, so the browser saves it instead of
  rendering supplier-written content.
"""

import base64
import json
import os
import re

import boto3

s3 = boto3.client("s3")
invoices = boto3.resource("dynamodb").Table(os.environ["INVOICES_TABLE"])
BUCKET = os.environ["BUCKET"]
MAX_XML_BYTES = int(os.environ.get("MAX_XML_BYTES", str(2 * 1024 * 1024)))

ROUTE = "GET /invoices/{uuid}/xml"
UUID_PATTERN = re.compile(r"^[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}$")
DOWNLOADABLE_STATUS = "matched"


def response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps(body),
    }


def handler(event, context):
    event = event or {}
    if event.get("routeKey") != ROUTE:
        return response(404, {"error": "Not found."})

    claims = (((event.get("requestContext") or {}).get("authorizer") or {}).get("jwt") or {}).get("claims") or {}
    if not claims.get("sub"):
        return response(401, {"error": "Sign in again."})

    invoice_uuid = str((event.get("pathParameters") or {}).get("uuid") or "").strip().upper()
    if not UUID_PATTERN.match(invoice_uuid):
        return response(400, {"error": "The invoice UUID is not valid."})

    item = invoices.get_item(
        Key={"uuid": invoice_uuid},
        ProjectionExpression="#uuid, #status, xml_key",
        ExpressionAttributeNames={"#uuid": "uuid", "#status": "status"},
    ).get("Item")
    if item is None or item.get("status") != DOWNLOADABLE_STATUS:
        return response(404, {"error": "There is no matched invoice with this UUID."})

    xml_key = str(item.get("xml_key") or "")
    if not xml_key.startswith(f"invoices/pending/{invoice_uuid}/") or not xml_key.endswith(".xml"):
        print(json.dumps({"result": "bad_key", "uuid": invoice_uuid}))
        return response(404, {"error": "The invoice file could not be found."})

    stored = s3.get_object(Bucket=BUCKET, Key=xml_key)
    if stored.get("ContentLength", 0) > MAX_XML_BYTES:
        return response(413, {"error": "The invoice file is too large to download here."})
    content = stored["Body"].read(MAX_XML_BYTES + 1)
    if len(content) > MAX_XML_BYTES:
        return response(413, {"error": "The invoice file is too large to download here."})

    print(json.dumps({"result": "downloaded", "user": claims.get("sub"), "uuid": invoice_uuid}))
    return {
        "statusCode": 200,
        "headers": {
            "Content-Type": "application/xml",
            "Content-Disposition": f'attachment; filename="{invoice_uuid}.xml"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
        "isBase64Encoded": True,
        "body": base64.b64encode(content).decode("ascii"),
    }
