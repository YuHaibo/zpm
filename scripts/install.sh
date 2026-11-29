#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

LIB_DIR="/usr/local/lib/zpm"
BIN_PATH="/usr/local/bin/zpm"
ZSH_COMP_DIR="/usr/local/share/zsh/site-functions"

SUDO=""
if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  SUDO="sudo"
fi

echo "Installing zpm to ${LIB_DIR} and ${BIN_PATH}..."
${SUDO} mkdir -p "${LIB_DIR}"
${SUDO} rm -rf "${LIB_DIR}/zpm"
${SUDO} cp -r "${ROOT_DIR}/zpm" "${LIB_DIR}/zpm"
${SUDO} install -m 0755 "${ROOT_DIR}/bin/zpm" "${BIN_PATH}"

if [[ -d "$(dirname "${ZSH_COMP_DIR}")" ]]; then
  ${SUDO} mkdir -p "${ZSH_COMP_DIR}"
  ${SUDO} install -m 0644 "${ROOT_DIR}/completions/_zpm" "${ZSH_COMP_DIR}/_zpm"
  echo "Installed Zsh completion to ${ZSH_COMP_DIR}/_zpm"
fi

echo "Done! Run 'zpm --version' to verify."
