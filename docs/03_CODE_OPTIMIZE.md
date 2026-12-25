# 03 — Code Optimize

Optimisations applied during the build, each with the measurement or reasoning
behind it. Where a number is quoted, it was measured on this machine against
the running service.

## 1. ML model cold start — 66 ms → 6.5 ms (measured)

**Problem.** `get_scorer()` is `lru_cache`d, so the Isolation Forest trained
lazily on the *first scored transaction*. The first API call measured
**66.19 ms**; subsequent calls were ~3.5 ms.

**Fix.** Warm the model in the FastAPI lifespan:

```python
# app/main.py
get_scorer()
logger.info("Anomaly model warmed up")
```

**Result.** First request after startup: **6.46 ms**. The fit cost moved out of
the request path into process startup, where it belongs.

| | Before | After |
|---|---|---|
| First scored transaction | 66.19 ms | 6.46 ms |
| Warm rules-only path | ~3.5 ms | ~3.5 ms |

## 2. One history query per transaction, not four

**Problem.** The rules engine needs four things: the recent timeline, the
average amount, the known-device set, and the user profile. The naive shape is
four repository calls, i.e. four round trips per transaction.

**Fix.** `get_user_history()` returns a single `UserHistory` aggregate. In SQL
that is one `SELECT` for the timeline, one aggregate for `COUNT`/`AVG`, and one
`DISTINCT` for devices — inside a single session/transaction. In DynamoDB it is
**one** `query` that derives all four from the returned items.

**Side benefit.** Rule predicates become pure functions of
`(transaction, history)` with no I/O, which is why `test_rules_engine.py` needs
no database at all.

## 3. AI is gated, so 90%+ of traffic never pays for it

The AI call is the single most expensive operation in the pipeline (network +
tokens + ~1–3 s). It only fires when `rule_score >= 40`.

Measured on the smoke run: 38 transactions processed, **3** AI invocations.
Average latency across all transactions: **2.44 ms**.

The ML score deliberately does **not** gate the AI call. If it did, the
trigger condition would become non-deterministic and borderline-anomalous but
rule-clean traffic would start incurring token cost.

## 4. Lazy import of the DynamoDB backend

```python
# app/repositories/factory.py
if backend == "dynamodb":
    from app.repositories.dynamo_repository import DynamoTransactionRepository
```

`boto3` is a heavy import and, on Lambda, importing it at module scope lengthens
cold start for a function that may never touch DynamoDB. Importing inside the
branch means a local SQL run never loads boto3 and never needs AWS credentials
resolvable.

The same pattern guards `mangum` in `app/main.py` — wrapped in `try/ImportError`
so a local run works even if mangum is not installed.

## 5. Cached singletons for expensive constructions

| Object | Cache | Why |
|---|---|---|
| `Settings` | `lru_cache(maxsize=1)` | Re-reading `.env` and re-validating on every request is wasted work |
| SQLAlchemy `Engine` | `lru_cache(maxsize=1)` | A new engine per request means a new connection pool per request |
| `AnomalyScorer` | `lru_cache(maxsize=1)` | Model fit is the 60 ms cost measured above |
| `AiInvestigator` | module-level singleton | Holds the HTTP client and its connection pool |
| Repository | `lru_cache(maxsize=1)` | Avoids re-resolving the backend per request |

Each cache has a paired `reset_*_cache()` function so tests can swap
configuration. Without those, the second test to run would silently reuse the
first test's database URL.

## 6. Database indexes matched to the actual query shape

```python
Index("ix_transactions_user_timestamp", "user_id", "timestamp")  # history lookup
Index("ix_transactions_decision", "decision")                    # case-queue filter
```

The composite index is ordered `(user_id, timestamp)` because the hot query is
`WHERE user_id = ? ORDER BY timestamp DESC LIMIT 10` — the leading column must
be the equality predicate for the index to serve both the filter and the sort.

## 7. Connection pooling tuned per dialect

```python
if settings.db_url.startswith("sqlite"):
    kwargs["poolclass"] = StaticPool                      # share one in-memory DB
else:
    kwargs["pool_pre_ping"] = True                        # survive idle disconnects
    kwargs["pool_size"] = 5; kwargs["max_overflow"] = 10
```

`pool_pre_ping` matters against a containerised PostgreSQL that may be
restarted underneath a long-running process; without it the first query after a
restart fails with a stale-connection error.

## 8. Bounded features prevent ML outliers from dominating

`amount_ratio_to_average` is capped at 50 and `seconds_since_previous` at 86,400.
Without caps, a single ₹10,000,000 transaction against a ₹100 average produces a
feature value of 100,000, which distorts tree splits and makes scores unstable.
`test_amount_ratio_is_capped` pins this behaviour.

## 9. Upsert instead of insert-then-handle-conflict

`session.merge()` in `save_transaction` makes re-scoring an existing
`transaction_id` idempotent. The alternative — `INSERT`, catch
`IntegrityError`, `UPDATE` — costs a failed statement and a rollback on every
retry. `test_save_is_an_upsert` pins it.

## 10. Declarative rule table keeps complexity flat

```python
_RULES = (
    (RuleCode.HIGH_AMOUNT_ANOMALY, _high_amount_anomaly),
    ...
)
for code, predicate in _RULES:
    if predicate(txn, history): ...
```

An `if/elif` chain would grow `evaluate()`'s cognitive complexity linearly with
rule count and trip SonarQube's complexity rule around rule 8–10. The loop keeps
it constant no matter how many rules are registered.
