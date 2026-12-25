#!/usr/bin/env bash
# Remove every AWS resource created by deploy_aws.sh.
# Run this when the demo is over — a public Function URL bills on every call.

set -uo pipefail

FUNCTION_NAME="${FUNCTION_NAME:-fraud-monitoring-api}"
TABLE_NAME="${DYNAMODB_TABLE:-FraudTransactions}"
ROLE_NAME="${ROLE_NAME:-FraudMonitoringLambdaRole}"
REGION="${AWS_REGION:-ap-south-1}"

info() { printf '\033[0;36m==>\033[0m %s\n' "$1"; }
ok()   { printf '\033[0;32m  ok\033[0m %s\n' "$1"; }

command -v aws >/dev/null 2>&1 || { echo "aws CLI not found"; exit 1; }

printf 'This deletes the Lambda function, the Function URL, the IAM role and\n'
printf 'the DynamoDB table "%s" (including all stored transactions).\n' "$TABLE_NAME"
read -r -p 'Type the table name to confirm: ' confirm
[ "$confirm" = "$TABLE_NAME" ] || { echo "Aborted."; exit 1; }

info "Function URL"
aws lambda delete-function-url-config --function-name "$FUNCTION_NAME" --region "$REGION" 2>/dev/null \
  && ok "deleted" || ok "not present"

info "Lambda function"
aws lambda delete-function --function-name "$FUNCTION_NAME" --region "$REGION" 2>/dev/null \
  && ok "deleted" || ok "not present"

info "DynamoDB table"
aws dynamodb delete-table --table-name "$TABLE_NAME" --region "$REGION" >/dev/null 2>&1 \
  && ok "deleting" || ok "not present"

info "IAM role"
aws iam delete-role-policy --role-name "$ROLE_NAME" --policy-name FraudTransactionsAccess 2>/dev/null
aws iam detach-role-policy --role-name "$ROLE_NAME" \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole 2>/dev/null
aws iam delete-role --role-name "$ROLE_NAME" 2>/dev/null && ok "deleted" || ok "not present"

printf '\n\033[0;32mTeardown complete.\033[0m Also revoke the Anthropic key you put in the Lambda env.\n'
