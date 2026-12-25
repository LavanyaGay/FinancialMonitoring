#!/usr/bin/env bash
# Provision and deploy the fraud monitoring API to AWS Lambda + DynamoDB.
#
#   ./scripts/deploy_aws.sh              # create or update everything
#   ./scripts/deploy_aws.sh --package    # build the zip only, no AWS calls
#
# Idempotent: safe to re-run. Existing resources are updated, not duplicated.
# Requires: aws CLI v2 with credentials configured (aws configure).

set -euo pipefail

FUNCTION_NAME="${FUNCTION_NAME:-fraud-monitoring-api}"
TABLE_NAME="${DYNAMODB_TABLE:-FraudTransactions}"
ROLE_NAME="${ROLE_NAME:-FraudMonitoringLambdaRole}"
REGION="${AWS_REGION:-ap-south-1}"
RUNTIME="python3.12"
ZIP="lambda_package.zip"
BUILD_DIR="lambda_build"
# The scientific stack (numpy/scipy/scikit-learn) weighs ~206MB and pushes the
# unzipped package to exactly Lambda's 250MB ceiling, with no headroom and a
# much slower cold start. The zip deploy therefore ships slim by default:
# ml_scorer degrades to a 0 anomaly score and the rules engine plus the AI
# investigator carry the full load (see docs/DEPLOY_AWS.md).
#   INCLUDE_ML=true ./scripts/deploy_aws.sh   # 250MB, at the limit
# For full ML on Lambda, use a container image (10GB limit) instead of a zip.
INCLUDE_ML="${INCLUDE_ML:-false}"

info()  { printf '\033[0;36m==>\033[0m %s\n' "$1"; }
ok()    { printf '\033[0;32m  ok\033[0m %s\n' "$1"; }
warn()  { printf '\033[0;33m  !!\033[0m %s\n' "$1"; }
die()   { printf '\033[0;31merror:\033[0m %s\n' "$1" >&2; exit 1; }

# --------------------------------------------------------------- build the zip
build_package() {
  info "Building deployment package (INCLUDE_ML=$INCLUDE_ML)"
  rm -rf "$BUILD_DIR" "$ZIP"
  mkdir -p "$BUILD_DIR"

  local packages=(fastapi mangum pydantic pydantic-settings boto3 anthropic)
  [ "$INCLUDE_ML" = "true" ] && packages+=(scikit-learn numpy)

  # manylinux wheels: the Lambda runtime is Linux, this machine may not be.
  pip install --quiet --target "$BUILD_DIR" \
    --platform manylinux2014_x86_64 --implementation cp \
    --python-version 3.12 --only-binary=:all: --upgrade \
    "${packages[@]}" || die "pip install failed"

  cp -r app "$BUILD_DIR/"
  prune_package
  ( cd "$BUILD_DIR" && zip -rq "../$ZIP" . )

  local size_mb unzipped_mb
  size_mb=$(( $(wc -c < "$ZIP") / 1024 / 1024 ))
  unzipped_mb=$(( $(du -sk "$BUILD_DIR" | cut -f1) / 1024 ))
  ok "$ZIP — ${size_mb}MB zipped, ${unzipped_mb}MB unzipped"
  [ "$unzipped_mb" -gt 250 ] && die "unzipped size exceeds Lambda's 250MB limit; set INCLUDE_ML=false"
  echo "$size_mb" > /tmp/.fraud_zip_mb
}

# Lambda's 250MB unzipped limit is tight once scikit-learn is in play, so strip
# everything the runtime never reads. Measured savings are printed per step.
prune_package() {
  local before after
  before=$(du -sk "$BUILD_DIR" | cut -f1)

  find "$BUILD_DIR" -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true
  # .dist-info is deliberately kept: importlib.metadata reads it at import time
  # (the anthropic SDK resolves its own version), and it is only a few KB.
  find "$BUILD_DIR" -name '*.pyc' -delete 2>/dev/null || true
  find "$BUILD_DIR" -name '*.pyi' -delete 2>/dev/null || true
  # Vendored test suites are dead weight -- except in the scientific stack,
  # which cross-imports them at runtime (numpy.testing pulls numpy._core.tests).
  find "$BUILD_DIR" -type d \( -name tests -o -name test \) \
       -not -path '*/numpy/*' -not -path '*/scipy/*' -not -path '*/sklearn/*' \
       -prune -exec rm -rf {} + 2>/dev/null || true

  # botocore ships a service model for every AWS API; this Lambda calls one.
  if [ -d "$BUILD_DIR/botocore/data" ]; then
    find "$BUILD_DIR/botocore/data" -mindepth 1 -maxdepth 1 -type d \
         ! -name dynamodb ! -name sts -exec rm -rf {} + 2>/dev/null || true
  fi

  # Debug symbols in compiled extensions are never used at runtime.
  find "$BUILD_DIR" -name '*.so' -exec strip -S {} \; 2>/dev/null || true

  after=$(du -sk "$BUILD_DIR" | cut -f1)
  ok "pruned $(( (before - after) / 1024 ))MB of tests, symbols and unused AWS service models"
}

