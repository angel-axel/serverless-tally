"""Tests for the invoice XML download Lambda.

Runs against simulated DynamoDB and S3 (moto), so no AWS account is needed:

    pip install -r lambdas/invoice_xml/tests/requirements.txt
    python -m unittest discover -s lambdas/invoice_xml/tests -v
"""

import base64
import importlib
import os
import sys
import unittest

os.environ.update(
    AWS_DEFAULT_REGION="us-east-1",
    AWS_ACCESS_KEY_ID="testing",
    AWS_SECRET_ACCESS_KEY="testing",
    INVOICES_TABLE="test-invoices",
    BUCKET="test-bucket",
    MAX_XML_BYTES="1000",
)

import boto3  # noqa: E402
from moto import mock_aws  # noqa: E402

LAMBDA_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MATCHED = "5E8ABC64-7F9B-4DAC-9E5A-6C8D0E2F4A05"
REVIEW = "4D7FAB53-6E8A-4C9B-8D4F-5B7C9D1E3F04"
XML = '<?xml version="1.0" encoding="UTF-8"?><cfdi:Comprobante Total="3380.16">Tóner</cfdi:Comprobante>'.encode()


def event(uuid, route="GET /invoices/{uuid}/xml", signed_in=True):
    claims = {"sub": "user-1"} if signed_in else {}
    return {
        "routeKey": route,
        "pathParameters": {"uuid": uuid},
        "requestContext": {"authorizer": {"jwt": {"claims": claims}}},
    }


@mock_aws
class InvoiceXmlTest(unittest.TestCase):
    def setUp(self):
        dynamodb = boto3.resource("dynamodb")
        self.table = dynamodb.create_table(
            TableName="test-invoices",
            KeySchema=[{"AttributeName": "uuid", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "uuid", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        s3 = boto3.client("s3")
        s3.create_bucket(Bucket="test-bucket")
        for uuid, status in ((MATCHED, "matched"), (REVIEW, "needs_review")):
            key = f"invoices/pending/{uuid}/abc.xml"
            s3.put_object(Bucket="test-bucket", Key=key, Body=XML)
            self.table.put_item(Item={"uuid": uuid, "status": status, "xml_key": key})
        sys.path.insert(0, LAMBDA_DIR)
        sys.modules.pop("handler", None)
        self.module = importlib.import_module("handler")
        self.s3 = s3

    def tearDown(self):
        sys.path.remove(LAMBDA_DIR)

    def test_matched_invoice_is_returned_as_an_attachment(self):
        result = self.module.handler(event(MATCHED.lower()), None)
        self.assertEqual(result["statusCode"], 200)
        self.assertTrue(result["isBase64Encoded"])
        self.assertEqual(base64.b64decode(result["body"]), XML)
        self.assertEqual(result["headers"]["Content-Type"], "application/xml")
        self.assertEqual(result["headers"]["Content-Disposition"], f'attachment; filename="{MATCHED}.xml"')
        self.assertEqual(result["headers"]["X-Content-Type-Options"], "nosniff")

    def test_only_matched_invoices_are_served(self):
        self.assertEqual(self.module.handler(event(REVIEW), None)["statusCode"], 404)

    def test_unknown_or_invalid_uuid(self):
        self.assertEqual(self.module.handler(event("00000000-0000-0000-0000-000000000000"), None)["statusCode"], 404)
        for bad in ("", "../emails/x", "5E8ABC64", MATCHED + "/../x"):
            self.assertEqual(self.module.handler(event(bad), None)["statusCode"], 400)

    def test_key_outside_the_invoice_prefix_is_refused(self):
        self.s3.put_object(Bucket="test-bucket", Key="emails/raw", Body=b"secret")
        self.table.put_item(Item={"uuid": MATCHED, "status": "matched", "xml_key": "emails/raw"})
        result = self.module.handler(event(MATCHED), None)
        self.assertEqual(result["statusCode"], 404)
        self.assertNotIn("secret", result["body"])

    def test_large_files_are_refused(self):
        key = f"invoices/pending/{MATCHED}/abc.xml"
        self.s3.put_object(Bucket="test-bucket", Key=key, Body=b"x" * 1001)
        self.assertEqual(self.module.handler(event(MATCHED), None)["statusCode"], 413)

    def test_requires_a_user_and_the_route(self):
        self.assertEqual(self.module.handler(event(MATCHED, signed_in=False), None)["statusCode"], 401)
        self.assertEqual(self.module.handler(event(MATCHED, route="GET /orders"), None)["statusCode"], 404)


if __name__ == "__main__":
    unittest.main()
