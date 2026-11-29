#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

VERSION="$(python3 -c "import re; m = re.search(r'__version__\s*=\s*\"([^\"]+)\"', open('${ROOT_DIR}/zpm/__init__.py').read()); print(m.group(1))")"
PKG_NAME="zpm"
ARCH="all"
OUT_DIR="${ROOT_DIR}/dist"
STAGE_DIR="$(mktemp -d)"
trap 'rm -rf "${STAGE_DIR}"' EXIT

PKG_ROOT="${STAGE_DIR}/${PKG_NAME}_${VERSION}_${ARCH}"

mkdir -p \
  "${PKG_ROOT}/DEBIAN" \
  "${PKG_ROOT}/usr/bin" \
  "${PKG_ROOT}/usr/lib/zpm" \
  "${PKG_ROOT}/usr/share/zsh/vendor-completions" \
  "${PKG_ROOT}/usr/share/doc/${PKG_NAME}"

# Copy Python package without bytecode caches
cp -r "${ROOT_DIR}/zpm" "${PKG_ROOT}/usr/lib/zpm/zpm"
find "${PKG_ROOT}/usr/lib/zpm/zpm" -name '__pycache__' -type d -exec rm -rf {} +
find "${PKG_ROOT}/usr/lib/zpm/zpm" -name '*.pyc' -delete

# Install executable, completion, and license
install -m 0755 "${ROOT_DIR}/bin/zpm" "${PKG_ROOT}/usr/bin/zpm"
install -m 0644 "${ROOT_DIR}/completions/_zpm" "${PKG_ROOT}/usr/share/zsh/vendor-completions/_zpm"
install -m 0644 "${ROOT_DIR}/LICENSE" "${PKG_ROOT}/usr/share/doc/${PKG_NAME}/copyright"
install -m 0644 "${ROOT_DIR}/README.md" "${PKG_ROOT}/usr/share/doc/${PKG_NAME}/README.md"

INSTALLED_SIZE="$(du -sk "${PKG_ROOT}/usr" | awk '{print $1}')"

cat > "${PKG_ROOT}/DEBIAN/control" <<EOF
Package: ${PKG_NAME}
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: ${ARCH}
Depends: python3 (>= 3.10), apt, dpkg
Installed-Size: ${INSTALLED_SIZE}
Maintainer: YuHaibo <https://github.com/YuHaibo>
Homepage: https://github.com/YuHaibo/zpm
Description: Zero Package Manager for M5Stack Cardputer Zero
 Command-line client for the official M5Stack Cardputer Zero App Store.
 Supports searching, installing, upgrading, and removing store apps by
 4-character share code or package name, with built-in GitHub and Aliyun OSS
 registry switching, SHA256 verification, and narrow-screen terminal layouts.
EOF

mkdir -p "${OUT_DIR}"
DEB_PATH="${OUT_DIR}/${PKG_NAME}_${VERSION}_${ARCH}.deb"
dpkg-deb --root-owner-group --build "${PKG_ROOT}" "${DEB_PATH}"

echo "Built: ${DEB_PATH}"
