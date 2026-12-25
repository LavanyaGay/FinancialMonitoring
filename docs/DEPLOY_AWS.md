# Deploy to AWS (Free Tier)

Deploys the same codebase to AWS Lambda + DynamoDB using a **Lambda Function
URL** (no API Gateway, which keeps it inside the always-free tier), with the
dashboard on Streamlit Community Cloud.

> **Cost warning.** "Free tier" is not "free forever". DynamoDB On-Demand has an
> always-free allowance (25 GB storage, 25 WCU/RCU equivalent); Lambda's 1M
> requests + 400,000 GB-seconds per month is always-free. **Anthropic API usage
> is billed separately and is not covered by any AWS tier.** Set an AWS Budgets
> alert before you start.

## Prerequisites

```bash
aws --version          # AWS CLI v2
aws configure          # access key, secret, default region (e.g. ap-south-1)
aws sts get-caller-identity   # confirm you are who you think you are
```

Set your region once for this guide:

```bash
export AWS_REGION=ap-south-1
export AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
```

---

## Step 1 — Create the DynamoDB table

Single-table design: partition key `user_id`, sort key `timestamp`, plus a GSI
on `transaction_id` so `GET /transactions/{id}` is a query, not a scan.

```bash
aws dynamodb create-table \
  --table-name FraudTransactions \
  --attribute-definitions \
      AttributeName=user_id,AttributeType=S \
      AttributeName=timestamp,AttributeType=S \
      AttributeName=transaction_id,AttributeType=S \
  --key-schema \
      AttributeName=user_id,KeyType=HASH \
      AttributeName=timestamp,KeyType=RANGE \
  --global-secondary-indexes '[{
      "IndexName": "transaction_id-index",
      "KeySchema": [{"AttributeName":"transaction_id","KeyType":"HASH"}],
      "Projection": {"ProjectionType":"ALL"}
  }]' \
  --billing-mode PAY_PER_REQUEST \
  --region "$AWS_REGION"

aws dynamodb wait table-exists --table-name FraudTransactions --region "$AWS_REGION"
```

`PAY_PER_REQUEST` (On-Demand) is used because a demo's traffic is bursty and
unpredictable; provisioned capacity would need sizing you cannot predict.

**Console path:** DynamoDB → Tables → Create table → name `FraudTransactions`,
partition key `user_id` (String), sort key `timestamp` (String) → Customize
settings → On-demand → add the GSI under Secondary indexes.

---

## Step 2 — Create the IAM role

```bash
cat > /tmp/trust-policy.json <<'JSON'
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {"Service": "lambda.amazonaws.com"},
    "Action": "sts:AssumeRole"
  }]
}
JSON

aws iam create-role \
  --role-name FraudMonitoringLambdaRole \
  --assume-role-policy-document file:///tmp/trust-policy.json

aws iam attach-role-policy \
  --role-name FraudMonitoringLambdaRole \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
```

### Least-privilege DynamoDB access (preferred)

`AmazonDynamoDBFullAccess` grants every DynamoDB action on every table. Scope it
to the one table instead:

```bash
cat > /tmp/dynamo-policy.json <<JSON
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": [
      "dynamodb:PutItem", "dynamodb:GetItem", "dynamodb:UpdateItem",
      "dynamodb:Query", "dynamodb:Scan"
    ],
    "Resource": [
      "arn:aws:dynamodb:${AWS_REGION}:${AWS_ACCOUNT_ID}:table/FraudTransactions",
      "arn:aws:dynamodb:${AWS_REGION}:${AWS_ACCOUNT_ID}:table/FraudTransactions/index/*"
    ]
  }]
}
JSON

aws iam put-role-policy \
  --role-name FraudMonitoringLambdaRole \
  --policy-name FraudTransactionsAccess \
  --policy-document file:///tmp/dynamo-policy.json
```

---

## Step 3 — Build the deployment package

The Lambda build deliberately **excludes** PostgreSQL, Streamlit and test
dependencies — they are not used on the DynamoDB path and would bloat the
package past comfortable cold-start size.

