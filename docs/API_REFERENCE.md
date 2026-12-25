# API Reference

Base URL: `http://localhost:8000` · Interactive docs: `/docs` · OpenAPI: `/openapi.json`

All endpoints are unauthenticated in this prototype — see
`04_CODE_REVIEW.md` §5 before deploying anywhere reachable.

---

## `GET /api/v1/health`

```json
{
  "status": "ok",
  "storage_backend": "sql",
  "ai_mode": "mock",
  "model": "claude-haiku-4-5",
  "transactions_stored": 30
}
```

`ai_mode` is `live` when `ANTHROPIC_API_KEY` is set, otherwise `mock`.

---

## `POST /api/v1/transactions/score`

Scores and stores one transaction. **201 Created.**

### Request

| Field | Type | Required | Notes |
|---|---|---|---|
| `transaction_id` | string | yes | 1–128 chars, unique (re-sending upserts) |
| `user_id` | string | yes | 1–128 chars |
| `amount` | float | yes | `> 0`, `<= 1e9` |
| `currency` | string | no | exactly 3 chars, default `INR`, upper-cased |
| `merchant` | string | yes | 1–128 chars |
| `category` | string | yes | 1–128 chars |
| `location` | string | yes | 1–128 chars |
| `device_id` | string | yes | 1–128 chars |
| `timestamp` | datetime | no | ISO-8601; naive values are treated as UTC; defaults to now |

```bash
curl -X POST localhost:8000/api/v1/transactions/score \
  -H 'Content-Type: application/json' \
  -d '{
    "transaction_id": "txn_001",
    "user_id": "user_101",
    "amount": 185000,
    "merchant": "QuickWire Transfer",
    "category": "p2p_transfer",
    "location": "Kyiv",
    "device_id": "device_unknown"
  }'
```

### Response

```json
{
  "transaction_id": "txn_001",
  "user_id": "user_101",
  "rule_score": 90,
  "ml_anomaly_score": 63,
  "final_risk_score": 100,
  "decision": "BLOCK",
  "status": "AUTO_BLOCKED",
  "triggered_rules": ["HIGH_AMOUNT_ANOMALY", "NEW_DEVICE", "IMPOSSIBLE_TRAVEL"],
  "rule_details": [
    {"code": "HIGH_AMOUNT_ANOMALY", "description": "Amount exceeds 3x the user's historical average", "points": 35},
    {"code": "NEW_DEVICE", "description": "Device has never been seen for this user", "points": 25},
    {"code": "IMPOSSIBLE_TRAVEL", "description": "Location changed within the last 10 minutes", "points": 30}
  ],
  "fraud_typology": "Account Takeover",
  "analyst_summary": "Two sentences explaining the flag and the recommended action.",
  "ai_invoked": true,
  "processing_time_ms": 3.7
}
```

| Field | Meaning |
|---|---|
| `rule_score` | Deterministic rules only, 0–100 (capped) |
| `ml_anomaly_score` | Isolation Forest output, 0–100, **advisory** |
| `final_risk_score` | Score the decision is derived from |
| `decision` | `APPROVE` \| `REVIEW` \| `BLOCK` |
| `status` | `AUTO_APPROVED` \| `PENDING_REVIEW` \| `AUTO_BLOCKED` |
| `ai_invoked` | Whether Claude was consulted (`rule_score >= 40`) |
| `fraud_typology` | `Not Assessed` when `ai_invoked` is false |

### Errors

| Code | When |
|---|---|
| 422 | Validation failure (non-positive amount, blank id, 3-char currency violation) |

---

## `GET /api/v1/transactions`

Processed transactions newest-first, plus KPI roll-up.

| Query param | Default | Range |
|---|---|---|
| `limit` | 200 | 1–1000 (422 outside) |

```json
{
  "kpis": {
    "total_transactions": 38,
    "total_volume": 315180.0,
    "flagged_count": 1,
    "blocked_count": 2,
    "blocked_volume": 239000.0,
    "approved_count": 35,
    "avg_latency_ms": 2.444,
    "ai_invocations": 3
  },
  "transactions": [ /* TransactionRecord objects */ ]
}
```

Each `TransactionRecord` is the score response plus the original transaction
fields (`amount`, `merchant`, `location`, `device_id`, `timestamp`, …) and
`resolved_by` / `resolution_note` when an analyst has acted.

---

## `POST /api/v1/transactions/{transaction_id}/resolve`

Analyst override. Writes an `audit_logs` row recording actor and state change.

### Request

| Field | Type | Required | Notes |
|---|---|---|---|
| `decision` | string | yes | **`APPROVED` or `BLOCKED` only** |
| `resolved_by` | string | no | default `analyst`, 1–64 chars |
| `note` | string | no | up to 1000 chars |

```bash
curl -X POST localhost:8000/api/v1/transactions/txn_001/resolve \
  -H 'Content-Type: application/json' \
  -d '{"decision": "APPROVED", "resolved_by": "lavanya", "note": "customer confirmed travel"}'
```

Returns the updated `TransactionRecord` with `status: "APPROVED"`.

### Errors

| Code | When |
|---|---|
| 404 | `transaction_id` does not exist |
| 422 | `decision` is an automated status (`AUTO_APPROVED`, `PENDING_REVIEW`, `AUTO_BLOCKED`) |

Automated statuses are rejected so a manual action can never be disguised as a
machine decision in the audit trail.

---

## Scoring reference

### Rules

| Code | Condition | Points |
|---|---|---|
| `HIGH_AMOUNT_ANOMALY` | `amount > 3 × historical average` | +35 |
| `VELOCITY_ATTACK` | `>= 3` transactions in 60 s | +40 |
| `NEW_DEVICE` | `device_id` unseen for this user | +25 |
| `IMPOSSIBLE_TRAVEL` | Location change within 10 min | +30 |
| `ML_ANOMALY` | `ml_anomaly_score >= 70` (reported, uplift ≤ 15) | ≤ +15 |

`HIGH_AMOUNT_ANOMALY` and `NEW_DEVICE` are suppressed for users with no history.

### Decision thresholds

| `final_risk_score` | `decision` | `status` |
|---|---|---|
| `0–39` | `APPROVE` | `AUTO_APPROVED` |
| `40–74` | `REVIEW` | `PENDING_REVIEW` |
| `75–100` | `BLOCK` | `AUTO_BLOCKED` |

Configurable via `REVIEW_SCORE`, `BLOCK_SCORE`, `AI_TRIGGER_SCORE`.
