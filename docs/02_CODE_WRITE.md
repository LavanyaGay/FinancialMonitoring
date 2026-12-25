# 02 — Code Write

How the code is organised and why each module exists.

## 1. Layering

Dependencies point in one direction only: `api → services → repositories → db`.
Nothing in `services/` imports FastAPI, and nothing in `repositories/` knows
about HTTP. That is what makes the scoring pipeline testable without a server
and swappable between PostgreSQL and DynamoDB.

```
                    HTTP
                     │
  app/api/v1/        ▼  routing, validation, status codes
  ┌──────────────────────────────────────────┐
  │ transactions.py · health.py · router.py  │
  └──────────────────┬───────────────────────┘
                     │  Depends()
  app/services/      ▼  business logic — no framework imports
  ┌──────────────────────────────────────────┐
  │ scoring_service.py   (orchestrator)      │
  │   ├── rules_engine.py    deterministic   │
  │   ├── ml_scorer.py       Isolation Forest│
  │   └── ai_investigator.py Claude          │
  └──────────────────┬───────────────────────┘
                     │  TransactionRepository (ABC)
  app/repositories/  ▼  storage abstraction
  ┌──────────────────────────────────────────┐
  │ sql_repository.py │ dynamo_repository.py │
  └──────────────────┬───────────────────────┘
                     ▼
            PostgreSQL        DynamoDB
```

## 2. File-by-file

### Configuration and cross-cutting

| File | Responsibility |
|---|---|
| `app/config.py` | `Settings` (pydantic-settings) with safe local defaults for every field. `get_settings()` is `lru_cache`d so the whole process shares one instance. `ai_enabled` decides live vs mock mode. |
| `app/logging_setup.py` | One stdout handler; quiets `botocore`, `urllib3`, `sqlalchemy.engine`. |
| `app/domain/enums.py` | `Decision`, `CaseStatus`, `RuleCode`, `FraudTypology` as `StrEnum` — JSON-serialisable and comparable to plain strings. |
| `app/domain/constants.py` | Rule points, thresholds, ML blend weights. **Risk policy is reviewable here without reading engine code.** |

### Contracts

`app/schemas/transaction.py` holds every Pydantic v2 model. Notable choices:

- `Score = Annotated[int, Field(ge=0, le=100)]` — the 0–100 invariant is declared
  once and reused on every score field, so it cannot drift between models.
- `TransactionRequest` coerces naive timestamps to UTC in a validator. Without
  this, comparing an inbound naive timestamp to a stored aware one raises
  `TypeError` deep inside the rules engine.
- `ResolveRequest` rejects automated statuses (`AUTO_APPROVED` etc.) at the
  schema boundary, so the API returns 422 rather than letting an analyst forge
  a machine decision.
- `TransactionRecord` extends `RiskAssessmentResponse` rather than duplicating
  its 12 fields.

### Persistence

| File | Responsibility |
|---|---|
| `app/db/models.py` | `users`, `transactions`, `audit_logs`. Generic `JSON`/`String` column types only — the same models run on PostgreSQL and SQLite. |
| `app/db/session.py` | Cached engine + `session_scope()` context manager (commit on success, rollback on exception, always close). `StaticPool` for in-memory SQLite in tests. |
| `migrations/` | Alembic. `env.py` reads the URL from `app.config`, so migrations and the app can never disagree. |

### Storage backends

`app/repositories/base.py` defines the `TransactionRepository` ABC plus three
dataclasses (`UserProfile`, `HistoryPoint`, `UserHistory`). `UserHistory` is the
key design decision: the rules engine needs the average amount, the device set,
and the recent timeline, and fetching all three in **one** repository call keeps
rule evaluation a pure function with no hidden I/O.

- `sql_repository.py` — SQLAlchemy. Uses `session.merge()` so re-scoring an
  existing `transaction_id` is an upsert rather than a primary-key violation.
- `dynamo_repository.py` — single-table design, PK `user_id` / SK `timestamp`,
  GSI on `transaction_id`. Converts `float ↔ Decimal` at the boundary so no
  `Decimal` ever escapes into application code.
- `factory.py` — imports the DynamoDB module **lazily**, so a local SQL run
  never needs AWS credentials present.

### Detection services

**`rules_engine.py`** — each rule is a module-level predicate
`(TransactionRequest, UserHistory) -> bool`, registered in a `_RULES` tuple.
Adding a fifth rule means writing one function and adding one row; `evaluate()`
never changes. This keeps its cyclomatic complexity flat as rules accumulate.

**`ml_scorer.py`** — six bounded features (`log_amount`, `amount_ratio`,
`hour_of_day`, `is_new_device`, `is_location_change`, `seconds_since_previous`),
`IsolationForest(n_estimators=120, contamination=0.05, random_state=42)`. Fixed
seed makes scores reproducible, which matters for a system that must justify
decisions. `score_transaction()` catches model errors and returns 0 — a broken
ML layer degrades to rules-only scoring rather than failing the payment.

**`ai_investigator.py`** — the only module that touches the network.
- Live mode uses `client.messages.parse(..., output_format=AiVerdict)`, so the
  model's reply is schema-validated before it can affect a decision.
- `anthropic.RateLimitError`, `APIStatusError` and `APIConnectionError` are
  caught **separately** and all degrade to a deterministic rule-derived verdict.
- Mock mode (no API key) returns the same verdict shape, so the dashboard and
  tests behave identically with or without a key.
- Three outcome modes are reported — `claude`, `mock`, `fallback` — so you can
  tell a real AI verdict from a degraded one.

**`scoring_service.py`** — the orchestrator. Loads history once, runs rules, runs
ML, blends, conditionally calls the AI, maps score → decision → status,
persists, and returns. Also owns KPI aggregation.

### Entry points

- `app/main.py` — `create_app()` factory, CORS, lifespan that configures
  logging, **warms the ML model** (otherwise the first real request pays the
  ~60 ms model-fit cost), and seeds baseline data. Exports `handler = Mangum(app, lifespan="off")`.
- `frontend/app.py` — Streamlit, split into `api_client.py` (HTTP + error
  translation) and `scenarios.py` (demo payload builders) so the UI file is
  presentation only.
- `scripts/seed_data.py` — `python -m scripts.seed_data [--force]`.

## 3. Conventions applied throughout

- `from __future__ import annotations` in every module.
- Full type hints; `str | None` unions, no `Optional`.
- Docstrings on every module, class and public function.
- No bare `except:` — every handler names its exception types.
- No magic numbers in logic — all thresholds live in `app/domain/constants.py`.
- Repeated string literals hoisted to module constants (`_NOT_FOUND`,
  `_USER_PROFILE_SORT_KEY`, `_DEFAULT_NAME_PREFIX`) to satisfy SonarQube's
  duplicated-literal rule.
- `datetime.now(UTC)` everywhere; never the deprecated naive `utcnow()`.
