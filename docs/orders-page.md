# Orders page (site)

Static page in `site/`, published at `https://<domain>/` (it is the whole site). It is an administration page: it shows every purchase order, what is still pending per line, and the invoices linked to it with their status and decision reasons. Orders can be filtered by status, the XML of each matched invoice can be downloaded, and the New order tab creates purchase orders. Nothing is shown or callable without a valid session.

- Sign-in: Cognito managed login, authorization code with PKCE; the app client has no secret.
- Data, on the HTTP API with the Cognito access token (every route has the JWT authorizer):
  - `GET /orders` lists orders and their invoices (`lambdas/orders_api`);
  - `POST /orders` creates an order (`lambdas/create_order`);
  - `GET /invoices/{uuid}/xml` downloads the XML of a matched invoice (`lambdas/invoice_xml`).
- Orders with status `open` are shown as pending.
- Every API value is written with `textContent`; nothing is inserted as HTML.

## config.js

`site/config.js` is not in the repository; `.gitignore` excludes it. The site build (`site-deploy.yml`) writes it before `aws s3 sync` from the SSM parameter `/tally/orders-page/config`, which Terraform keeps up to date (sign-in domain, client ID, API URL, redirect and logout URLs). The build fails if the parameter is missing, so apply the infrastructure before the first site deploy.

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

Every user of the pool is an administrator of the page: they can view orders, create them and download matched invoices. Give accounts only to the people who should do that.
