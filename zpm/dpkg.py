"""Wrappers for dpkg-query, dpkg --compare-versions, and apt-get."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


class DpkgError(RuntimeError):
    """Raised when a dpkg or apt-get operation fails."""


def get_installed_packages() -> dict[str, str]:
    """Return mapping of {package_name: version} for all installed Debian packages."""
    try:
        proc = subprocess.run(
            ["dpkg-query", "-W", "-f=${Package}\t${Version}\t${Status}\n"],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return {}

    if proc.returncode != 0 and not proc.stdout:
        return {}

    installed: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        pkg, ver, status = parts[0].strip(), parts[1].strip(), parts[2].strip()
        if status == "install ok installed" and pkg:
            installed[pkg] = ver
    return installed


def _fallback_version_key(ver: str) -> list[tuple[int, int | str]]:
    tokens = re.findall(r"\d+|\D+", ver)
    key: list[tuple[int, int | str]] = []
    for tok in tokens:
        if tok.isdigit():
            key.append((0, int(tok)))
        else:
            key.append((1, tok))
    return key


def compare_versions(ver_a: str, op: str, ver_b: str) -> bool:
    """Compare Debian versions using `dpkg --compare-versions`."""
    try:
        proc = subprocess.run(
            ["dpkg", "--compare-versions", ver_a, op, ver_b],
            capture_output=True,
            check=False,
        )
        return proc.returncode == 0
    except FileNotFoundError:
        ka, kb = _fallback_version_key(ver_a), _fallback_version_key(ver_b)
        if op == "lt":
            return ka < kb
        if op == "le":
            return ka <= kb
        if op == "eq":
            return ka == kb
        if op == "ne":
            return ka != kb
        if op == "ge":
            return ka >= kb
        if op == "gt":
            return ka > kb
        raise DpkgError(f"Unsupported version comparison operator: {op}")


def _is_root() -> bool:
    return hasattr(os, "geteuid") and os.geteuid() == 0


def _sudo_prefix() -> list[str]:
    if _is_root():
        return []
    return ["sudo"]


def ensure_privileges() -> None:
    """Verify root or sudo access upfront before downloading/installing packages."""
    if _is_root():
        return

    if shutil.which("sudo") is None:
        raise DpkgError(
            "Root privileges are required (and 'sudo' was not found). "
            "Please run as root."
        )

    probe = subprocess.run(
        ["sudo", "-n", "true"],
        capture_output=True,
        check=False,
    )
    if probe.returncode == 0:
        return

    if not sys.stdin.isatty():
        raise DpkgError(
            "Root privileges are required (sudo needs a password in a non-interactive shell). "
            "Please re-run with 'sudo zpm ...'."
        )

    print("Root privileges are required to modify packages. Authenticating with sudo...", file=sys.stderr)
    auth = subprocess.run(["sudo", "-v"], check=False)
    if auth.returncode != 0:
        raise DpkgError(
            "Failed to obtain sudo privileges. Please re-run with 'sudo zpm ...'."
        )


def _stage_debs_for_apt(deb_paths: list[Path], stage_dir: Path) -> list[Path]:
    """Stage .deb files into a world-readable /tmp directory so '_apt' can read them."""
    os.chmod(stage_dir, 0o755)
    staged: list[Path] = []
    for idx, src in enumerate(deb_paths):
        resolved = src.resolve()
        dest = stage_dir / resolved.name
        if dest.exists():
            dest = stage_dir / f"{idx}_{resolved.name}"
        shutil.copy2(resolved, dest)
        os.chmod(dest, 0o644)
        staged.append(dest)
    return staged


def apt_install(deb_paths: list[Path], yes: bool = False) -> int:
    """Install one or more local .deb files via apt-get."""
    if not deb_paths:
        return 0
    with tempfile.TemporaryDirectory(prefix="zpm-apt-") as tmp_dir:
        staged_paths = _stage_debs_for_apt(deb_paths, Path(tmp_dir))
        cmd = _sudo_prefix() + ["apt-get", "install"]
        if yes:
            cmd.append("-y")
        cmd.extend(str(p) for p in staged_paths)
        try:
            proc = subprocess.run(cmd, check=False)
            return proc.returncode
        except FileNotFoundError as exc:
            raise DpkgError(f"Command not found: {cmd[0]}") from exc


def apt_remove(packages: list[str], purge: bool = False, yes: bool = False) -> int:
    """Remove or purge one or more Debian packages via apt-get."""
    if not packages:
        return 0
    action = "purge" if purge else "remove"
    cmd = _sudo_prefix() + ["apt-get", action]
    if yes:
        cmd.append("-y")
    cmd.extend(packages)
    try:
        proc = subprocess.run(cmd, check=False)
        return proc.returncode
    except FileNotFoundError as exc:
        raise DpkgError(f"Command not found: {cmd[0]}") from exc
