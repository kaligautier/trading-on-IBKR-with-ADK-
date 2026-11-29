# Momentum admin API infrastructure

Private Cloud Run service for [momentum-admin-api](../../apps/backend/momentum-admin-api/README.md):
IAM-only `user:` invokers, one instance at most (the `momentum_suggestions_admin`
role has one connection), scale to zero, its own database URL secret and the CA
managed by `infra/momentum-api`.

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

