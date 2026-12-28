#!/usr/bin/env bash
# Build the function image and push it to the in-realm registry.
#   scripts/build_push.sh <region> <tenancy-namespace> <repo> <tag>
# Log in first:  docker login ocir.<region>.oci.oraclegovcloud.com
set -euo pipefail

if [[ $# -ne 4 ]]; then
  echo "usage: $0 <region> <tenancy-namespace> <repo> <tag>" >&2
  exit 2
fi
region=$1 namespace=$2 repo=$3 tag=$4

case "$region" in
  us-langley-1 | us-luke-1 | us-gov-ashburn-1 | us-gov-chicago-1 | us-gov-phoenix-1) ;;
  *) echo "not an OC2/OC3 region: $region" >&2; exit 2 ;;
esac

engine=${CONTAINER_ENGINE:-}
if [[ -z "$engine" ]]; then
  if command -v podman >/dev/null; then engine=podman; else engine=docker; fi
fi

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
image="ocir.${region}.oci.oraclegovcloud.com/${namespace}/${repo}:${tag}"
args=(--platform linux/amd64 --tag "$image")
[[ -n "${BASE_IMAGE:-}" ]] && args+=(--build-arg "BASE_IMAGE=${BASE_IMAGE}")
[[ -n "${PIP_INDEX_URL:-}" ]] && args+=(--build-arg "PIP_INDEX_URL=${PIP_INDEX_URL}")

"$engine" build "${args[@]}" "$root/function"
"$engine" push "$image"
printf '\nfunction_image = "%s"\n' "$image"
