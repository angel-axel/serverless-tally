# Orders page (site)

Static page in `site/`, published at `https://<domain>/` (it is the whole site). It shows every purchase order, what is still pending per line, and the invoices linked to it with their status and decision reasons. Members of the order creators group also get a New order tab to create purchase orders (see `lambdas/create_order`).

- Sign-in: Cognito managed login, authorization code with PKCE; the app client has no secret.
- Data: `GET /orders` to list and `POST /orders` to create, on the HTTP API, with the Cognito access token. See `lambdas/orders_api` and `lambdas/create_order`.
- Orders with status `open` are shown as pending.
- Every API value is written with `textContent`; nothing is inserted as HTML.

## config.js

`site/config.js` is not in the repository; `.gitignore` excludes it. The site build (`site-deploy.yml`) writes it before `aws s3 sync` from the SSM parameter `/tally/orders-page/config`, which Terraform keeps up to date (sign-in domain, client ID, API URL, redirect and logout URLs, and the order creators group). The build fails if the parameter is missing, so apply the infrastructure before the first site deploy.

The site build's CodeBuild role needs `ssm:GetParameter` on that parameter.

To try the page locally, create `config.js` by hand:

```
aws ssm get-parameter --name /tally/orders-page/config --query Parameter.Value --output text
```

and wrap the value as `window.ORDERS_CONFIG = Object.freeze(<value>);`.

## Users

Users are created by an administrator; there is no self sign-up:

```
aws cognito-idp admin-create-user --user-pool-id <pool id> --username <email> --user-attributes Name=email,Value=<email> Name=email_verified,Value=true
```

The pool ID is the Terraform output `cognito_user_pool_id`.

To let a user create orders, add them to the group (Terraform output `order_creators_group_name`):

```
aws cognito-idp admin-add-user-to-group --user-pool-id <pool id> --username <email> --group-name order-creators
```

The group arrives in the access token, so the user must sign out and in again. The page only uses it to show the New order tab; the create-order Lambda checks it again on every request.
