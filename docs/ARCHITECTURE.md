# Architecture

## System view

```
┌─────────────────────┐         ┌──────────────────────────────────────────┐
│  Streamlit (8501)   │  HTTPS  │            FastAPI (8000)                │
│  frontend/app.py    │────────▶│            app/main.py                   │
│  · simulator + KPIs │  JSON   │                                          │
│  · case queue       │◀────────│  POST /api/v1/transactions/score         │
└─────────────────────┘         │  GET  /api/v1/transactions               │
                                │  POST /api/v1/transactions/{id}/resolve  │
                                │  GET  /api/v1/health                     │
                                └───────────────┬──────────────────────────┘
                                                │
                                   ScoringService (orchestrator)
                                                │
                    ┌───────────────────────────┼───────────────────────────┐
                    ▼                           ▼                           ▼
          ┌──────────────────┐       ┌──────────────────┐       ┌────────────────────┐
          │  Rules engine    │       │   ML scorer      │       │  AI investigator   │
          │  4 rules         │       │  IsolationForest │       │  Claude Haiku 4.5  │
          │  deterministic   │       │  advisory, ≤15pt │       │  only if rule ≥ 40 │
          │  ~1 ms           │       │  ~2 ms           │       │  ~1–3 s            │
          └──────────────────┘       └──────────────────┘       └────────────────────┘
                    │                           │                           │
                    └───────────────────────────┼───────────────────────────┘
                                                ▼
                                  TransactionRepository (ABC)
                                                │
                              ┌─────────────────┴─────────────────┐
                              ▼                                   ▼
                   ┌─────────────────────┐             ┌─────────────────────┐
                   │ PostgreSQL 16       │             │ DynamoDB            │
                   │ (Docker, local)     │             │ (AWS, serverless)   │
                   │ users               │             │ FraudTransactions   │
                   │ transactions        │             │ PK user_id          │
                   │ audit_logs          │             │ SK timestamp        │
                   └─────────────────────┘             └─────────────────────┘
```

## Request flow

```
POST /api/v1/transactions/score
  │
  ├─ Pydantic validates TransactionRequest (422 on bad input)
  ├─ repository.get_user_history(user_id, limit=10)     ← one call, all facts
  ├─ rules_engine.evaluate(txn, history)                → rule_score 0..100
  ├─ ml_scorer.score_transaction(txn, history)          → ml_score 0..100
  ├─ baseline = min(rule_score + min(ml*0.25, 15), 100)
  │
  ├─ if rule_score >= 40:
  │     ai_investigator.investigate(...)                → AiVerdict (validated)
  │     final = verdict.adjusted_risk_score             ← may raise OR lower
  │  else:
  │     final = baseline                                ← no network call
  │
  ├─ decision  = BLOCK if final>=75 else REVIEW if final>=40 else APPROVE
  ├─ repository.save_transaction(record)
  └─ 201 RiskAssessmentResponse
```

## Design decisions

### Why three layers instead of one model

| Layer | Strength | Weakness | Role |
|---|---|---|---|
| Rules | Explainable, instant, auditable | Rigid, high false positives | **Decides** |
| ML | Finds unknown patterns | Unexplainable, no labels | **Advises** (capped at 15 pts) |
| AI | Contextual judgement | Slow, costly, non-deterministic | **Adjudicates** flagged cases only |

A regulator can be shown exactly why a payment was blocked, because the
deterministic layer leads and the ML layer can never block on its own.

### Why the AI gate is on `rule_score`

Gating on the blended score would make "was the AI consulted?" depend on a
stochastic model. Gating on `rule_score` keeps it reproducible from
`(transaction, history)` alone — and keeps 90%+ of traffic off the token bill.
Measured: 38 transactions, 3 AI invocations, 2.44 ms average latency.

### Why `UserHistory` is one aggregate

The rules need four facts (timeline, average, device set, profile). Returning
them in one object makes every rule a pure function with no I/O, which is why
the rules engine is unit-testable without a database — and avoids four round
trips per transaction.

### Why two storage backends share one interface

`TransactionRepository` is an ABC with six methods. Switching backends is one
env var; neither the services nor the API change. The factory imports the
DynamoDB module lazily so a local SQL run never loads `boto3`.

## Data model

```
users                          transactions                      audit_logs
─────                          ────────────                      ──────────
user_id          PK ◀────┐     transaction_id    PK              id              PK
full_name                └──── user_id           FK              transaction_id
home_location                  amount, currency                  action
account_opened_at              merchant, category                actor
created_at                     location, device_id               previous_status
                               timestamp                         new_status
                               ─── risk assessment ───           note
                               rule_score                        created_at
                               ml_anomaly_score
                               final_risk_score
                               decision, status
                               triggered_rules   JSON
                               rule_details      JSON
                               ─── AI ───
                               fraud_typology
                               analyst_summary
                               ai_invoked
                               processing_time_ms
                               ─── resolution ───
                               resolved_by, resolution_note, resolved_at

Indexes: (user_id, timestamp) for history lookup · (decision) for the case queue
```

`audit_logs` is append-only: it records who changed what and from which state,
which is the compliance requirement behind "allow authorised users to review
and approve flagged cases".

## Technology choices

| Choice | Why | Alternative rejected |
|---|---|---|
| FastAPI | Pydantic v2 validation + free OpenAPI docs | Flask (manual validation) |
| SQLAlchemy 2 + Alembic | Typed ORM, versioned migrations, portable | Raw SQL (no migration story) |
| PostgreSQL 16 | Production-like, JSON columns, strong indexing | SQLite (not realistic for concurrency) |
| Isolation Forest | Unsupervised — works with zero labels | Supervised model (no labelled data exists) |
| Claude Haiku 4.5 | Fast + cheap, supports structured outputs | Opus tier (cost/latency unjustified per-transaction) |
| Streamlit | Dashboard in Python, no frontend build | React (days, not hours) |
| Mangum | Reuses the same ASGI app on Lambda | Separate Lambda handlers (duplicate logic) |

## Scaling path

| Volume | Change needed |
|---|---|
| ~100 TPS | Current design; add API replicas behind a load balancer |
| ~1,000 TPS | Move history lookups to Redis; async SQLAlchemy; batch AI calls |
| ~10,000 TPS | Kafka ingestion, stream processor for rules, model serving behind its own service |

Current bottlenecks, in order: the AI call (~1–3 s, already gated), the history
query (indexed, add a cache next), and ML inference (~2 ms, fine).
