# invoice_xml

Lambda behind API Gateway that lets an administrator download, from the orders page, the CFDI XML of an invoice that matched a purchase order.

## Route

`GET /invoices/{uuid}/xml`

- `200` with the XML file, `Content-Disposition: attachment; filename="<UUID>.xml"`.
- `400` if the UUID is not a CFDI UUID; `401` if the token carries no user; `404` if there is no invoice with that UUID or its status is not `matched`; `413` if the file is over `MAX_XML_BYTES`.

## Checks

- API Gateway only invokes the function with a valid access token from the orders user pool.
- Only invoices with status `matched` are served: the page offers the file that made the match, never one in review or rejected.
- The S3 key is read from the invoice record and must be under `invoices/pending/<UUID>/` and end in `.xml`. Nothing in the request becomes part of the key.
- The response is an attachment with `X-Content-Type-Options: nosniff`, so the browser saves the supplier's file instead of rendering it.

## Security

- `dynamodb:GetItem` on the invoices table, limited to the attributes `uuid`, `status` and `xml_key`.
- `s3:GetObject` only on `invoices/pending/*`.

## Environment

| Variable | Meaning |
|---|---|
| `INVOICES_TABLE` | Invoices table name |
| `BUCKET` | Bucket that stores the invoices |
| `MAX_XML_BYTES` | Largest file served (default 2 MB) |

## Tests

```
pip install -r lambdas/invoice_xml/tests/requirements.txt
python -m unittest discover -s lambdas/invoice_xml/tests -v
```