```bash
rm -rf lambda_build lambda_package.zip
mkdir -p lambda_build

pip install \
  --target lambda_build \
  --platform manylinux2014_x86_64 \
  --implementation cp \
  --python-version 3.12 \
  --only-binary=:all: --upgrade \
  fastapi mangum pydantic pydantic-settings boto3 anthropic scikit-learn numpy

cp -r app lambda_build/
cd lambda_build && zip -rq ../lambda_package.zip . -x '*.pyc' '*__pycache__*' && cd ..
ls -lh lambda_package.zip
```

> **Size check.** With scikit-learn and numpy this lands around 80–120 MB
> unzipped, which exceeds Lambda's 250 MB unzipped limit only if you add more.
> If the zip exceeds **50 MB**, upload via S3 (Step 4b) rather than directly.
>
> **To drop ~70 MB**, deploy without the ML layer: omit `scikit-learn numpy`
> from the pip install. `ml_scorer.score_transaction()` catches the resulting
> failure and returns 0, so the service degrades to rules + AI only. Decide
> deliberately — do not discover it from a deploy error.

---

## Step 4 — Create the Lambda function

### 4a. Direct upload (zip under 50 MB)

```bash
aws lambda create-function \
  --function-name fraud-monitoring-api \
  --runtime python3.12 \
  --role "arn:aws:iam::${AWS_ACCOUNT_ID}:role/FraudMonitoringLambdaRole" \
  --handler app.main.handler \
  --zip-file fileb://lambda_package.zip \
  --timeout 30 \
  --memory-size 1024 \
  --region "$AWS_REGION"
```

### 4b. Via S3 (zip over 50 MB)

```bash
BUCKET="fraud-monitoring-deploy-${AWS_ACCOUNT_ID}"
aws s3 mb "s3://${BUCKET}" --region "$AWS_REGION"
aws s3 cp lambda_package.zip "s3://${BUCKET}/lambda_package.zip"

aws lambda create-function \
  --function-name fraud-monitoring-api \
  --runtime python3.12 \
  --role "arn:aws:iam::${AWS_ACCOUNT_ID}:role/FraudMonitoringLambdaRole" \
  --handler app.main.handler \
  --code "S3Bucket=${BUCKET},S3Key=lambda_package.zip" \
  --timeout 30 --memory-size 1024 --region "$AWS_REGION"
```

**Why these settings:**

| Setting | Value | Reason |
|---|---|---|
| `handler` | `app.main.handler` | The Mangum adapter exported at the bottom of `app/main.py` |
| `timeout` | 30 s | An AI investigation takes 1–3 s; 30 s covers a cold start plus retry |
| `memory-size` | 1024 MB | CPU scales with memory; the Isolation Forest fit is noticeably slower at 512 MB |

---

## Step 5 — Environment variables

```bash
aws lambda update-function-configuration \
  --function-name fraud-monitoring-api \
  --environment "Variables={
      STORAGE_BACKEND=dynamodb,
      DYNAMODB_TABLE=FraudTransactions,
      AWS_REGION=${AWS_REGION},
      ANTHROPIC_API_KEY=sk-ant-your-key-here,
      ANTHROPIC_MODEL=claude-haiku-4-5,
      SEED_ON_STARTUP=false,
      LOG_LEVEL=INFO
  }" \
  --region "$AWS_REGION"
```

`SEED_ON_STARTUP=false` matters: with `lifespan="off"` the seeding hook does not
run on Lambda anyway, and you do not want demo data written into a shared table
on every cold start. Seed once from your laptop instead (Step 8).

> **Secrets.** A plain Lambda environment variable is readable by anyone with
> `lambda:GetFunctionConfiguration`. For anything beyond a demo, store the key in
> AWS Secrets Manager or SSM Parameter Store (SecureString) and fetch it at cold
> start.

---

## Step 6 — Enable the Function URL

```bash
aws lambda create-function-url-config \
  --function-name fraud-monitoring-api \
  --auth-type NONE \
  --cors '{
    "AllowOrigins": ["*"],
    "AllowMethods": ["GET", "POST", "OPTIONS"],
    "AllowHeaders": ["content-type"],
    "MaxAge": 86400
  }' \
  --region "$AWS_REGION"

aws lambda add-permission \
  --function-name fraud-monitoring-api \
  --statement-id FunctionURLAllowPublicAccess \
  --action lambda:InvokeFunctionUrl \
  --principal '*' \
  --function-url-auth-type NONE \
  --region "$AWS_REGION"
```

