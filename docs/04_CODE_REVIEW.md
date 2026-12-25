# 04 — Code Review

Self-review of the delivered code: the defects found and fixed during the build,
the SonarQube posture, and the issues knowingly left open.

## 1. Defects found and fixed

### 1.1 (High) DynamoDB sort-key mismatch created orphan rows

**Found by:** `tests/test_dynamo_repository.py::test_resolve_updates_status`
failing during the build.

**Defect.** `save_transaction` wrote the sort key via
`record.model_dump(mode="json")`, which Pydantic renders as `2026-12-25T12:00:00Z`.
`resolve_transaction` built its update key with `record.timestamp.isoformat()`,
which renders `2026-12-25T12:00:00+00:00`.

```
write  key: "2026-12-25T12:00:00Z"
update key: "2026-12-25T12:00:00+00:00"   # different item!
```

**Impact.** DynamoDB's `update_item` is an upsert. A non-matching key does not
error — it **silently inserts a new item**. Every analyst override against the
DynamoDB backend would have created an orphan row while leaving the original
transaction unresolved, and the case would have reappeared in the queue.

**Fix.** A single canonical `_sort_key()` used by both paths, plus a
`ConditionExpression=Attr("user_id").exists()` guard so a future key drift fails
loudly instead of inserting:

```python
def _sort_key(value: datetime) -> str:
    moment = value if value.tzinfo else value.replace(tzinfo=UTC)
    return moment.astimezone(UTC).isoformat()
```

**Regression tests.** `test_resolve_does_not_create_a_duplicate_row` and
`test_sort_key_is_stable_across_equivalent_timestamps`.

**Lesson recorded:** the same value serialised by two different libraries is not
the same string. Any field used as a key needs exactly one formatter.

### 1.2 (Medium) Retired model ID would have 404'd on every AI call

The brief specified `claude-3-5-haiku-latest`, retired 2026-02-19. Every live
AI call would have failed with HTTP 404 and silently fallen back to mock mode —
the dashboard would have looked fine while no AI was running. Replaced with
`claude-haiku-4-5` (documented successor, same tier), configurable via
`ANTHROPIC_MODEL`.

### 1.3 (Medium) ML model fit inside the request path

The first scored transaction measured 66 ms. See `03_CODE_OPTIMIZE.md` §1.
Fixed by warming the model in lifespan → 6.5 ms.

### 1.4 (Low) Timezone comparison would raise on naive input

The API accepts an optional `timestamp`. A client sending
`"2026-12-25T12:00:00"` (no offset) produces a naive datetime, and comparing it
to a stored aware datetime raises
`TypeError: can't subtract offset-naive and offset-aware datetimes` inside the
rules engine — a 500, not a 422. Fixed with a `field_validator` that coerces
naive input to UTC. Pinned by `test_naive_timestamp_is_treated_as_utc`.

### 1.5 (Low) Analysts could forge machine decisions

`ResolveRequest.decision` initially accepted any `CaseStatus`, so an analyst
could set `AUTO_BLOCKED` and make a manual action indistinguishable from an
automated one in the audit trail. Now rejected at the schema boundary (422).

### 1.6 (Low) Redundant `int(round(...))` casts

`round()` on a float already returns `int`. Flagged by `ruff` RUF046; removed in
two places.

### 1.7 (Trivial) Malformed icon literal in the demo scenarios

A corrupted ternary (`icon=":material/警:" if False else ...`) survived into
`frontend/scenarios.py`. Replaced with plain emoji.

### 1.8 (High) Lambda crashed on cold start — eager SQLAlchemy import

**Found by:** verifying the deployment package inside `public.ecr.aws/lambda/python:3.12`.

`app/repositories/factory.py` imported `SqlTransactionRepository` at module
level while importing the DynamoDB one lazily. The Lambda package ships boto3
but **not** SQLAlchemy, so every cold start died with:

```
File "app/repositories/factory.py", line 10, in <module>
    from app.repositories.sql_repository import SqlTransactionRepository
ModuleNotFoundError: No module named 'sqlalchemy'
```

The asymmetry was invisible locally because the dev environment has both
libraries installed. **Fix:** both imports are now lazy and symmetric, with the
reason documented in the docstring. Pinned by
`test_factory_does_not_import_sqlalchemy_eagerly`, which parses the module's
AST and asserts neither backend appears at module level.

### 1.9 (High) "Graceful ML degradation" was documented but not true

`docs/DEPLOY_AWS.md` claimed a slim package would work because
"`ml_scorer.score_transaction()` catches the resulting failure and returns 0".
It does not: the `try/except` wrapped the *scoring call*, while `numpy` and
`sklearn` were imported at **module scope**. A package without them failed at
import, long before any exception handler ran.

