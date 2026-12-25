Act as a Senior Cloud & Fintech Staff Engineer. I am building a functional 1-day prototype of an **AI-Powered Financial Transaction Monitoring and Fraud Detection Product** designed to deploy on **AWS Serverless (100% Free Tier)**.

Build a complete, runnable application using this exact stack:
- **Backend:** FastAPI (Python) + `mangum` (AWS Lambda ASGI adapter) + Pydantic v2
- **Database:** Amazon DynamoDB via `boto3` (with an automatic in-memory dictionary fallback if `USE_LOCAL_DB=true` so I can test locally without AWS credentials first)
- **AI Layer:** Anthropic Python SDK (`claude-haiku-4-5`) using structured JSON output for fraud typology classification and analyst investigation summaries (with a mock fallback if `ANTHROPIC_API_KEY` is not set). Model id is configurable via `ANTHROPIC_MODEL`. **Do not revert to `claude-3-5-haiku-latest`** — that id was retired on 2026-02-19 and now returns HTTP 404.
- **Frontend:** Streamlit (`app.py`) configurable via an `API_BASE_URL` environment variable (pointing either to `http://localhost:8000` or my AWS Lambda Function URL)

### Project Structure
Create a clean 4-file project:
1. `requirements.txt` (`fastapi`, `uvicorn`, `mangum`, `boto3`, `anthropic`, `streamlit`, `requests`, `pydantic`)
2. `main.py` (FastAPI backend + `handler = Mangum(app)` entrypoint for AWS Lambda)
3. `app.py` (Streamlit frontend dashboard)
4. `DEPLOY_AWS.md` (Step-by-step guide to deploy on AWS Lambda + DynamoDB using only the AWS Free Tier)

---

### Detailed Requirements for `main.py` (FastAPI + AWS Lambda)

1. **Pydantic Models:**
   - `TransactionRequest`: `transaction_id` (str), `user_id` (str), `amount` (float), `currency` (str, default "INR"), `merchant` (str), `category` (str), `location` (str), `device_id` (str), `timestamp` (str, ISO format).
   - `RiskAssessmentResponse`: `transaction_id` (str), `rule_score` (int, 0-100), `final_risk_score` (int, 0-100), `decision` (Literal["APPROVE", "REVIEW", "BLOCK"]), `triggered_rules` (list[str]), `fraud_typology` (str), `analyst_summary` (str), `processing_time_ms` (float).

2. **Storage Layer (DynamoDB + Local Fallback):**
   - If `USE_LOCAL_DB=true`, store transactions in memory and seed 2 baseline Indian user profiles (`user_101`, `user_102`) with past transactions in Mumbai and Bengaluru.
   - If `USE_LOCAL_DB=false`, connect to a DynamoDB table named `FraudTransactions` (Partition Key: `user_id`, Sort Key: `timestamp`) using `boto3`. Include a helper function to query a user's last 10 transactions.

3. **Real-Time Deterministic Rules Engine:**
   Evaluate every incoming transaction against 4 rules:
   - **High Amount Anomaly:** Amount > 3x the user's historical average (+35 points).
   - **Velocity Attack:** User has >= 3 transactions in the last 60 seconds (+40 points).
   - **New Device ID:** `device_id` has never been seen for this `user_id` (+25 points).
   - **Impossible Travel:** `location` differs from the user's last transaction within the past 10 minutes (+30 points).
   Cap `rule_score` at 100.

4. **AI Investigation Agent (Triggered when `rule_score >= 40`):**
   - Send the transaction, triggered rules, and the user's recent history to Claude (`claude-haiku-4-5`).
   - Return structured JSON: `adjusted_risk_score` (0-100), `fraud_typology` (e.g., "Account Takeover", "Velocity Attack", "Mule Transfer", "Legitimate Outlier"), and `analyst_summary` (2 concise sentences).
   - If `rule_score < 40`, skip the AI call to keep latency low and set `decision = "APPROVE"`.
   - Thresholds: `< 40` = `APPROVE`, `40–74` = `REVIEW`, `>= 75` = `BLOCK`.

5. **Endpoints & Lambda Handler:**
   - `POST /api/v1/transactions/score`
   - `GET /api/v1/transactions`
   - `POST /api/v1/transactions/{transaction_id}/resolve`
   - At the bottom of `main.py`, expose `handler = Mangum(app, lifespan="off")` for AWS Lambda.

---

### Detailed Requirements for `app.py` (Streamlit Dashboard)
- Sidebar input to paste the `API_BASE_URL` (defaults to `http://localhost:8000`, so I can switch to my AWS Lambda Function URL live during a demo).
- **Tab 1: Live Simulator & KPIs** with 1-click test buttons (*Normal Purchase*, *Account Takeover*, *Velocity Attack*), custom transaction form, and live risk result card.
- **Tab 2: Compliance Analyst Queue** showing color-coded transactions, AI summaries, and **Approve / Block** override buttons.

---

### Detailed Requirements for `DEPLOY_AWS.md`
Write exact, beginner-friendly instructions (using AWS Console + CLI) to:
1. Create the free-tier `FraudTransactions` DynamoDB table (On-Demand or Provisioned within 25 RCU/WCU free tier).
2. Package `main.py` and dependencies into a `.zip` file for AWS Lambda (Python 3.11/3.12).
3. Attach the `AmazonDynamoDBFullAccess` IAM role, set `ANTHROPIC_API_KEY` and `USE_LOCAL_DB=false` in Lambda Environment Variables, and enable a public **Lambda Function URL** with CORS enabled (explicitly avoiding API Gateway to stay 100% free).
4. Deploy `app.py` for free on **Streamlit Community Cloud**.