Capture the URL:

```bash
export FUNCTION_URL=$(aws lambda get-function-url-config \
  --function-name fraud-monitoring-api \
  --query FunctionUrl --output text --region "$AWS_REGION")
echo "$FUNCTION_URL"
```

> ⚠️ **`--auth-type NONE` makes the endpoint fully public.** Anyone with the URL
> can score and resolve transactions, and every call bills your Anthropic key.
> For anything other than a short demo use `--auth-type AWS_IAM`, and tear the
> function down when finished (Step 10).

---

## Step 7 — Verify

```bash
curl -s "${FUNCTION_URL}api/v1/health" | python -m json.tool
```

Expect `"storage_backend": "dynamodb"` and `"ai_mode": "live"`.

```bash
curl -s -X POST "${FUNCTION_URL}api/v1/transactions/score" \
  -H 'Content-Type: application/json' \
  -d '{"transaction_id":"aws_test_1","user_id":"user_101","amount":2500,
       "merchant":"Test","category":"retail","location":"Mumbai","device_id":"dev_1"}' \
  | python -m json.tool
```

Logs:

```bash
aws logs tail /aws/lambda/fraud-monitoring-api --follow --region "$AWS_REGION"
```

---

## Step 8 — Seed the DynamoDB baseline (once)

Run from your laptop against the live table:

```bash
STORAGE_BACKEND=dynamodb \
DYNAMODB_TABLE=FraudTransactions \
AWS_REGION=$AWS_REGION \
python -m scripts.seed_data --force
```

---

## Step 9 — Deploy the dashboard (Streamlit Community Cloud)

1. Push the repository to GitHub.
2. Go to <https://share.streamlit.io> → **New app**.
3. Main file path: `frontend/app.py`.
4. **Advanced settings → Secrets:**

   ```toml
   API_BASE_URL = "https://your-function-url.lambda-url.ap-south-1.on.aws"
   ```

   Omit the trailing slash — `api_client.py` strips it, but be consistent.
5. Deploy.

The dashboard's sidebar also accepts the Function URL at runtime, so you can
switch between local and AWS mid-demo without redeploying.

---

## Step 10 — Tear down

Avoid surprise bills on a demo you have finished with:

```bash
aws lambda delete-function-url-config --function-name fraud-monitoring-api --region "$AWS_REGION"
aws lambda delete-function --function-name fraud-monitoring-api --region "$AWS_REGION"
aws dynamodb delete-table --table-name FraudTransactions --region "$AWS_REGION"
aws iam delete-role-policy --role-name FraudMonitoringLambdaRole --policy-name FraudTransactionsAccess
aws iam detach-role-policy --role-name FraudMonitoringLambdaRole \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
aws iam delete-role --role-name FraudMonitoringLambdaRole
```

Also revoke the Anthropic API key you placed in the Lambda environment.

---

## Redeploying after a code change

```bash
rm -rf lambda_build lambda_package.zip
# ...repeat Step 3...
aws lambda update-function-code \
  --function-name fraud-monitoring-api \
  --zip-file fileb://lambda_package.zip \
  --region "$AWS_REGION"
```

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `Unable to import module 'app.main'` | Zip rooted one level too deep | Zip the *contents* of `lambda_build`, not the folder |
| `No module named '_ctypes'` / numpy import error | Wheels built for macOS | Re-run pip with `--platform manylinux2014_x86_64 --only-binary=:all:` |
| `AccessDeniedException` on DynamoDB | Role policy missing or wrong region | Re-check Step 2; confirm the table ARN region |
| `ResourceNotFoundException: transaction_id-index` | GSI not created | Re-check the GSI in Step 1 |
| 502 from the Function URL | Unhandled exception at import | `aws logs tail /aws/lambda/fraud-monitoring-api` |
| Cold start > 10 s | ML layer loading | Raise memory to 1536 MB, or drop scikit-learn (Step 3) |
| `ai_mode: "mock"` on AWS | `ANTHROPIC_API_KEY` not set | Re-check Step 5; env vars need a config update, not a code update |
| `"storage_backend": "sql"` on AWS | `STORAGE_BACKEND` not applied | Re-run Step 5 and retest |
