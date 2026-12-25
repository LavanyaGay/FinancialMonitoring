# Getting the credentials

Two external accounts are needed for the full stack. Neither can be created on
your behalf — both require your identity and billing details.

---

## 1. `ANTHROPIC_API_KEY` — powers the AI investigator

Without it the system still runs: the investigator returns deterministic,
rule-derived verdicts and the console shows **AI · Simulated**. With it, Claude
performs real Tier-2 investigations.

### Steps

1. Go to **<https://console.anthropic.com>** and sign in (or create an account).
2. **Billing → Add payment method**, then buy credits. The API is prepaid —
   a key without credits returns `400 credit balance too low`.
3. **API Keys → Create Key**. Name it something like `fraud-monitoring-local`.
4. **Copy it immediately** — the full key is shown exactly once. It starts
   with `sk-ant-api03-`.
5. Paste it into `.env`:

   ```ini
   ANTHROPIC_API_KEY=sk-ant-api03-...
   ```

6. Restart the backend — settings are cached per process:

   ```bash
   # stop the running uvicorn, then
   make api
   curl -s localhost:8000/api/v1/health   # expect "ai_mode": "live"
   ```

### What it will cost

The investigator runs on `claude-haiku-4-5` at **$1 / million input tokens** and
**$5 / million output tokens**, and is only called when `rule_score >= 40`.

A flagged transaction sends roughly 700 input tokens (transaction, triggered
rules, the user's last 5 transactions) and returns about 150 output tokens —
on the order of **$0.0015 per investigation**, so roughly 650 investigations
per dollar. In the measured local run, 38 transactions produced 3 AI calls.

A demo costs cents. Set a spend limit under **Billing → Limits** anyway.

### Security

- `.env` is gitignored — keep it that way.
- Never paste the key into a chat, a screenshot, a commit, or a ticket.
- Rotate it from the console if it is ever exposed; old keys can be revoked.
- On AWS, prefer Secrets Manager or SSM Parameter Store over a plain Lambda
  environment variable (readable by anyone with `lambda:GetFunctionConfiguration`).

---

## 2. AWS credentials — for the Lambda + DynamoDB deployment

### Steps

1. Create an account at **<https://aws.amazon.com>** (needs a payment card and
   phone verification; the free tier covers this project's usage).
2. Sign in to the **IAM** console and create a user:
   **Users → Create user** → name it `fraud-monitoring-deployer`.
3. Attach permissions. For a one-off demo, `PowerUserAccess` plus `IAMFullAccess`
   is enough (the deploy script creates a role). For anything longer-lived,
   scope it to Lambda, DynamoDB, IAM role creation, and CloudWatch Logs.
4. **Security credentials → Create access key → Command Line Interface (CLI)**.
   Copy both the **Access key ID** and the **Secret access key** — the secret is
   shown once.
5. Configure the CLI (already installed on this machine):

   ```bash
   aws configure
   # AWS Access Key ID     : AKIA...
   # AWS Secret Access Key : ...
   # Default region name   : ap-south-1
   # Default output format : json

   aws sts get-caller-identity    # confirms it works
   ```

6. Deploy:

   ```bash
   ANTHROPIC_API_KEY=sk-ant-api03-... ./scripts/deploy_aws.sh
   ```

### Cost and safety

- DynamoDB on-demand and Lambda both sit inside the always-free tier at this
  volume. **Anthropic usage is billed separately and is not covered by AWS.**
- Set a budget alert: **Billing → Budgets → Create budget** (a $5 monthly alert
  is enough to catch anything unexpected).
- The deploy creates a **public** Function URL (`--auth-type NONE`). Anyone with
  the URL can score transactions and spend your Anthropic credits. Use
  `--auth-type AWS_IAM` for anything beyond a short demo, and run
  `./scripts/teardown_aws.sh` when finished.
- Never commit AWS keys. `aws configure` stores them in `~/.aws/credentials`,
  outside this repository.
