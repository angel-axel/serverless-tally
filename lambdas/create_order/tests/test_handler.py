"""Tests for the create-order Lambda.

Runs against simulated DynamoDB (moto), so no AWS account is needed:

    pip install -r lambdas/create_order/tests/requirements.txt
    python -m unittest discover -s lambdas/create_order/tests -v
"""

import importlib
import json
import os
import sys
import unittest
from decimal import Decimal

os.environ.update(
    AWS_DEFAULT_REGION="us-east-1",
    AWS_ACCESS_KEY_ID="testing",
    AWS_SECRET_ACCESS_KEY="testing",
    PURCHASE_ORDERS_TABLE="test-purchase-orders",
    ORDER_CREATORS_GROUP="order-creators",
    MAX_LINES="5",
    MAX_ORDER_TOTAL="100000",
)

import boto3  # noqa: E402
from moto import mock_aws  # noqa: E402

LAMBDA_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RFC = "KIJ0906199R1"


def event(body, groups="[order-creators]", route="POST /orders", raw=None):
    claims = {"sub": "user-1", "username": "user-1"}
    if groups is not None:
        claims["cognito:groups"] = groups
    return {
        "routeKey": route,
        "body": raw if raw is not None else json.dumps(body),
        "isBase64Encoded": False,
        "requestContext": {"authorizer": {"jwt": {"claims": claims}}},
    }


def order(**changes):
    body = {
        "supplier_rfc": RFC,
        "order_id": "OC-2701",
        "lines": [
            {"description": "Detergente en polvo 1 kg", "unit": "Pieza", "quantity": 40, "unit_price": "42.00"},
            {"description": "Cloro 950 ml", "unit": "pieza", "quantity": "30", "unit_price": 18.5},
        ],
    }
    body.update(changes)
    return body


