# Orders page

Static page published at `https://<domain>/orders/index.html`. It shows every purchase order, what is still pending per line, and the invoices linked to it with their status and decision reasons.

- Sign-in: Cognito managed login, authorization code with PKCE; the app client has no secret.
- Data: `GET /orders` on the HTTP API, with the Cognito access token. See `lambdas/orders_api`.
- Every API value is written with `textContent`; nothing is inserted as HTML.

## config.js

`config.js` is not in the repository. The site build (`site-deploy.yml`) writes it before `aws s3 sync` from the SSM parameter `/tally/orders-page/config`, which Terraform keeps up to date (sign-in domain, client ID, API URL, redirect and logout URLs). The build fails if the parameter is missing, so apply the infrastructure before the first site deploy.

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
