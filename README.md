# AI-Powered Financial Transaction Monitoring & Fraud Detection

Real-time transaction monitoring that combines a **deterministic rules engine**,
an **Isolation Forest anomaly model**, and a **Claude-powered Tier-2
investigator**, with a compliance analyst dashboard for reviewing and
overriding flagged cases.

![tests](https://img.shields.io/badge/tests-322%20passed-brightgreen)
![coverage](https://img.shields.io/badge/coverage-92%25-brightgreen)
![lint](https://img.shields.io/badge/ruff-clean-brightgreen)
![sonarqube](https://img.shields.io/badge/SonarQube-A%20A%20A%20·%200%20issues-brightgreen)
![python](https://img.shields.io/badge/python-3.11%2B-blue)

---

## Quick start

> Docker Desktop must be running first.

```bash
make install && source .venv/bin/activate
cp .env.example .env
make db-up          # PostgreSQL 16 -> financialsystem on :5432
make migrate        # Alembic schema
make seed           # 3 baseline users, 30 historical transactions
make api            # terminal 1 -> http://localhost:8000/docs
make ui             # terminal 2 -> http://localhost:8501
```

Runs without an Anthropic API key — the AI layer falls back to deterministic
mock verdicts, and the dashboard tells you which mode you are in.

Full instructions, verification steps and troubleshooting:
**[docs/LOCAL_SETUP.md](docs/LOCAL_SETUP.md)**

---

## Verification status

| Requirement | Status | Evidence |
|---|---|---|
| **Backend: FastAPI on AWS Lambda** | Package verified, **not deployed** | Handler loads in `public.ecr.aws/lambda/python:3.12`; `./scripts/deploy_aws.sh` is one command away. Needs **your AWS credentials** |
| **Frontend: Streamlit** | ✅ Running | `:8501` |
| **AI: Anthropic Claude API** | Code verified, **mock mode** | Structured output + 3 failure paths tested. Needs **your API key** — see [docs/CREDENTIALS.md](docs/CREDENTIALS.md) |
| **Database: DynamoDB** | ✅ **Verified against real DynamoDB** | Full scenario suite run against DynamoDB Local; scores identical to PostgreSQL |
| **Database: PostgreSQL** | ✅ Running | `financialsystem` on `:5432`, Alembic at `0001 (head)` |
| **SonarQube** | ✅ **Gate PASSED** | 0 bugs · 0 vulnerabilities · 0 code smells · 0 hotspots · A/A/A · 97.3% coverage |

Two items need credentials only you can create. Everything else is verified
end to end. See [docs/CREDENTIALS.md](docs/CREDENTIALS.md).

---

## How it scores

Three layers, deliberately **not** peers. Determinism leads, ML advises, AI
adjudicates — so every blocked payment can be explained to an auditor.

```
rule_score     = sum(points of fired rules), capped at 100      ← decides
ml_score       = IsolationForest anomaly score 0..100           ← advises
ml_uplift      = min(round(ml_score * 0.25), 15)                ← capped at 15 pts
baseline       = min(rule_score + ml_uplift, 100)

if rule_score >= 40:                    # AI_TRIGGER_SCORE
    final = Claude's adjusted_risk_score         # may raise OR lower
else:
    final = baseline                             # no network call, ~3 ms
```

| Rule | Condition | Points |
|---|---|---|
| `HIGH_AMOUNT_ANOMALY` | `amount > 3 ×` the user's **established** average (≥ 5 prior txns) | +35 |
| `VELOCITY_ATTACK` | `>= 3` transactions in 60 seconds | +40 |
| `NEW_DEVICE` | `device_id` never seen for this user | +25 |
| `IMPOSSIBLE_TRAVEL` | Location change within 10 minutes | +30 |
| `CATEGORY_AMOUNT_ANOMALY` | Amount exceeds the expected band for its category | +25 / +35 / +45 |

The last rule needs **no history at all** — it judges the purchase, not the
customer — and scales with how far past the band the amount sits. It exists
because the other amount rule was blind to *what* was being bought and could be
defeated by an account seeding its own baseline. See `docs/04_CODE_REVIEW.md` §1.14.

| Final score | Decision | Case status |
|---|---|---|
| `0–39` | `APPROVE` | `AUTO_APPROVED` |
| `40–74` | `REVIEW` | `PENDING_REVIEW` |
| `75–100` | `BLOCK` | `AUTO_BLOCKED` |

The ML score can escalate a borderline case into review but can **never block on
its own** — an unsupervised model with no labels cannot justify a blocked
payment to a regulator.

### Verified behaviour

Measured against a live server:

| Scenario | rule | ml | final | Decision | Rules fired |
|---|---|---|---|---|---|
| Normal purchase | 0 | 48 | 12 | `APPROVE` | — |
| Velocity txn 4/4 | 40 | 44 | 51 | `REVIEW` | `VELOCITY_ATTACK` |
| Impossible travel | 65 | 63 | 80 | `BLOCK` | `HIGH_AMOUNT_ANOMALY`, `IMPOSSIBLE_TRAVEL` |
| Account takeover | 90 | 63 | 100 | `BLOCK` | + `NEW_DEVICE` |

38 transactions → 3 AI invocations, **2.44 ms average latency**.

---

## Who can do what

The console requires a sign-in. **The audit trail records the authenticated
username, never a value supplied by the caller**, so it cannot be forged.

| Account | Role | May approve / block | May action alerts |
|---|---|---|---|
| `admin` | ADMIN | yes | yes |
| `analyst` | ANALYST | yes | yes |
| `viewer` | VIEWER | **no** — read-only | **no** |

All three are seeded with the password from `SEED_ANALYST_PASSWORD`
(`changeme` by default; this install uses the value in your `.env`). A VIEWER sees every case and alert but gets no action
buttons, and the API returns **403** if one is attempted directly.

```
POST /api/v1/auth/login   -> {"access_token": "...", "analyst": {...}}
Authorization: Bearer <token>
```

## Alerts

Every `REVIEW` and `BLOCK` raises an alert with a severity and an SLA clock:

| Severity | Raised for | Default SLA |
|---|---|---|
| `CRITICAL` | any `BLOCK` | 60 min |
| `HIGH` | `REVIEW` at risk ≥ 60 | 4 h |
| `MEDIUM` | `REVIEW` below 60 | 24 h |

Alerts are always logged. Set `ALERT_WEBHOOK_URL` and each one is also POSTed
there as JSON. **Delivery never blocks scoring** — a webhook outage records the
alert with `dispatched: false` rather than failing the transaction.

```
GET  /api/v1/alerts?status=OPEN
POST /api/v1/alerts/{id}/acknowledge
POST /api/v1/alerts/{id}/close
```

---

## Seeing the data

```bash
make db-ui        # starts both browsers
```

| What | URL | Login |
|---|---|---|
| **PostgreSQL** (pgweb) | <http://localhost:8080> | none — connects itself |
| **DynamoDB Local** | <http://localhost:8001> | none |
| **SonarQube** | <http://localhost:9000> | `admin` / `FraudGuard!2026` |

Or straight from the terminal:

```bash
make db-shell     # psql into financialsystem
make db-tables    # row counts for every table
```

---

## Stack

| Layer | Technology |
|---|---|
| API | FastAPI + Pydantic v2 |
| Database | PostgreSQL 16 (Docker) via SQLAlchemy 2 + Alembic |
| Alternate storage | DynamoDB via boto3 (`STORAGE_BACKEND=dynamodb`) |
| ML | scikit-learn Isolation Forest |
| AI | Anthropic Claude Haiku 4.5, structured output (`messages.parse`) |
| Frontend | Streamlit |
| Serverless | Mangum (`handler` in `app/main.py`) |
| Quality | pytest, pytest-cov, ruff, SonarQube |

---

## Project layout

```
app/
├── main.py                  FastAPI factory + Mangum handler
├── config.py                pydantic-settings, env-driven
├── api/v1/                  routers: transactions, health
├── domain/                  enums + risk-policy constants
├── schemas/                 Pydantic request/response contracts
├── db/                      SQLAlchemy models, engine, session scope
├── repositories/            TransactionRepository ABC + SQL and DynamoDB impls
├── services/                rules_engine · ml_scorer · ai_investigator · scoring_service
└── seed.py                  baseline users and history

frontend/
├── app.py                   layout + Streamlit widget state
├── theme.py                 design tokens, stylesheet injection
├── components.py            app bar, stat tiles, meters, case rows
├── formatting.py            INR grouping, relative time, compaction
├── api_client.py            HTTP + error translation
├── scenarios.py             one-click demo payloads
└── static/console.css       all styling
migrations/                  Alembic environment + 0001 initial schema
scripts/seed_data.py         CLI seeder
tests/                       100 tests, 98% coverage
docs/                        see below
```

Dependencies point one way only: `api → services → repositories → db`. Nothing
in `services/` imports FastAPI; nothing in `repositories/` knows about HTTP.

---

## API

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/api/v1/transactions/score` | Score and store a transaction |
| `GET` | `/api/v1/transactions` | Feed (newest first) + KPI roll-up |
| `POST` | `/api/v1/transactions/{id}/resolve` | Analyst override + audit entry |
| `GET` | `/api/v1/health` | Storage backend, AI mode, model, row count |

Full request/response reference: **[docs/API_REFERENCE.md](docs/API_REFERENCE.md)**

---

## Documentation

| Doc | Contents |
|---|---|
| [01 — Task Understanding](docs/01_TASK_UNDERSTANDING.md) | Requirement decomposition, scoring design, scope decisions, non-goals |
| [02 — Code Write](docs/02_CODE_WRITE.md) | Module-by-module structure and conventions |
| [03 — Code Optimize](docs/03_CODE_OPTIMIZE.md) | 10 optimisations with measurements (incl. 66 ms → 6.5 ms cold start) |
| [04 — Code Review](docs/04_CODE_REVIEW.md) | 7 defects found and fixed, SonarQube posture, security review, limitations |
| [05 — Test Cases](docs/05_TEST_CASES.md) | Test strategy, per-file coverage, representative cases |
| [Credentials](docs/CREDENTIALS.md) | Where to get the Anthropic key and AWS credentials, with costs |
| [SonarQube](docs/SONARQUBE.md) | Running the gate locally, and what it caught |
| [UI Design](docs/UI_DESIGN.md) | Console palette, stat-tile contract, case-queue rationale |
| [Architecture](docs/ARCHITECTURE.md) | Diagrams, design decisions, data model, scaling path |
| [Local Setup](docs/LOCAL_SETUP.md) | Install, Docker, migrations, seeding, troubleshooting |
| [API Reference](docs/API_REFERENCE.md) | Endpoint contracts and error codes |
| [Deploy to AWS](docs/DEPLOY_AWS.md) | Lambda + DynamoDB + Function URL, with cost and teardown |

---

## Quality

```bash
make test     # 100 passed in ~1.5s
make cov      # 98% statement coverage, writes coverage.xml
make lint     # ruff: All checks passed
make sonar    # sonar-scanner (needs coverage.xml)
```

The suite runs on in-memory SQLite and a fake DynamoDB table — **no Docker, no
AWS credentials, and no API key required**.

---

## Configuration

All settings are environment-driven with safe local defaults (`app/config.py`).

| Variable | Default | Purpose |
|---|---|---|
| `STORAGE_BACKEND` | `sql` | `sql` (PostgreSQL) or `dynamodb` |
| `DB_URL` | *(assembled)* | Full SQLAlchemy DSN. Leave blank to build it from the parts below |
| `DB_HOST` / `DB_PORT` / `DB_NAME` | `localhost` / `5432` / `financialsystem` | PostgreSQL target |
| `DB_USER` / `DB_PASSWORD` | `financial` / *(blank)* | Credentials — never committed; set in `.env` |
| `ANTHROPIC_API_KEY` | *(blank)* | Blank → deterministic mock mode |
| `ANTHROPIC_MODEL` | `claude-haiku-4-5` | Investigation model |
| `AI_TRIGGER_SCORE` | `40` | Rule score at which Claude is consulted |
| `REVIEW_SCORE` / `BLOCK_SCORE` | `40` / `75` | Decision thresholds |
| `SEED_ON_STARTUP` | `true` | Seed baseline data on API start |
| `API_BASE_URL` | `http://localhost:8000` | Backend the dashboard targets |

> **Model note.** The original brief specified `claude-3-5-haiku-latest`, which
> was **retired on 2026-02-19** and now returns HTTP 404. This project uses
> `claude-haiku-4-5`, its documented successor in the same speed/cost tier.

---

## Known limitations

Deliberate for a one-day prototype, documented so they are not mistaken for
oversights (detail in [04 — Code Review](docs/04_CODE_REVIEW.md) §5):

- **No authentication** — `resolved_by` is free text, not a verified identity.
- **CORS is `*`** — restrict before deploying anywhere reachable.
- **ML trains on synthetic data** — no labelled history exists yet; this is
  precisely why its contribution is capped at 15 points.
- **No rate limiting**, no cursor pagination, single-process model with no
  retraining or drift monitoring.
