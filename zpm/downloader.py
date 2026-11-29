"""HTTP file downloader with progress bar, retries, and SHA256 verification."""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import __version__
from .ui import format_size

USER_AGENT = f"zpm/{__version__}"
CHUNK_SIZE = 64 * 1024


class DownloadError(RuntimeError):
    """Raised when downloading fails."""


class ChecksumError(DownloadError):
    """Raised when SHA256 checksum verification fails."""


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(CHUNK_SIZE)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _render_progress(label: str, downloaded: int, total: int | None, width: int) -> None:
    if total and total > 0:
        pct = min(100, int(downloaded * 100 / total))
        if width < 60:
            line = f"\r{label} {pct:3d}% ({format_size(downloaded)}/{format_size(total)})"
        else:
            bar_w = 20
            filled = int(bar_w * pct / 100)
            bar = "#" * filled + "-" * (bar_w - filled)
            line = f"\r{label} [{bar}] {pct:3d}% {format_size(downloaded)}/{format_size(total)}"
    else:
        line = f"\r{label} {format_size(downloaded)}"
    # Clear trailing characters
    pad = max(0, min(width - 1, 100) - len(line) + 1)
    sys.stderr.write(line + (" " * pad))
    sys.stderr.flush()


def download_file(
    url: str,
    dest_path: Path,
    *,
    expected_sha256: str | None = None,
    expected_size: int | None = None,
    retries: int = 3,
    timeout: int = 30,
    show_progress: bool = True,
    label: str = "",
) -> Path:
    """Download a file to dest_path, reusing verified cache if present."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    expected_lower = expected_sha256.strip().lower() if expected_sha256 else None

    if dest_path.is_file() and expected_lower:
        actual = compute_sha256(dest_path)
        if actual == expected_lower:
            return dest_path
        dest_path.unlink(missing_ok=True)

    part_path = dest_path.with_suffix(dest_path.suffix + ".part")
    is_tty = show_progress and sys.stderr.isatty()
    term_width = shutil.get_terminal_size((80, 24)).columns
    disp_label = label or dest_path.name

    last_exc: Exception | None = None
    for attempt in range(1, max(1, retries) + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            h = hashlib.sha256()
            downloaded = 0
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                hdr_len = resp.headers.get("Content-Length")
                total = int(hdr_len) if (hdr_len and hdr_len.isdigit()) else expected_size
                last_draw = 0.0
                with part_path.open("wb") as out:
                    while True:
                        chunk = resp.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        out.write(chunk)
                        h.update(chunk)
                        downloaded += len(chunk)
                        if is_tty:
                            now = time.monotonic()
                            if now - last_draw >= 0.1 or (total and downloaded >= total):
                                _render_progress(disp_label, downloaded, total, term_width)
                                last_draw = now
            if is_tty:
                _render_progress(disp_label, downloaded, total or downloaded, term_width)
                sys.stderr.write("\n")
                sys.stderr.flush()

            actual_sha = h.hexdigest()
            if expected_lower and actual_sha != expected_lower:
                part_path.unlink(missing_ok=True)
                raise ChecksumError(
                    f"SHA256 mismatch for {dest_path.name}:\n"
                    f"  expected: {expected_lower}\n"
                    f"  actual:   {actual_sha}"
                )

            os.replace(part_path, dest_path)
            return dest_path

        except ChecksumError:
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            part_path.unlink(missing_ok=True)
            if is_tty:
                sys.stderr.write("\n")
                sys.stderr.flush()
            last_exc = exc
            if attempt < retries:
                time.sleep(min(2 * attempt, 5))

    raise DownloadError(f"Failed to download {url} after {retries} attempt(s): {last_exc}")
