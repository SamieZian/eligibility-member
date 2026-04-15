# eligibility-member

**Members + dependents directory** with KMS-encrypted SSN.

## What this service does

Stores subscriber and dependent demographics. SSN is **envelope-encrypted** at rest via KMS — only the last 4 digits are stored in the clear. Upserts by `(tenant_id, card_number)`. Emits `MemberUpserted` events when records change.

This is **one of 7 microservices** in the [Eligibility & Enrollment Platform](https://github.com/SamieZian/eligibility-platform). Each service has its own repo, its own database, its own Dockerfile, its own deployment lifecycle.

## Prerequisites

| Tool | Version | Why |
|---|---|---|
| Docker | 24+ | Container runtime |
| Docker Compose | v2 (the `docker compose` plugin) | Local orchestration |
| Python | 3.11+ | Standalone dev (optional) |
| GNU Make | any recent | Convenience targets (optional) |

The easiest way to use this service is via the orchestration repo:
```bash
git clone https://github.com/SamieZian/eligibility-platform
cd eligibility-platform
./bootstrap.sh         # clones this repo and 6 siblings
make up                # boots the whole stack with this svc included
```

## Companion repos

| Repo | What |
|---|---|
| [`eligibility-platform`](https://github.com/SamieZian/eligibility-platform) | Orchestration + docker-compose + sample 834 + demo |
| [`eligibility-atlas`](https://github.com/SamieZian/eligibility-atlas) | Bitemporal enrollment service |
| [`eligibility-member`](https://github.com/SamieZian/eligibility-member) | Members + dependents (KMS-encrypted SSN) |
| [`eligibility-group`](https://github.com/SamieZian/eligibility-group) | Payer / employer / subgroup / plan visibility |
| [`eligibility-plan`](https://github.com/SamieZian/eligibility-plan) | Plan catalog (Redis cache-aside) |
| [`eligibility-bff`](https://github.com/SamieZian/eligibility-bff) | GraphQL gateway + file upload |
| [`eligibility-workers`](https://github.com/SamieZian/eligibility-workers) | Stateless workers — ingestion / projector / outbox-relay |
| [`eligibility-frontend`](https://github.com/SamieZian/eligibility-frontend) | React + TS UI |

## Quickstart (standalone, with this repo only)

```bash
# 1. Configure
cp .env.example .env
# (edit values if needed — defaults work for local docker)

# 2. Build the image
docker build -t eligibility-member:local .

# 3. Spin a Postgres for it
docker run -d --name pg-member \
  -e POSTGRES_PASSWORD=dev_pw \
  -p 5442:5432 postgres:15-alpine

# 4. Run the service against that DB
docker run --rm -p 6442:8000 \
  --env-file .env \
  -e DATABASE_URL=postgresql+psycopg://postgres:dev_pw@host.docker.internal:5442/postgres \
  eligibility-member:local

# 5. Health check
curl http://localhost:6442/livez
```

## Develop locally without Docker

```bash
# Prereqs: Python 3.11+, Poetry 1.8+
poetry install            # creates .venv and installs everything
poetry run python -m app.main
poetry run pytest tests -q
```

## Project layout (hexagonal)

```
.
├── app/
│   ├── domain/         # Pure business logic — no I/O
│   ├── application/    # Use-cases, command handlers
│   ├── infra/          # SQLAlchemy repos, KMS, Redis, ORM models
│   ├── interfaces/     # FastAPI routers (HTTP)
│   ├── settings.py     # Pydantic env-driven config
│   └── main.py         # FastAPI app + lifespan
├── tests/              # pytest unit tests
├── migrations/         # Alembic (prod schema migrations)
├── libs/               # Vendored shared code
│   └── python-common/  # outbox, pubsub, errors, retry, circuit breaker, kms
├── .env.example        # All env vars documented
├── Dockerfile
├── pyproject.toml
└── README.md
```

## Environment variables

See [`.env.example`](.env.example) for the full list with defaults. Required:

- `SERVICE_NAME` — used in logs/traces
- `DATABASE_URL` — Postgres connection string
- `PUBSUB_PROJECT_ID` — Pub/Sub project (any value for local emulator)
- `PUBSUB_EMULATOR_HOST` — `pubsub:8085` when running with compose, unset in prod

Optional:
- `LOG_LEVEL` (`INFO`)
- `OTEL_EXPORTER_OTLP_ENDPOINT` — when set, traces export to that endpoint
- `TENANT_DEFAULT` — fallback tenant id when no header

## API

See `app/interfaces/api.py` for the route list. Standard endpoints:

- `GET /livez` → liveness probe
- `GET /readyz` → readiness probe (checks deps reachable)

## Testing via curl

Service listens on port **8002** (or the standalone port you bind it to).

```bash
BASE=http://localhost:8002
T=11111111-1111-1111-1111-111111111111
EMP=22222222-2222-2222-2222-222222222222
```

**Upsert a member** (by `card_number`)

```bash
curl -s -X POST $BASE/members \
  -H "Content-Type: application/json" -H "X-Tenant-Id: $T" \
  -H "Idempotency-Key: $(uuidgen)" \
  -d "{
    \"tenant_id\": \"$T\",
    \"employer_id\": \"$EMP\",
    \"first_name\": \"PRIYA\",
    \"last_name\": \"SHARMA\",
    \"dob\": \"1990-02-15\",
    \"card_number\": \"DEMO-0001\",
    \"gender\": \"F\"
  }" | jq .
# → {"id": "...", "card_number": "DEMO-0001", ...}
```

**Look up by id** — `X-Tenant-Id` **required** (403 without, 404 on cross-tenant)

```bash
MID="paste-the-id-from-above"
curl -s "$BASE/members/$MID" -H "X-Tenant-Id: $T" | jq .
```

**Look up by card number**

```bash
curl -s "$BASE/members?cardNumber=DEMO-0001&tenantId=$T" | jq .
```

**Tenant isolation proof**

```bash
# No tenant header → 403 TENANT_REQUIRED
curl -s "$BASE/members/$MID" | jq .

# Wrong tenant → 404 MEMBER_NOT_FOUND (existence hidden)
curl -s "$BASE/members/$MID" -H "X-Tenant-Id: 99999999-9999-9999-9999-999999999999" | jq .
```

**Optimistic lock** — the upsert re-uses the existing `version` on update. Two concurrent upserts with the same stale version → one returns 412 `MEMBER_VERSION_CONFLICT`. Caller must re-fetch and retry.

**Add a dependent**

```bash
curl -s -X POST "$BASE/members/$MID/dependents" \
  -H "Content-Type: application/json" -H "X-Tenant-Id: $T" \
  -d '{
    "relationship": "spouse",
    "first_name": "RAHUL", "last_name": "SHARMA",
    "dob": "1988-07-12", "gender": "M"
  }' | jq .
```

## Patterns used

- Hexagonal architecture (domain / application / infra / interfaces)
- Transactional outbox for at-least-once event delivery
- Optimistic locking via `version` column (WHERE id AND version=?) — 412 on stale write
- Envelope-encrypted SSN at rest (KMS master key wraps per-row DEK)
- Structured JSON logs with correlation ID + automatic PHI scrubber
- OpenTelemetry traces (BFF → service → DB)
- Circuit breakers on outbound HTTP

## License

MIT.
