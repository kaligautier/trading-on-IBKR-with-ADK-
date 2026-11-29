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

`reviewed_by` is the operator's email from the ID token Cloud Run IAM verified
(`X-Serverless-Authorization` when sent, since Cloud Run then leaves
`Authorization` unchecked). `suggested_by` stores a SHA-256 fingerprint only.
Locally, `AUTH_MODE=token` with an `API_TOKEN` records `local-operator`.
The `momentum_suggestions_admin` login has one connection, matched by one instance
with a one-connection pool (`database/capacity/budget.json`). It cannot delete,
change a symbol or read analyses (migration `003-suggestion-review.sql`).
Call it with `-H "Authorization: Bearer $(gcloud auth print-identity-token)"`.
Deployment: [infra/momentum-admin-api](../../../infra/momentum-admin-api/README.md).
Develop: `uv run --frozen pytest`; with the momentum-api fixture started
(`../momentum-api/scripts/test_database.sh start`), add `MOMENTUM_ADMIN_TEST_DATABASE=1`.