@mock_aws
class CreateOrderTest(unittest.TestCase):
    def setUp(self):
        self.table = boto3.resource("dynamodb").create_table(
            TableName="test-purchase-orders",
            KeySchema=[{"AttributeName": "supplier_rfc", "KeyType": "HASH"},
                       {"AttributeName": "order_id", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": "supplier_rfc", "AttributeType": "S"},
                                  {"AttributeName": "order_id", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        sys.path.insert(0, LAMBDA_DIR)
        sys.modules.pop("handler", None)
        self.handler = importlib.import_module("handler")
        sys.path.remove(LAMBDA_DIR)

    def call(self, evt):
        result = self.handler.handler(evt, None)
        return result["statusCode"], json.loads(result["body"])

    def stored(self, order_id="OC-2701"):
        return self.table.get_item(Key={"supplier_rfc": RFC, "order_id": order_id}).get("Item")

    def test_creates_an_open_order_with_nothing_invoiced(self):
        status, body = self.call(event(order()))
        self.assertEqual(status, 201)
        self.assertEqual(body, {"supplier_rfc": RFC, "order_id": "OC-2701", "status": "open"})
        item = self.stored()
        self.assertEqual(item["status"], "open")
        self.assertEqual(item["invoiced_quantities"], {})
        self.assertEqual(item["currency"], "MXN")
        self.assertEqual(item["created_by"], "user-1")
        self.assertEqual([line["line"] for line in item["lines"]], [1, 2])
        self.assertEqual(item["lines"][0]["unit"], "pieza")
        self.assertEqual(item["lines"][1]["quantity"], Decimal("30"))
        self.assertEqual(item["lines"][1]["unit_price"], Decimal("18.5"))

    def test_status_in_the_request_is_ignored(self):
        self.call(event(order(status="closed", invoiced_quantities={"1": 40})))
        item = self.stored()
        self.assertEqual(item["status"], "open")
        self.assertEqual(item["invoiced_quantities"], {})

    def test_order_id_is_generated_when_missing(self):
        status, body = self.call(event(order(order_id="")))
        self.assertEqual(status, 201)
        self.assertRegex(body["order_id"], r"^OC-\d{8}-[0-9A-F]{6}$")
        self.assertIsNotNone(self.stored(body["order_id"]))

    def test_existing_order_is_never_overwritten(self):
        self.call(event(order()))
        status, body = self.call(event(order(lines=[{"description": "Otro", "unit": "pieza", "quantity": 1,
                                                     "unit_price": 1}])))
        self.assertEqual(status, 409)
        self.assertEqual(len(self.stored()["lines"]), 2)

    def test_only_the_creators_group_may_create(self):
        for groups in (None, "", "[viewers]"):
            status, _ = self.call(event(order(), groups=groups))
            self.assertEqual(status, 403)
        self.assertIsNone(self.stored())

    def test_group_claim_as_list_or_with_several_groups(self):
        status, _ = self.call(event(order(), groups=["viewers", "order-creators"]))
        self.assertEqual(status, 201)
        status, _ = self.call(event(order(order_id="OC-2702"), groups="[viewers order-creators]"))
        self.assertEqual(status, 201)

    def test_invalid_rfc_and_order_id_are_rejected(self):
        for changes in ({"supplier_rfc": "NOTANRFC"}, {"supplier_rfc": ""}, {"order_id": "OC 1"},
                        {"order_id": "OC-<script>"}, {"order_id": "X" * 41}):
            status, body = self.call(event(order(**changes)))
            self.assertEqual(status, 400, changes)
            self.assertIn("error", body)

    def test_lines_are_checked(self):
        bad_lines = [
            [],
            [{"description": "A", "unit": "pieza", "quantity": 0, "unit_price": 1}],
            [{"description": "A", "unit": "pieza", "quantity": -1, "unit_price": 1}],
            [{"description": "A", "unit": "pieza", "quantity": 1, "unit_price": "1.001"}],
            [{"description": "A", "unit": "pieza", "quantity": "1.0001", "unit_price": 1}],
            [{"description": "A", "unit": "pieza", "quantity": "NaN", "unit_price": 1}],
            [{"description": "A", "unit": "pieza", "quantity": True, "unit_price": 1}],
            [{"description": "", "unit": "pieza", "quantity": 1, "unit_price": 1}],
            [{"description": "A", "unit": "", "quantity": 1, "unit_price": 1}],
            [{"description": "A" * 201, "unit": "pieza", "quantity": 1, "unit_price": 1}],
            [{"description": "A", "unit": "pieza", "quantity": 1, "unit_price": 1}] * 6,
            ["not a line"],
        ]
        for lines in bad_lines:
            status, _ = self.call(event(order(lines=lines)))
            self.assertEqual(status, 400, lines)
        self.assertIsNone(self.stored())

    def test_total_above_the_limit_is_rejected(self):
        status, body = self.call(event(order(lines=[{"description": "A", "unit": "pieza", "quantity": 1001,
                                                     "unit_price": 100}])))
        self.assertEqual(status, 400)
        self.assertIn("above the limit", body["error"])

    def test_only_mxn(self):
        status, _ = self.call(event(order(currency="USD")))
        self.assertEqual(status, 400)

    def test_text_is_normalized_and_control_characters_removed(self):
        lines = [{"description": "  Toner​ 85A\n negro‮ ", "unit": " Caja ", "quantity": 1, "unit_price": 1}]
        self.call(event(order(lines=lines)))
        line = self.stored()["lines"][0]
        self.assertEqual(line["description"], "Toner 85A negro")
        self.assertEqual(line["unit"], "caja")

    def test_bad_bodies(self):
        self.assertEqual(self.call(event(None, raw="{not json"))[0], 400)
        self.assertEqual(self.call(event(None, raw="[]"))[0], 400)
        self.assertEqual(self.call(event(None, raw="x" * 40000))[0], 413)

    def test_other_routes_are_not_found(self):
        self.assertEqual(self.call(event(order(), route="GET /orders"))[0], 404)
        self.assertEqual(self.call({})[0], 404)


if __name__ == "__main__":
    unittest.main()