verify_package() {
  # The package contains manylinux wheels, so it cannot be imported on a macOS
  # or Windows build host. Verify inside the real Lambda runtime image instead —
  # this proves the handler loads in the environment it will actually run in.
  if ! command -v docker >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
    warn "docker unavailable — skipping runtime import check"
    return 0
  fi

  info "Verifying the handler loads in the Lambda runtime image"
  docker run --rm --entrypoint python3 \
    --platform linux/amd64 \
    -v "$(pwd)/$BUILD_DIR:/var/task:ro" \
    public.ecr.aws/lambda/python:3.12 \
    -c "
import sys
sys.path.insert(0, '/var/task')
import app.main
assert app.main.handler is not None, 'Mangum handler is None'
print('  handler:', type(app.main.handler).__name__)
print('  routes :', len(app.main.app.routes))
" || die "package does not load in the Lambda runtime — do not deploy this build"
  ok "handler verified against public.ecr.aws/lambda/python:3.12"
}

[ "${1:-}" = "--package" ] && { build_package; verify_package; exit 0; }

# ----------------------------------------------------------------- preflight
command -v aws >/dev/null 2>&1 || die "aws CLI not found. Install: brew install awscli"
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text 2>/dev/null) \
  || die "No AWS credentials. Run 'aws configure' first (see docs/DEPLOY_AWS.md)."
info "Account $ACCOUNT_ID · region $REGION"

# ------------------------------------------------------------------ DynamoDB
info "DynamoDB table: $TABLE_NAME"
if aws dynamodb describe-table --table-name "$TABLE_NAME" --region "$REGION" >/dev/null 2>&1; then
  ok "already exists"
else
  aws dynamodb create-table \
    --table-name "$TABLE_NAME" \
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
    --billing-mode PAY_PER_REQUEST --region "$REGION" >/dev/null
  aws dynamodb wait table-exists --table-name "$TABLE_NAME" --region "$REGION"
  ok "created (on-demand billing, GSI on transaction_id)"
fi

# ----------------------------------------------------------------------- IAM
info "IAM role: $ROLE_NAME"
if aws iam get-role --role-name "$ROLE_NAME" >/dev/null 2>&1; then
  ok "already exists"
else
  aws iam create-role --role-name "$ROLE_NAME" \
    --assume-role-policy-document '{
      "Version":"2012-10-17",
      "Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]
    }' >/dev/null
  aws iam attach-role-policy --role-name "$ROLE_NAME" \
    --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
  ok "created"
fi

# Least privilege: this one table and its index, five actions. Re-applied every run.
aws iam put-role-policy --role-name "$ROLE_NAME" --policy-name FraudTransactionsAccess \
  --policy-document "{
    \"Version\":\"2012-10-17\",
    \"Statement\":[{
      \"Effect\":\"Allow\",
      \"Action\":[\"dynamodb:PutItem\",\"dynamodb:GetItem\",\"dynamodb:UpdateItem\",
                  \"dynamodb:Query\",\"dynamodb:Scan\"],
      \"Resource\":[
        \"arn:aws:dynamodb:${REGION}:${ACCOUNT_ID}:table/${TABLE_NAME}\",
        \"arn:aws:dynamodb:${REGION}:${ACCOUNT_ID}:table/${TABLE_NAME}/index/*\"
      ]
    }]
  }" >/dev/null
ok "scoped DynamoDB policy applied"

# -------------------------------------------------------------------- package
build_package
verify_package

