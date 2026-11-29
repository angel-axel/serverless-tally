# create_order

Lambda behind API Gateway that creates a purchase order from the orders page.

## Route

`POST /orders` with a JSON body:

```json
{
  "supplier_rfc": "KIJ0906199R1",
  "order_id": "OC-2701",
  "currency": "MXN",
  "lines": [
    {"description": "Detergente en polvo 1 kg", "unit": "pieza", "quantity": 40, "unit_price": "42.00"}
  ]
}
```

- `order_id` is optional; without it one is generated as `OC-<yyyymmdd>-<6 hex>`.
- `currency` is optional and only `MXN` is accepted.
- Answers `201` with `supplier_rfc`, `order_id` and `status`; `400` with an `error` text for invalid input; `401` if the token carries no user; `409` if the order already exists; `413` for bodies over 32 KB.

Every new order is stored with `status` `open` (pending invoices) and an empty `invoiced_quantities`, whatever the request says. Only the decision Lambda moves it forward afterwards.

## Checks

- API Gateway only invokes the function with a valid access token from the orders user pool. That pool has no self sign-up: every account is created by an administrator, so every signed-in user is an administrator of the page.
- RFC and order ID formats; quantities above zero with at most 3 decimals; unit prices above zero with at most 2 decimals; descriptions up to 200 characters and units up to 40, single line, with control and invisible characters removed; at most `MAX_LINES` lines; total at most `MAX_ORDER_TOTAL`.
- The write is conditional on the key not existing: an order is never overwritten.

## Security

- The IAM role may only `dynamodb:PutItem` on the purchase orders table, with the attributes listed in the policy.
- Order descriptions are written by people of the business, but the agent reads them through `find_open_orders`. They are limited to plain single-line text for that reason.

## Environment

| Variable | Meaning |
|---|---|
| `PURCHASE_ORDERS_TABLE` | Purchase orders table name |
| `MAX_LINES` | Most lines per order (default 50) |
| `MAX_ORDER_TOTAL` | Highest order total, quantity × price (default 1000000) |

## Tests

```
pip install -r lambdas/create_order/tests/requirements.txt
python -m unittest discover -s lambdas/create_order/tests -v
```
