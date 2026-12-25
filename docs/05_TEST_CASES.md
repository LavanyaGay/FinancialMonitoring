# 05 — Test Cases

**163 tests, 98% statement coverage, 0 lint findings.**

```bash
pytest                                                   # 163 passed
pytest --cov=app --cov-report=term-missing               # 98%
ruff check app frontend tests scripts                    # All checks passed
```

The suite runs on **in-memory SQLite** and a **fake DynamoDB table**, so it needs
no Docker container, no AWS credentials, and no Anthropic API key. Full run time
is under 2 seconds.

## 1. Strategy

| Layer | Approach | Why |
|---|---|---|
| Rules engine | Pure unit tests, hand-built `UserHistory` | Rules are pure functions; no DB needed |
| ML scorer | Property-style tests (bounds, determinism, monotonicity) | Exact scores are an implementation detail; invariants are the contract |
| AI investigator | `monkeypatch` on `client.messages.parse` | Never call the real API in tests |
| Repositories | Real SQLite / fake DynamoDB table | Exercises actual SQL and actual key handling |
| API | `TestClient` with lifespan | Covers routing, validation, status codes end to end |
| Schemas | Parametrised validation tests | Pins the 422 boundary |

**Isolation.** An autouse fixture clears every cache (settings, engine,
repository, investigator) and recreates the schema before each test. Without
that, the second test to run would silently reuse the first test's engine.

## 2. Coverage by file

| File | Tests | Focus |
|---|---|---|
| `test_rules_engine.py` | 13 | Each rule's fire/no-fire boundary, score cap, attribution |
| `test_ml_scorer.py` | 7 | Feature vector, bounds, determinism, graceful degradation |
| `test_ai_investigator.py` | 7 | Mock mode, live parse, every API failure mode, prompt content |
| `test_scoring_service.py` | 9 | Pipeline orchestration, AI gating, decision mapping, KPIs |
| `test_sql_repository.py` | 12 | Round-trip, aggregation, ordering, upsert, audit log |
| `test_dynamo_repository.py` | 17 | Decimal conversion, sort keys, the §1.1 regression |
| `test_api.py` | 12 | All three endpoints, validation errors, 404s, scenario E2E |
| `test_schemas_and_seed.py` | 11 | Validators, resolve guard, seed idempotency |
| `test_frontend_formatting.py` | 18 | INR grouping, relative time, compaction, truncation |
| `test_frontend_components.py` | 26 | Risk bands, status triples, HTML escaping, sparklines |
| `test_frontend_client_and_scenarios.py` | 31 | URL shaping, error translation, scenario payload validity |

The frontend tests are not cosmetic. Three of them pin contracts that would
otherwise drift silently:

- **Risk bands must match the backend thresholds.** `test_band_boundaries_match_the_decision_thresholds`
  asserts 0/39/40/75 map to the same bands the engine uses, so the console can
  never imply a verdict the engine did not reach.
- **Rendered merchant text must be escaped.** `test_merchant_text_is_escaped_in_rendered_markup`
  feeds `<img src=x onerror=alert(1)>` through a case row and asserts it comes
  out inert — merchant and location arrive from request payloads.
- **Scenario payloads must satisfy the API contract.** Each demo payload is
  constructed and then validated against `TransactionRequest`, so a malformed
  demo fails in CI rather than during a live walkthrough.

## 3. Representative cases

### Rules engine — boundaries, not just happy paths

| Test | Asserts |
|---|---|
| `test_high_amount_anomaly_fires_above_three_times_average` | 10,000 vs 2,500 avg → fires, +35 |
| `test_high_amount_anomaly_does_not_fire_at_exactly_three_times` | 7,500 vs 2,500 → **does not** fire (strictly greater) |
| `test_high_amount_anomaly_skipped_for_new_user` | No history → no flag even at ₹500,000 |
| `test_velocity_attack_fires_on_three_transactions_in_window` | 3 txns 10 s apart → fires |
| `test_velocity_attack_ignores_transactions_outside_window` | 5 txns 120 s apart → silent |
| `test_impossible_travel_ignores_case_differences` | "Mumbai" vs "mumbai" → not a location change |
| `test_impossible_travel_ignores_old_transactions` | Location change 1 h later → outside the 10-min window |
| `test_score_is_capped_at_one_hundred` | All four fire (35+40+25+30 = 130) → **100** |

The "exactly 3×" and case-insensitivity tests exist because both are off-by-one
style bugs that a happy-path suite would miss entirely.

### ML scorer — invariants rather than fixed values

```python
def test_outlier_scores_higher_than_baseline(now):
    baseline = score_transaction(make_request(now), make_history(now))
    outlier  = score_transaction(
        make_request(now, amount=950_000.0, device_id="device_new", location="Kyiv"),
        make_history(now, average=2500.0))
    assert outlier > baseline
```

Asserting `score == 73` would break on any library upgrade. Asserting
*monotonicity* encodes the actual requirement. Also pinned: score ∈ [0, 100],
determinism across repeated calls, and a capped amount ratio.

`test_score_degrades_to_zero_when_model_raises` injects a scorer that raises and
asserts the pipeline returns 0 rather than propagating — a broken ML layer must
not fail a payment.

### AI investigator — every failure mode

