"""Terminal UI helpers with narrow-screen adaptation for Cardputer Zero."""

from __future__ import annotations

import datetime as _dt
import os
import shutil
import sys
import unicodedata
from typing import Any

from .config import SourceInfo
from .dpkg import compare_versions
from .registry import get_package_name

NARROW_THRESHOLD = 72


class Color:
    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def _wrap(self, code: str, text: str) -> str:
        if not self.enabled:
            return text
        return f"\033[{code}m{text}\033[0m"

    def bold(self, text: str) -> str:
        return self._wrap("1", text)

    def dim(self, text: str) -> str:
        return self._wrap("2", text)

    def green(self, text: str) -> str:
        return self._wrap("32", text)

    def yellow(self, text: str) -> str:
        return self._wrap("33", text)

    def red(self, text: str) -> str:
        return self._wrap("31", text)

    def cyan(self, text: str) -> str:
        return self._wrap("36", text)


def should_use_color(no_color_flag: bool = False) -> bool:
    if no_color_flag or os.environ.get("NO_COLOR") is not None:
        return False
    return sys.stdout.isatty()


def terminal_width() -> int:
    return shutil.get_terminal_size((80, 24)).columns


def detect_lang(explicit: str | None = None) -> str:
    if explicit:
        low = explicit.strip().lower()
        if low.startswith("zh"):
            return "zh-CN"
        if low.startswith("ja"):
            return "ja"
        return "en"
    for env_key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        val = os.environ.get(env_key, "").lower()
        if val.startswith("zh"):
            return "zh-CN"
        if val.startswith("ja"):
            return "ja"
        if val:
            break
    return "en"


def get_localized_summary(app: dict[str, Any], lang: str) -> str:
    i18n = app.get("i18n")
    if isinstance(i18n, dict):
        loc = i18n.get(lang)
        if isinstance(loc, dict) and loc.get("summary"):
            return str(loc["summary"]).strip()
        if lang != "en":
            en_loc = i18n.get("en")
            if isinstance(en_loc, dict) and en_loc.get("summary"):
                return str(en_loc["summary"]).strip()
    return str(app.get("summary", "")).strip()


def format_size(num_bytes: int | float | None) -> str:
    if num_bytes is None:
        return "?"
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            if unit == "B":
                return f"{int(size)}B"
            return f"{size:.1f}{unit}"
        size /= 1024.0
    return f"{size:.1f}GB"


def display_width(text: str) -> int:
    w = 0
    for ch in text:
        ea = unicodedata.east_asian_width(ch)
        w += 2 if ea in ("W", "F") else 1
    return w


def truncate(text: str, max_width: int) -> str:
    if max_width <= 0:
        return ""
    if display_width(text) <= max_width:
        return text
    if max_width <= 3:
        return "." * max_width
    out: list[str] = []
    cur = 0
    limit = max_width - 3
    for ch in text:
        cw = 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if cur + cw > limit:
            break
        out.append(ch)
        cur += cw
    return "".join(out) + "..."


def pad_right(text: str, target_width: int) -> str:
    truncated = truncate(text, target_width)
    pad = max(0, target_width - display_width(truncated))
    return truncated + (" " * pad)


def app_status(app: dict[str, Any], installed: dict[str, str]) -> tuple[str, str | None]:
    """Return (status_code, installed_version).

    status_code is one of: 'none', 'installed', 'upgradable'.
    """
    pkg = get_package_name(app)
    inst_ver = installed.get(pkg)
    if not inst_ver:
        return "none", None
    reg_ver = str(app.get("version", ""))
    if reg_ver and compare_versions(inst_ver, "lt", reg_ver):
        return "upgradable", inst_ver
    return "installed", inst_ver


