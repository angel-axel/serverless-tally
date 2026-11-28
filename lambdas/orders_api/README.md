# orders_api

Read-only Lambda behind API Gateway that serves the orders web page.

## Route

`GET /orders` returns:

- `orders`: every purchase order, newest first, with its status, currency, lines (`quantity`, `unit_price`, `invoiced`, `pending`) and the invoices linked to it.
- `invoices_without_order`: invoices that have no order yet (still `received`, sent to review before the agent ran, or proposed with an order that does not exist).
- `truncated`: `true` when a table had more than `MAX_ITEMS` items and the answer was cut.

An invoice is linked to an order only when both the supplier RFC and the order ID match.

Every other route returns 404.

## What it does not return

- Invoice descriptions or any other supplier-written text.
- The agent's notes or proposal details.

The page shows the decision reasons, which are fixed texts written by the decision Lambda.

## Security

- API Gateway (HTTP API) rejects any request without a valid Cognito access token, so the function never sees an anonymous call.
- The IAM role may only `dynamodb:Scan` the two tables, and only the attributes in `ORDER_ATTRIBUTES` and `INVOICE_ATTRIBUTES`. The policy repeats the list; a test keeps the code's list fixed, so changing it means changing both.
- Responses carry `Cache-Control: no-store`.

## Environment

| Variable | Meaning |
|---|---|
| `INVOICES_TABLE` | Invoices table name |
| `PURCHASE_ORDERS_TABLE` | Purchase orders table name |
| `MAX_ITEMS` | Most items read per table (default 1000) |

## Tests

```
pip install -r lambdas/orders_api/tests/requirements.txt
python -m unittest discover -s lambdas/orders_api/tests -v
```
