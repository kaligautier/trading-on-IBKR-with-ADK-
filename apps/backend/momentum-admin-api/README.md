# Momentum admin API

Small private operator API over `momentum._suggestions.ticker_suggestions`. It
lists suggestions, adds tickers directly as approved, and approves or rejects
suggestions made through the public MCP. It does not start analyses.

| Route | Effect |
| --- | --- |
| `GET /v1/suggestions?status=pending\|approved\|rejected\|all&limit=100` | List, newest first. Default `pending`. |
| `POST /v1/tickers` `{"symbol": "AAPL", "reason": "..."}` | Add an approved ticker (`source=admin`). 201 when new; 200 when it existed, after approving it if needed. |
| `POST /v1/suggestions/{id}/approve` `{"reason": ""}` | Approve. |
| `POST /v1/suggestions/{id}/reject` `{"reason": "..."}` | Reject; a reason is required. |
| `GET /health`, `GET /ready` | Liveness; readiness checks the database. |

`reviewed_by` records the operator's Google email, read from the identity token
Cloud Run IAM has already verified. `suggested_by` stores only a SHA-256
fingerprint. Locally, `AUTH_MODE=token` with an `API_TOKEN` of 16+ characters
records `local-operator`.

## Database access

The dedicated `momentum_suggestions_admin` login has `CONNECTION LIMIT 1` and the
service runs one instance with a one-connection pool (`database/connection-budget.json`).
Migration `003-suggestion-review.sql` grants it SELECT, column INSERT and UPDATE of
the review columns only: no DELETE, no symbol change, no access to analyses.

## Call it

```sh
URL=$(terraform -chdir=infra/momentum-admin-api output -raw service_url)
TOKEN=$(gcloud auth print-identity-token)
curl -s -H "Authorization: Bearer $TOKEN" "$URL/v1/suggestions"
curl -s -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"symbol":"NVDA","reason":"Nasdaq 100 top 10"}' "$URL/v1/tickers"
```

## First deployment

1. Create the Aiven user `momentum_suggestions_admin` (console or Aiven MCP).
2. As `avnadmin`, run `database/domains/momentum/bootstrap.sql` on `momentum`: it
   sets the connection limit, CONNECT and timeouts, and rejects an unsafe role.
3. Apply migration 003 with the reviewed offline maintenance (`database/README.md`).
4. Build with `gcloud builds submit --config infra/momentum-admin-api/cloudbuild.yaml apps/backend/momentum-admin-api`,
   pin the digest in `config/preprod.tfvars`, and list operators as `user:`
   members in the ignored `config/identities.local.tfvars`.
5. Create only the secret container with
   `terraform apply -target=google_secret_manager_secret.database`, then add a
   version holding
   `postgresql://momentum_suggestions_admin:PASSWORD@HOST:PORT/momentum?sslmode=verify-full&sslrootcert=/etc/database/ca.pem`.
6. Pin that version in `config/preprod.tfvars`, then plan and apply the root.

## Develop

```sh
uv sync --frozen
uv run --frozen pytest
bash ../momentum-api/scripts/test_database.sh start
MOMENTUM_ADMIN_TEST_DATABASE=1 uv run --frozen pytest
bash ../momentum-api/scripts/test_database.sh stop
```