def render_app_list(
    apps: list[dict[str, Any]],
    installed: dict[str, str],
    *,
    lang: str,
    width: int,
    color: Color,
) -> str:
    if not apps:
        return "(no apps found)"

    lines: list[str] = []
    if width < NARROW_THRESHOLD:
        # Compact 2-line layout for Cardputer Zero onboard screen
        for app in apps:
            code = str(app.get("share_code", "----"))
            title = str(app.get("title", ""))
            ver = str(app.get("version", ""))
            status, inst_ver = app_status(app, installed)

            tag = ""
            if status == "upgradable":
                tag = color.yellow(f" [{inst_ver}->{ver}]")
            elif status == "installed":
                tag = color.green(" [installed]")

            header = f"{color.cyan(code)}  {color.bold(title)} {color.dim(ver)}{tag}"
            lines.append(header)
            summary = get_localized_summary(app, lang)
            if summary:
                lines.append("  " + truncate(summary, max(10, width - 2)))
    else:
        # Wide table layout for SSH / desktop terminals
        code_w = 6
        title_w = 18
        ver_w = 14
        status_w = 12
        fixed = code_w + title_w + ver_w + status_w + 8
        sum_w = max(16, width - fixed)

        header = (
            f"{pad_right('CODE', code_w)}  "
            f"{pad_right('TITLE', title_w)}  "
            f"{pad_right('VERSION', ver_w)}  "
            f"{pad_right('STATUS', status_w)}  "
            f"SUMMARY"
        )
        lines.append(color.bold(header))

        for app in apps:
            code = str(app.get("share_code", "----"))
            title = str(app.get("title", ""))
            ver = str(app.get("version", ""))
            status, _ = app_status(app, installed)
            summary = get_localized_summary(app, lang)

            if status == "upgradable":
                st_str = color.yellow(pad_right("upgradable", status_w))
            elif status == "installed":
                st_str = color.green(pad_right("installed", status_w))
            else:
                st_str = color.dim(pad_right("-", status_w))

            line = (
                f"{color.cyan(pad_right(code, code_w))}  "
                f"{pad_right(title, title_w)}  "
                f"{pad_right(ver, ver_w)}  "
                f"{st_str}  "
                f"{truncate(summary, sum_w)}"
            )
            lines.append(line)

    return "\n".join(lines)


def render_app_info(
    app: dict[str, Any],
    installed: dict[str, str],
    *,
    lang: str,
    width: int,
    color: Color,
) -> str:
    code = str(app.get("share_code", ""))
    title = str(app.get("title", ""))
    pkg = get_package_name(app)
    ver = str(app.get("version", ""))
    status, inst_ver = app_status(app, installed)
    dl = app.get("download") if isinstance(app.get("download"), dict) else {}
    author = app.get("author") if isinstance(app.get("author"), dict) else {}
    author_str = author.get("display_name") or author.get("github") or "-"
    cats = ", ".join(str(c) for c in (app.get("categories") or [])) or "-"
    summary = get_localized_summary(app, lang)
    depends = str(app.get("depends", "") or "").strip()
    risk_flags = app.get("risk_flags") or []
    perms = app.get("permissions") if isinstance(app.get("permissions"), dict) else {}
    enabled_perms = [k for k, v in perms.items() if v]

    if status == "upgradable":
        st_label = color.yellow(f"upgradable ({inst_ver} -> {ver})")
    elif status == "installed":
        st_label = color.green(f"installed ({inst_ver})")
    else:
        st_label = color.dim("not installed")

    lines = [
        f"{color.bold(title)} ({color.cyan(code)})",
        f"Package:  {pkg}",
        f"Version:  {ver}",
        f"Status:   {st_label}",
        f"Size:     {format_size(dl.get('size'))}",
        f"Category: {cats}",
        f"Author:   {author_str}",
        f"License:  {app.get('license') or '-'}",
    ]
    if summary:
        lines.append(f"Summary:  {summary}")
    if depends:
        lines.append(f"Depends:  {depends}")
    if enabled_perms:
        lines.append(f"Perms:    {', '.join(enabled_perms)}")
    if risk_flags:
        lines.append(color.red(f"Risks:    {', '.join(str(r) for r in risk_flags)}"))
    if app.get("source_repo"):
        lines.append(f"Repo:     {app['source_repo']}")
    if dl.get("url") and width >= NARROW_THRESHOLD:
        lines.append(f"Download: {dl['url']}")
    return "\n".join(lines)


def format_timestamp(ts: float | int | None) -> str:
    if not ts:
        return "not cached"
    dt = _dt.datetime.fromtimestamp(float(ts))
    return dt.strftime("%Y-%m-%d %H:%M")


def render_sources(
    sources: list[SourceInfo],
    active: SourceInfo,
    meta_map: dict[str, dict[str, Any]],
    *,
    width: int,
    color: Color,
) -> str:
    lines: list[str] = []
    for src in sources:
        is_active = src.url == active.url and src.key == active.key
        marker = color.green("*") if is_active else " "
        meta = meta_map.get(src.cache_id, {})
        cached_str = format_timestamp(meta.get("fetched_at"))
        aliases = f" ({'/'.join(src.aliases)})" if src.aliases else ""
        if width < NARROW_THRESHOLD:
            lines.append(f"{marker} {color.bold(src.key)}{color.dim(aliases)} - {src.name}")
            lines.append(f"  {color.dim(truncate(src.url, max(10, width - 2)))}")
            lines.append(f"  cache: {cached_str}")
        else:
            lines.append(
                f"{marker} {color.bold(pad_right(src.key, 8))} "
                f"{pad_right(src.name, 22)} "
                f"{color.dim(f'[{cached_str}]')}"
            )
            lines.append(f"    {src.url}")
    return "\n".join(lines)
