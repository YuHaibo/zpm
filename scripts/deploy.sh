#!/usr/bin/env bash
set -euo pipefail

HOST="${1:-}"
if [[ -z "${HOST}" ]]; then
  echo "Usage: $0 <user@host>" >&2
  exit 1
fi

REMOTE_DIR="/tmp/zpm-deploy"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

echo "Deploying zpm to ${HOST}..."
rsync -az --delete \
  --exclude '.git' \
  --exclude 'dist' \
  --exclude '__pycache__' \
  --exclude '*.pyc' \
  "${ROOT_DIR}/" "${HOST}:${REMOTE_DIR}/"

ssh "${HOST}" "bash ${REMOTE_DIR}/scripts/install.sh && rm -rf ${REMOTE_DIR}"
echo "Deployed successfully to ${HOST}."