```python
@pytest.mark.parametrize("kind", ["connection", "rate_limit", "server_error"])
def test_api_errors_fall_back_without_raising(now, monkeypatch, kind):
    ...
    assert result.mode == "fallback"
    assert result.verdict.adjusted_risk_score == 70   # falls back to the rule score
```

Covered: mock mode (no key), live mode returning a parsed verdict, live mode
returning `parsed_output = None`, and the three SDK exception classes. In every
degraded case the pipeline still produces a valid `AiVerdict`.

The SDK's exception constructors require a real `httpx.Request`/`Response`;
`_api_error()` builds them properly rather than passing `None`.

### Scoring service — the gating contract

| Test | Asserts |
|---|---|
| `test_low_risk_transaction_approves_without_ai` | `investigator.calls == 0`, typology `Not Assessed` |
| `test_high_risk_transaction_invokes_ai_and_blocks` | AI called once, final 92 → `BLOCK` / `AUTO_BLOCKED` |
| `test_mid_range_ai_score_routes_to_review` | 55 → `REVIEW` / `PENDING_REVIEW` |
| `test_ai_can_downgrade_a_flagged_transaction` | `rule_score >= 40` but AI returns 12 → `APPROVE` |
| `test_scores_stay_within_bounds` | All three scores ∈ [0, 100] under extreme input |

`test_ai_can_downgrade_a_flagged_transaction` is the false-positive-reduction
requirement expressed as a test: rules fire, the AI judges the history explains
it, and the transaction is approved.

### Repositories

`test_resolve_updates_status_and_writes_audit_log` asserts the `audit_logs` row
records `previous_status`, `new_status` and `actor` — the compliance trail, not
just the mutation.

`test_resolve_does_not_create_a_duplicate_row` is the regression for the
sort-key defect in `04_CODE_REVIEW.md` §1.1:

```python
dynamo.save_transaction(make_record(now, transaction_id="case_dup"))
assert dynamo.count() == 1
dynamo.resolve_transaction("case_dup", "APPROVED", "alice", None)
assert dynamo.count() == 1                 # was 2 before the fix
```

### API

| Test | Expects |
|---|---|
| `test_score_endpoint_returns_full_assessment` | 201 + every documented field |
| `test_score_rejects_negative_amount` | 422 |
| `test_score_rejects_bad_currency` | 422 (`"RUPEES"` is not 3 chars) |
| `test_list_endpoint_validates_limit` | 422 on `limit=0` and `limit=5000` |
| `test_resolve_unknown_transaction_returns_404` | 404 |
| `test_resolve_rejects_non_manual_status` | 422 on `AUTO_APPROVED` |
| `test_account_takeover_scenario_escalates` | Builds a baseline, then asserts `rule_score >= 40`, `ai_invoked`, decision ∈ {REVIEW, BLOCK} |

## 4. Manual verification against a live server

Beyond the automated suite, the four demo scenarios were run against a running
uvicorn instance:

| Scenario | rule | ml | final | Decision | Rules fired |
|---|---|---|---|---|---|
| Normal purchase | 0 | 48 | 12 | `APPROVE` | — |
| Velocity txn 1–3 | 0 | 44–65 | 11–15 | `APPROVE` | — |
| Velocity txn 4 | 40 | 44 | 51 | `REVIEW` | `VELOCITY_ATTACK` |
| Impossible travel | 65 | 63 | 80 | `BLOCK` | `HIGH_AMOUNT_ANOMALY`, `IMPOSSIBLE_TRAVEL` |
| Account takeover | 90 | 63 | 100 | `BLOCK` | `HIGH_AMOUNT_ANOMALY`, `NEW_DEVICE`, `IMPOSSIBLE_TRAVEL` |

Also verified live: analyst override (`AUTO_BLOCKED → APPROVED`, audit row
written), 404 on unknown id, 422 on negative amount, KPI roll-up, and
`alembic upgrade head` producing all three tables.

Velocity firing only on the **fourth** transaction is correct: the rule requires
3 *prior* transactions inside the 60-second window.

## 5. Gaps worth naming

- No load/concurrency test. Two simultaneous scores for the same user can race
  on the history read; at prototype scale this only perturbs a score, but it
  should be tested before production.
- No test against real PostgreSQL in CI. SQLite covers the ORM but not
  PostgreSQL-specific behaviour; a `docker compose`-backed CI job would close this.
- No contract test against the live Anthropic API. The schema is pinned by
  `AiVerdict`, but a breaking SDK change would only surface at runtime.
- The Streamlit UI is compile-checked only — no browser-level test.


## Writing tests that satisfy SonarQube S5863

`python:S5863` flags an assertion whose two sides are the same expression. It
caught this suite three times, always for the same legitimate reason: testing
**non-determinism or determinism** means calling the same thing twice.

```python
# Flagged - and genuinely hard to read
assert hash_password("x") != hash_password("x")
assert score(txn, history) == score(txn, history)
assert avatar("user_101") == avatar("user_101")

# Correct: name both results, and say in the docstring why two calls exist
first_hash = hash_password("x")
second_hash = hash_password("x")
assert first_hash != second_hash
```

Naming the two results resolves the finding **and** reads better, so this is a
real improvement rather than a rule worked around. Write it this way first time.
