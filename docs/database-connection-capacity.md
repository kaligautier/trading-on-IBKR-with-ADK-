# Shared PostgreSQL capacity: 20 total connections

The observed server has 20 connections (checked with `pg_settings` on 2026-11-29),
3 superuser-reserved slots and no other reserved slots. Ordinary consumers therefore
share **17** slots; 3 stay unallocated. Live administrator inspection also found one provider client
connection. Runtime and migrations therefore use separate phases. The executable
contract is `database/capacity/budget.json`; validate it with
`database/capacity/check.sh` (jq only; `just capacity` also runs its policy tests, and
the `Database capacity` workflow runs both). It also checks the domain role limits in
`database/domains.json`, the scanner, reader and Momentum API pool settings, and the
LiteLLM pool in `infra/litellm/foundation.tf`. The application allocation includes idle pools and
admission attempts, not just active SQL statements.

| Consumer / login | Maximum | Normal use |
| --- | ---: | --- |
| Scanner writer | 3 | One admitted HTTP/job workflow: result + session; one admission probe |
| Scanner reader | 1 | One reader pool |
| Momentum results writer | 2 | One admitted workflow/result/memory connection; one admission probe |
| Momentum sessions writer | 1 | One admitted workflow's ADK sessions |
| Momentum reader | 1 | One reader pool |
| Momentum suggestions admin | 1 | One operator review pool (momentum-admin-api, one instance) |
| LiteLLM | 2 | Admin and inference gateway, one connection each |
| Aiven internal client | 1 | Counted conservatively in ordinary capacity |
| database_migrator | 1 offline only | All application connections must first drain |
| Operator | 1 | Inventory/diagnostic connection |
| PostgreSQL superuser reserve | 3 | Unavailable to application logins |
| **Runtime total** | **16 of 20** | 11 application + 1 provider + 1 operator + 3 reserve |
| **Migration total** | **6** | 1 migrator + 1 provider + 1 operator + 3 reserve |

The Scanner HTTP and scheduled entry points share one database advisory lock.
Momentum has its own lock. Admission holds the existing result connection outside
any transaction; result writes reuse it. A competing normal execution receives a
bounded busy outcome before model calls. Cancellation/crash closes that connection
and releases the session lock. Runtime-role limits are an additional hard boundary
across old/new revisions and transient Cloud Run excess instances. A database
connection refusal is a capacity fault, not a successful admission rejection.

## Rollout gate

This is an implementation target, **not a claim that live role limits or secrets
have already changed**. The earlier reader-only inventory could not see all server
sessions. It is insufficient to establish provider headroom. A full-visibility
operator must run `database/capacity/snapshot.sql`, save only its JSON
row, and run `database/capacity/check.sh snapshot.json runtime`. This rejects
hidden statistics, different server settings, elevated/wrong-limit runtime roles,
or more than the one allocated provider client. Do not consume the operator slot
or increase the tier. Runtime snapshots reject any active migration connection.

Use a maintenance replacement, not an overlapping rolling release:

1. Pause scheduled/manual dispatch and ingress to the affected service. Let active
   work finish, then stop its old revisions and connection pools. Keep the operator
   connection available. Do not terminate in-flight writes to force this gate.
2. Drain every application, including both readers and LiteLLM, before a migration.
   Validate a fresh inventory with `check.sh snapshot.json migration`; it requires all application
   connections to be zero and the pause attestation. Apply the reviewed role bootstrap and the one-connection LiteLLM secret/config
   changes only after their old pools drain. Existing sessions are not evicted by
   lowering role limits. Apply the memory migration before the new Momentum worker.
3. Export a fresh full-visibility snapshot. Set `ingress_and_dispatch_paused=true`
   only after verifying the external controls; this is an explicit operator
   attestation, not a database-discoverable fact. Invoke the gate with every target
   login after the phase, for example `check.sh snapshot.json runtime litellm`. Any remaining target connections
   reject replacement. Keep dispatch paused until the gate and rollout finish.
4. Run migrations serially. LiteLLM's own Prisma migration uses its existing role
   allocation **while both LiteLLM services are stopped**; never overlap it with
   their two live pools. Domain Liquibase uses the separate migrator allowance.
5. Close the migrator connection, validate `check.sh snapshot.json runtime`, then start one replacement per service, verify pools/roles and runtime behavior,
   then restore ingress/dispatch. Re-run the inventory gate. Roll back application
   images without removing retained memory or rewriting Liquibase history.

Readers and LiteLLM retain bounded pools and need the drain gate during replacement.
Unexpected old/new overlap can produce bounded database failures because role caps
remain global. This protects headroom; it does not promise uninterrupted service
under unsupported overlap or arbitrary launch floods. No paid tier, pooler or queue
is added. Deployment is not automated by this read-only validator.

PostgreSQL [reserved-slot rules](https://www.postgresql.org/docs/18/runtime-config-connection.html),
[role limits](https://www.postgresql.org/docs/18/sql-createrole.html) and
[session advisory locks](https://www.postgresql.org/docs/18/explicit-locking.html#ADVISORY-LOCKS)
are the underlying boundaries. Cloud Run instance/task settings alone do not bound
independent job executions or deployment overlap.
