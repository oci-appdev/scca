#!/usr/bin/env bash
# Offline only. No tenancy access or deployment.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
for script in scripts/*.sh; do bash -n "$script"; done
python3 -B -m unittest discover -s tests