**Fix:** the scientific stack is now a genuine optional dependency — guarded
import, `ML_AVAILABLE` flag, `get_scorer()` returning `None`, and
`extract_features` using `math.log1p` instead of `np.log1p`. The health endpoint
reports `ml_enabled` so the active mode is visible rather than assumed. Three
tests pin it, including one that asserts `extract_features` contains no `np.`.

### 1.10 (Medium) Package pruning broke the runtime twice

Two over-aggressive pruning rules, both caught by the runtime import check:

| Pruned | Why it broke |
|---|---|
| `**/testing/` directories | `numpy.testing` is a public API that `numpy.__getattr__` imports; deleting it broke `scipy` |
| `**/*.dist-info/` | `importlib.metadata` reads it at import time (the `anthropic` SDK resolves its own version) → `PackageNotFoundError: httpx2` |

**Fix:** pruning now skips `numpy`/`scipy`/`sklearn` test directories entirely
and preserves all `.dist-info` (a few KB, and load-bearing).

### 1.11 (Medium) The two storage backends disagreed on `count()`

**Found by:** running the API against DynamoDB Local and comparing health output.

`DynamoTransactionRepository.count()` used `scan(Select="COUNT")`, which counts
the per-user `PROFILE` rows that share the table. With 30 seeded transactions
across 3 users, the DynamoDB backend reported **33** where the SQL backend
reported **30**. **Fix:** a `FilterExpression` excluding the profile sort key.
Pinned by `test_count_excludes_user_profile_rows`.

### 1.12 (Blocker, SonarQube S6698) Hardcoded database password

`app/config.py` carried
`"postgresql+psycopg://financial:financial@localhost:5432/financialsystem"` as a
default — a credential literal in source control. **Fix:** the DSN is assembled
at runtime from discrete settings (`db_user`, `db_password`, …) with
`quote_plus` encoding, and `db_password` defaults to empty. Five tests pin it,
including one that greps the module for a reintroduced literal.

### 1.13 (Major, SonarQube S5863) Self-comparing assertions

Two tests compared identical expressions — an obscure NaN idiom
(`value == value`) and a determinism check calling the same function twice.
Both rewritten to say what they mean (`math.isnan`/`math.isinf`; two named
results), which satisfies the rule and reads better.

### 1.14 (High) Category blindness and baseline poisoning

**Found by:** a user submitting ₹20,000 of *fruit* on a five-minute-old account
and asking why the console showed `LOW · 10`.

Two independent defects, both in the amount logic:

**Category blindness.** `category` was stored, displayed, and sent to Claude in
the prompt — but **never read by any rule or ML feature**. Verified:

```
rules_engine.py   -> category: NEVER referenced
ml_scorer.py      -> category: NEVER referenced
ML features       -> log_amount, amount_ratio_to_average, hour_of_day,
                     is_new_device, is_location_change, seconds_since_previous
```

To the engine, ₹20,000 of fruit and ₹20,000 of electronics were identical.
Every rule measured the customer against *their own past*, never the purchase
against what it is.

**Baseline poisoning.** `HIGH_AMOUNT_ANOMALY` compared against the customer's
average with **as little as one** prior transaction. The account in question had
four — ₹8,000, ₹10,500, ₹13,500, ₹10,000 — so the threshold was 3 × ₹10,500 =
₹31,500 and ₹20,000 sailed under it. Each transaction raises the bar for the
next, which is precisely how a mule account is seeded before the real transfer.

**Severity:** the two together meant a brand-new account could transact at any
amount, in any category, and score `LOW` provided it stayed under 3× a baseline
it had itself created.

**Fix:**
- `app/domain/categories.py` — expected spend bands per merchant category, with
  token-based keyword matching and **no opinion on unknown categories**.
- `CATEGORY_AMOUNT_ANOMALY` — a history-free rule that scales with the overage
  (25 / 35 / 45 points at 1×, 2× and 5× the band ceiling).
- `MIN_HISTORY_FOR_AVERAGE = 5` — a thin history is no longer trusted for the
  average-based rule; the category rule covers those accounts instead.

**Verified against the live system:**

| Transaction | Before | After |
|---|---|---|
| ₹20,000 Fruits, new account | `LOW · 10` APPROVE | **`49` REVIEW** |
| ₹10,000 Vegetable, new account | `LOW · 32` APPROVE | **`44` REVIEW** |
| ₹1,200 Fruits (normal) | APPROVE | APPROVE (unchanged) |
| All four demo scenarios | — | **byte-identical scores** |

**Regression tests:** 16 added across graduated scoring, the thin-history guard,
unknown-category silence, and a parametrised check that seeded baselines and
demo traffic do not start flagging.

**A related observation, not yet fixed.** In the same session the ₹10,000
transaction scored *higher* than the ₹20,000 one — solely because of a typo in
the device id (`device_mum_000001` vs `device_mum_00001`) tripping `NEW_DEVICE`.
Near-identical device identifiers should not read as a brand-new device.
Logged as a known limitation in §5; fuzzy device fingerprinting is out of scope
for a one-day build.

