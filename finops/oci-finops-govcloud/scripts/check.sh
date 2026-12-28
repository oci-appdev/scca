#!/usr/bin/env bash
# Every offline check: formatting, provider schema validation, unit tests. Never plans or applies.
# "terraform init" downloads the OCI provider; no backend and no OCI credentials are used.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

python3 -m unittest discover -s tests
for script in scripts/*.sh; do bash -n "$script"; done

if ! command -v terraform >/dev/null; then
  echo "terraform not found: formatting and validation were NOT checked" >&2
  exit 1
fi
terraform -chdir=terraform fmt -check -diff -recursive
terraform -chdir=terraform init -backend=false -input=false
terraform -chdir=terraform validate
echo "all offline checks passed"
