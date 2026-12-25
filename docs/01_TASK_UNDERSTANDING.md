# 01 — Task Understanding

## 1. The problem in one paragraph

Payment providers process far more transactions than humans can review. Static
rule engines catch the obvious cases but generate enormous false-positive
volume, and they miss patterns that only make sense in context (a normal-looking
amount, from a new device, in a new city, minutes after a legitimate purchase).
The goal is a system that scores every transaction in real time, explains *why*
it scored that way, and routes only genuinely suspicious cases to a human.

## 2. What was asked for

> Develop an AI-powered financial transaction monitoring platform that analyses
> transaction patterns, detects suspicious activities, identifies potential
> fraud, calculates risk scores and generates alerts for investigation. The
> system should combine rule-based validation and machine-learning techniques to
> identify unusual transactions while allowing authorised users to review and
> approve flagged cases.

Decomposed into testable requirements:

| # | Requirement | Where it lives |
|---|---|---|
| R1 | Analyse transaction patterns against user history | `app/repositories/*` — `get_user_history` |
| R2 | Rule-based validation | `app/services/rules_engine.py` (4 rules) |
| R3 | Machine-learning detection of unusual transactions | `app/services/ml_scorer.py` (Isolation Forest) |
| R4 | Calculate risk scores | `app/services/scoring_service.py` (rule + ML + AI blend) |
| R5 | Identify potential fraud / typology | `app/services/ai_investigator.py` (Claude) |
| R6 | Generate alerts for investigation | `decision`/`status` → analyst case queue |
| R7 | Authorised users review and approve flagged cases | `POST /transactions/{id}/resolve` + audit log |

## 3. Explicit scope decisions

Two decisions were confirmed before building:

1. **Database: PostgreSQL 16 in Docker**, database name `financialsystem`.
   SQLAlchemy 2 ORM + Alembic migrations. The test suite runs the same models on
   in-memory SQLite, so CI needs no container.
2. **Deploy target: local *and* a working AWS Lambda path.** Both storage
   backends are implemented and selected by `STORAGE_BACKEND`; `app/main.py`
   exports a Mangum `handler`.

## 4. How risk is actually computed

The three layers are deliberately **not** peers. Determinism leads, ML advises,
AI adjudicates — so every blocked payment can be explained to a regulator.

```
rule_score      = sum(points of fired rules), capped at 100     <- deterministic
ml_score        = IsolationForest anomaly score, 0..100         <- advisory only
ml_uplift       = min(round(ml_score * 0.25), 15)               <- bounded
baseline_score  = min(rule_score + ml_uplift, 100)

if rule_score >= 40:                 # AI_TRIGGER_SCORE
    final_score = Claude's adjusted_risk_score   # may raise OR lower
else:
    final_score = baseline_score                 # no AI call, no latency
```

**Why the ML score cannot decide on its own.** An unsupervised model trained
without labels cannot justify a blocked payment. Capping its contribution at 15
points means it can escalate a borderline case into review, but can never
single-handedly block one. That keeps the system defensible under audit.

**Why the AI gate is on `rule_score`, not `baseline_score`.** It keeps the
trigger condition purely deterministic and auditable: given a transaction and a
history, whether the AI was consulted is reproducible without re-running the
model.

### Decision thresholds

| Final score | Decision | Case status |
|---|---|---|
| `< 40` | `APPROVE` | `AUTO_APPROVED` |
| `40–74` | `REVIEW` | `PENDING_REVIEW` |
| `>= 75` | `BLOCK` | `AUTO_BLOCKED` |

Analyst overrides write `APPROVED` / `BLOCKED` and append to `audit_logs`.

## 5. The four deterministic rules

| Rule | Condition | Points |
|---|---|---|
| `HIGH_AMOUNT_ANOMALY` | `amount > 3 × user's established average` (needs ≥ 5 prior txns) | +35 |
| `VELOCITY_ATTACK` | `>= 3` transactions in the last 60 seconds | +40 |
| `NEW_DEVICE` | `device_id` never seen for this `user_id` | +25 |
| `IMPOSSIBLE_TRAVEL` | `location` differs from the last transaction within 10 min | +30 |
| `CATEGORY_AMOUNT_ANOMALY` | `amount` exceeds the expected band for its merchant category | +25 / +35 / +45 |

`NEW_DEVICE` is suppressed for brand-new users (no device baseline), which
prevents every first-ever transaction being flagged.

### Why the two amount rules are separate

`HIGH_AMOUNT_ANOMALY` asks *"is this large for this customer?"* and
`CATEGORY_AMOUNT_ANOMALY` asks *"is this large for this kind of purchase?"*.
They are independent and can both fire.

The second exists because the first has two blind spots, both found by testing
₹20,000 of fruit on a five-minute-old account (`docs/04_CODE_REVIEW.md` §1.14):

1. **Category blindness.** Nothing in the engine knew what "Fruits" means, so
   ₹20,000 of fruit and ₹20,000 of electronics were the same event.
2. **Baseline poisoning.** With a handful of transactions, a customer's
   "average" is an artefact of their own first few payments. An account can
   walk its own baseline upward and make the real transaction look ordinary —
   a documented mule-account technique. `MIN_HISTORY_FOR_AVERAGE = 5` means a
   thin history is no longer trusted; the category rule covers those accounts.

**The category rule scales with the overage** (`CATEGORY_OVERAGE_TIERS`),
because an amount breach is continuous, not binary:

| Multiple of the band ceiling | Points | Reading |
|---|---|---|
| 1–2× | +25 | a hint; needs corroboration to escalate |
| 2–5× | +35 | as strong as the historical-average rule |
| ≥ 5× | +45 | escalates to `REVIEW` on its own |

Bands live in `app/domain/categories.py` and are deliberately generous — they
mark "unusual enough to look at", not "typical". **An unrecognised category
produces no signal rather than a guess.**

## 6. Model choice — a correction worth recording

The original brief specified `claude-3-5-haiku-latest`. **That model was retired
on 2026-02-19** and now returns HTTP 404. The system uses `claude-haiku-4-5`,
the documented replacement in the same speed/cost tier, configurable via
`ANTHROPIC_MODEL`. Claude is called with the SDK's structured-output helper
(`messages.parse`), so its reply is schema-validated against `AiVerdict` before
it can influence a decision.

## 7. Non-goals for a one-day build

Stated plainly so they are not mistaken for oversights:

- No authentication or RBAC — `resolved_by` is a free-text field, not an identity.
- The ML model trains on a **synthetic** baseline (no labelled production data exists).
- Single-process in-memory model; no model registry, retraining pipeline, or drift monitoring.
- `list_transactions` returns a capped feed rather than true pagination.
- The DynamoDB feed query uses a `Scan`; production would need a GSI on `record_type`.