## 2. Quality gate status

| Check | Command | Result |
|---|---|---|
| Tests | `pytest` | **225 passed** |
| Coverage | `pytest --cov` | **97.4%** |
| Lint | `ruff check app frontend tests scripts` | **All checks passed** |
| **SonarQube** | `make sonar` | **Quality Gate PASSED** — 0 bugs, 0 vulnerabilities, 0 code smells, 0 hotspots, A/A/A |
| Migration | `alembic upgrade head` + `downgrade -1` | Applies and rolls back cleanly |
| PostgreSQL runtime | 4 scenarios + override + error paths | Verified against a live server |
| **DynamoDB runtime** | same suite vs DynamoDB Local | **Identical scores to PostgreSQL** |
| **Lambda package** | `./scripts/deploy_aws.sh --package` | **Handler loads in `public.ecr.aws/lambda/python:3.12`** |

Per-module coverage: every module is ≥95% except `app/db/session.py` (81%, the
uncovered lines are the PostgreSQL-only pool branch) and
`app/repositories/factory.py` (80%, the DynamoDB selection branch).

## 3. SonarQube posture

Addressed proactively rather than after a scan:

| Sonar rule | How it is satisfied |
|---|---|
| Cognitive complexity | Declarative `_RULES` table; no function exceeds ~10 branches |
| Duplicated string literals | Hoisted to module constants (`_NOT_FOUND`, `_USER_PROFILE_SORT_KEY`, …) |
| Magic numbers | All thresholds in `app/domain/constants.py` |
| Generic exception handling | Every handler names its exception types; one documented `# noqa: BLE001` on startup seeding, where a crash would be worse than a degraded start |
| Hardcoded credentials | None. Secrets come from env; `.env` is gitignored; `.env.example` ships blank |
| Missing type hints | 100% annotated, `from __future__ import annotations` throughout |
| Commented-out code | None |
| Unused imports/variables | Enforced by `ruff` F401/F841 |
| Deprecated API usage | `datetime.now(UTC)` not `utcnow()`; Pydantic v2 validators |
| TODO/FIXME markers | None |

`sonar-project.properties` sets `sonar.qualitygate.wait=true` so CI fails on gate
breach, and points coverage at `coverage.xml`.

## 4. Security review

| Area | Status |
|---|---|
| Secrets | Env-only. `.env` gitignored; no key in code, tests, or docs |
| SQL injection | No string-built SQL; SQLAlchemy Core expressions throughout |
| Input validation | Pydantic bounds every field; amount `gt=0, le=1e9`; ids `max_length=128` |
| Error leakage | Handlers log internally and return a generic 404/422; no stack traces to clients |
| **CORS** | **`allow_origins=["*"]`** — acceptable for a local prototype, must be restricted before any real deployment (see §5) |
| **AuthN/AuthZ** | **Absent.** `resolved_by` is unvalidated free text, not an identity (see §5) |
| Prompt injection | Merchant/location strings reach the AI prompt. Impact is bounded: the reply is schema-validated to `AiVerdict`, and the score is clamped to 0–100, so a hostile string cannot do more than mislead one risk score |

## 5. Known limitations — deliberate, not overlooked

1. **No authentication.** Any caller can resolve any case. A real deployment
   needs OIDC/JWT plus a maker-checker split, and `resolved_by` must come from a
   verified token, not the request body.
2. **CORS is wide open.** Set an explicit origin allowlist before deploying.
3. **Synthetic ML training data.** `_synthetic_baseline()` generates a plausible
   retail-spend distribution because no labelled history exists. Once real
   volume accumulates, retrain on the `transactions` table. Until then, treat
   `ml_anomaly_score` as a weak signal — which is exactly why its contribution
   is capped at 15 points.
4. **`list_transactions` is capped, not paginated.** Fine at prototype volume;
   needs cursor pagination at scale.
5. **DynamoDB feed uses `Scan`.** Costly beyond a few thousand items; needs a
   GSI on `record_type + timestamp`.
6. **Single-process ML model.** No registry, versioning, retraining, or drift
   monitoring. Horizontally scaled replicas each train their own identical copy
   (deterministic via `random_state=42`, so they agree — but it is still N fits).
7. **No rate limiting** on the scoring endpoint.
8. **Device ids are matched exactly.** `device_mum_00001` and
   `device_mum_000001` read as two different devices, so a typo (or a
   deliberately perturbed identifier) fires `NEW_DEVICE`. Fuzzy
   fingerprinting would fix it — see §1.14.
9. **No peer-group baseline.** A thin-history account in an *unrecognised*
   category is covered by neither amount rule. Population percentiles per
   category would close that gap.