# --------------------------------------------------------------------- Lambda
ROLE_ARN="arn:aws:iam::${ACCOUNT_ID}:role/${ROLE_NAME}"
ANTHROPIC_KEY="${ANTHROPIC_API_KEY:-}"
[ -z "$ANTHROPIC_KEY" ] && warn "ANTHROPIC_API_KEY not set — Lambda will run in mock mode"

ENV_VARS="Variables={STORAGE_BACKEND=dynamodb,DYNAMODB_TABLE=${TABLE_NAME},\
ANTHROPIC_API_KEY=${ANTHROPIC_KEY},ANTHROPIC_MODEL=claude-haiku-4-5,\
SEED_ON_STARTUP=false,LOG_LEVEL=INFO}"

info "Lambda function: $FUNCTION_NAME"
if aws lambda get-function --function-name "$FUNCTION_NAME" --region "$REGION" >/dev/null 2>&1; then
  aws lambda update-function-code --function-name "$FUNCTION_NAME" \
    --zip-file "fileb://$ZIP" --region "$REGION" >/dev/null
  aws lambda wait function-updated --function-name "$FUNCTION_NAME" --region "$REGION"
  aws lambda update-function-configuration --function-name "$FUNCTION_NAME" \
    --environment "$ENV_VARS" --timeout 30 --memory-size 1024 --region "$REGION" >/dev/null
  aws lambda wait function-updated --function-name "$FUNCTION_NAME" --region "$REGION"
  ok "code and configuration updated"
else
  # IAM role propagation lags creation; retry briefly rather than failing.
  for attempt in 1 2 3 4 5 6; do
    if aws lambda create-function --function-name "$FUNCTION_NAME" \
         --runtime "$RUNTIME" --role "$ROLE_ARN" --handler app.main.handler \
         --zip-file "fileb://$ZIP" --timeout 30 --memory-size 1024 \
         --environment "$ENV_VARS" --region "$REGION" >/dev/null 2>&1; then
      ok "created"; break
    fi
    [ "$attempt" = 6 ] && die "create-function failed after 6 attempts (check the role ARN)"
    warn "waiting for IAM role to propagate (attempt $attempt)"; sleep 10
  done
  aws lambda wait function-active --function-name "$FUNCTION_NAME" --region "$REGION"
fi

# --------------------------------------------------------------- Function URL
info "Public Function URL"
if ! aws lambda get-function-url-config --function-name "$FUNCTION_NAME" --region "$REGION" >/dev/null 2>&1; then
  aws lambda create-function-url-config --function-name "$FUNCTION_NAME" \
    --auth-type NONE --region "$REGION" \
    --cors '{"AllowOrigins":["*"],"AllowMethods":["GET","POST","OPTIONS"],
             "AllowHeaders":["content-type"],"MaxAge":86400}' >/dev/null
  aws lambda add-permission --function-name "$FUNCTION_NAME" \
    --statement-id FunctionURLAllowPublicAccess --action lambda:InvokeFunctionUrl \
    --principal '*' --function-url-auth-type NONE --region "$REGION" >/dev/null 2>&1 || true
  ok "created"
else
  ok "already configured"
fi

URL=$(aws lambda get-function-url-config --function-name "$FUNCTION_NAME" \
        --query FunctionUrl --output text --region "$REGION")

# ----------------------------------------------------------------- smoke test
info "Smoke testing $URL"
for attempt in 1 2 3 4 5 6; do
  if HEALTH=$(curl -fsS --max-time 45 "${URL}api/v1/health" 2>/dev/null); then
    echo "$HEALTH" | python3 -m json.tool | sed 's/^/  /'
    break
  fi
  [ "$attempt" = 6 ] && die "health check failed — inspect: aws logs tail /aws/lambda/$FUNCTION_NAME --region $REGION"
  warn "cold start in progress (attempt $attempt)"; sleep 10
done

printf '\n\033[0;32mDeployed.\033[0m\n'
printf '  API        %sapi/v1/health\n' "$URL"
printf '  Dashboard  API_BASE_URL=%s streamlit run frontend/app.py\n' "${URL%/}"
printf '  Seed data  STORAGE_BACKEND=dynamodb DYNAMODB_TABLE=%s AWS_REGION=%s python -m scripts.seed_data --force\n' "$TABLE_NAME" "$REGION"
printf '  Logs       aws logs tail /aws/lambda/%s --follow --region %s\n' "$FUNCTION_NAME" "$REGION"
printf '  Teardown   ./scripts/teardown_aws.sh\n'
