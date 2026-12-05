"""Command-line interface for zpm."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from . import __version__
from .config import (
    BUILTIN_SOURCES,
    SourceInfo,
    cache_dir,
    downloads_dir,
    get_active_source,
    registry_cache_path,
    resolve_source,
    set_active_source,
)
from .downloader import ChecksumError, DownloadError, download_file
from .dpkg import DpkgError, apt_install, apt_remove, ensure_privileges, get_installed_packages
from .registry import (
    RegistryError,
    fetch_registry,
    get_package_name,
    load_registry,
    read_meta,
    resolve_target,
    search_apps,
)
from .ui import (
    Color,
    app_status,
    detect_lang,
    format_size,
    get_localized_summary,
    render_app_info,
    render_app_list,
    render_sources,
    should_use_color,
    terminal_width,
)


def _add_global_options(parser: argparse.ArgumentParser, *, suppress: bool) -> None:
    default = argparse.SUPPRESS if suppress else None
    bool_default = argparse.SUPPRESS if suppress else False
    parser.add_argument(
        "--source",
        default=default,
        help="Temporarily override registry source (github, oss, or https://...)",
    )
    parser.add_argument(
        "--lang",
        default=default,
        help="Summary language (zh, en, ja)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        default=bool_default,
        help="Output machine-readable JSON",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        default=bool_default,
        help="Disable ANSI color output",
    )
    parser.add_argument(
        "--no-update",
        action="store_true",
        default=bool_default,
        help="Use cached index only without network refresh",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        default=bool_default,
        help="Automatic yes to apt-get prompts",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="zpm",
        description="Zero Package Manager - CLI store client for M5Stack Cardputer Zero",
    )
    parser.add_argument("-V", "--version", action="version", version=f"zpm {__version__}")
    _add_global_options(parser, suppress=False)

    sub = parser.add_subparsers(dest="command", metavar="<command>")

    # source / src
    p_src = sub.add_parser(
        "source",
        aliases=["src"],
        help="Show or switch registry source (github, oss, or URL)",
    )
    p_src.add_argument("target", nargs="?", help="Source name (github/oss/cn/gh) or registry URL")
    p_src.add_argument("-u", "--update", action="store_true", help="Refresh registry index after switching")
    _add_global_options(p_src, suppress=True)

    # update / up
    p_up = sub.add_parser("update", aliases=["up"], help="Force refresh local registry index")
    _add_global_options(p_up, suppress=True)

    # search / s
    p_s = sub.add_parser("search", aliases=["s"], help="Search apps by code, name, summary, or category")
    p_s.add_argument("query", nargs="+", help="Search keywords")
    p_s.add_argument("-c", "--category", help="Filter by category substring")
    _add_global_options(p_s, suppress=True)

    # info / show
    p_info = sub.add_parser("info", aliases=["show"], help="Show detailed app information")
    p_info.add_argument("target", help="Share code, package name, or title")
    _add_global_options(p_info, suppress=True)

    # install / i
    p_i = sub.add_parser("install", aliases=["i"], help="Install one or more store apps")
    p_i.add_argument("targets", nargs="+", help="Share code(s), package name(s), or title(s)")
    p_i.add_argument("--reinstall", action="store_true", help="Reinstall even if already up to date")
    p_i.add_argument("--keep-cache", action="store_true", help="Keep downloaded .deb files after install")
    _add_global_options(p_i, suppress=True)

    # remove / rm
    p_rm = sub.add_parser("remove", aliases=["rm"], help="Remove one or more installed apps")
    p_rm.add_argument("targets", nargs="+", help="Share code(s), package name(s), or title(s)")
    p_rm.add_argument("--purge", action="store_true", help="Purge configuration files too")
    _add_global_options(p_rm, suppress=True)

    # list / ls
    p_ls = sub.add_parser("list", aliases=["ls"], help="List installed, upgradable, or all apps")
    p_ls.add_argument("-i", "--installed", action="store_true", help="List installed store apps (default)")
    p_ls.add_argument("-u", "--upgradable", action="store_true", help="List upgradable store apps")
    p_ls.add_argument("-a", "--all", action="store_true", help="List all store apps")
    p_ls.add_argument("-c", "--category", help="Filter by category substring")
    _add_global_options(p_ls, suppress=True)

    # upgrade / ug
    p_ug = sub.add_parser("upgrade", aliases=["ug"], help="Upgrade installed store apps")
    p_ug.add_argument("targets", nargs="*", help="Optional specific apps to upgrade")
    p_ug.add_argument("--keep-cache", action="store_true", help="Keep downloaded .deb files after upgrade")
    _add_global_options(p_ug, suppress=True)

    # clean
    p_clean = sub.add_parser("clean", help="Remove cached .deb files")
    p_clean.add_argument("--all", action="store_true", help="Also clear cached registry index files")
    _add_global_options(p_clean, suppress=True)

    return parser


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False))


def _print_suggestions(query: str, suggestions: list[dict[str, Any]], color: Color) -> None:
    print(color.red(f"App not found: {query}"), file=sys.stderr)
    if suggestions:
        print("Did you mean:", file=sys.stderr)
        for app in suggestions:
            code = app.get("share_code", "----")
            title = app.get("title", "")
            pkg = get_package_name(app)
            print(f"  {code}  {title} ({pkg})", file=sys.stderr)


def _download_and_install(
    apps: list[dict[str, Any]],
    *,
    yes: bool,
    keep_cache: bool,
    color: Color,
) -> int:
    total_size = sum(
        int((a.get("download") or {}).get("size") or 0)
        for a in apps
    )
    print(color.bold(f"Installing {len(apps)} package(s) ({format_size(total_size)}):"))
    for app in apps:
        code = app.get("share_code", "----")
        title = app.get("title", "")
        ver = app.get("version", "")
        dl = app.get("download") or {}
        size_str = format_size(dl.get("size"))
        print(f"  {color.cyan(str(code))}  {title} {color.dim(str(ver))} ({size_str})")
        risks = app.get("risk_flags") or []
        if risks:
            print(color.yellow(f"    ! risk_flags: {', '.join(str(r) for r in risks)}"))

    ensure_privileges()

    dl_dir = downloads_dir()
    deb_paths: list[Path] = []
    for app in apps:
        dl = app.get("download") or {}
        url = dl.get("url")
        sha256 = dl.get("sha256")
        size = dl.get("size")
        pkg = get_package_name(app) or str(app.get("share_code", "app")).lower()
        ver = str(app.get("version", "0"))
        if not url:
            print(color.red(f"Error: missing download URL for {pkg}"), file=sys.stderr)
            return 1

        filename = Path(url.split("?")[0]).name or f"{pkg}_{ver}_arm64.deb"
        dest = dl_dir / filename
        try:
            path = download_file(
                url,
                dest,
                expected_sha256=sha256,
                expected_size=int(size) if size is not None else None,
                label=str(app.get("share_code", pkg)),
            )
        except (ChecksumError, DownloadError) as exc:
            print(color.red(f"Error: {exc}"), file=sys.stderr)
            return 1
        deb_paths.append(path)

    rc = apt_install(deb_paths, yes=yes)
    if rc == 0 and not keep_cache:
        for path in deb_paths:
            path.unlink(missing_ok=True)
    return rc


def _cmd_source(args: argparse.Namespace, color: Color) -> int:
    active = get_active_source(override=args.source)
    if not args.target:
        sources: list[SourceInfo] = list(BUILTIN_SOURCES.values())
        if not active.is_builtin:
            sources.append(active)
        meta_map = {src.cache_id: read_meta(src) for src in sources}
        if args.json:
            _print_json(
                {
                    "active": active.key,
                    "active_url": active.url,
                    "sources": [
                        {
                            "key": s.key,
                            "name": s.name,
                            "url": s.url,
                            "aliases": list(s.aliases),
                            "active": s.url == active.url and s.key == active.key,
                            "cached_at": meta_map.get(s.cache_id, {}).get("fetched_at"),
                        }
                        for s in sources
                    ],
                }
            )
            return 0
        print(render_sources(sources, active, meta_map, width=terminal_width(), color=color))
        return 0

    try:
        new_src = resolve_source(args.target)
    except ValueError as exc:
        print(color.red(f"Error: {exc}"), file=sys.stderr)
        return 1

    need_fetch = args.update or not registry_cache_path(new_src).is_file()
    fetched_count: int | None = None
    if need_fetch and not args.no_update:
        try:
            data, _ = fetch_registry(new_src, force=bool(args.update))
            fetched_count = len(data.get("apps", []))
        except RegistryError as exc:
            print(color.red(f"Error: {exc}"), file=sys.stderr)
            print("Source not changed.", file=sys.stderr)
            return 1

    set_active_source(new_src)
    if args.json:
        _print_json(
            {
                "source": new_src.key,
                "name": new_src.name,
                "url": new_src.url,
                "app_count": fetched_count,
            }
        )
        return 0

    msg = f"Switched source to {color.bold(new_src.key)} ({new_src.name})"
    if fetched_count is not None:
        msg += f" — {fetched_count} apps indexed"
    print(msg)
    print(color.dim(f"  {new_src.url}"))
    return 0


def _cmd_update(args: argparse.Namespace, color: Color) -> int:
    source = get_active_source(override=args.source)
    data, not_modified = fetch_registry(source, force=True)
    count = len(data.get("apps", []))
    gen_at = data.get("generated_at", "")
    if args.json:
        _print_json(
            {
                "source": source.key,
                "url": source.url,
                "app_count": count,
                "generated_at": gen_at,
                "not_modified": not_modified,
            }
        )
        return 0
    print(f"Updated [{color.cyan(source.key)}] {count} apps (generated {gen_at})")
    return 0


def _app_json_entry(app: dict[str, Any], installed: dict[str, str], lang: str) -> dict[str, Any]:
    st, inst_ver = app_status(app, installed)
    return {
        "share_code": app.get("share_code"),
        "title": app.get("title"),
        "package": get_package_name(app),
        "version": app.get("version"),
        "installed_version": inst_ver,
        "status": st,
        "summary": get_localized_summary(app, lang),
        "categories": app.get("categories") or [],
    }


def _cmd_search(args: argparse.Namespace, color: Color, lang: str) -> int:
    source = get_active_source(override=args.source)
    data = load_registry(source, auto_update=not args.no_update)
    matches = search_apps(data.get("apps", []), args.query, category=args.category)
    installed = get_installed_packages()
    if args.json:
        _print_json([_app_json_entry(a, installed, lang) for a in matches])
        return 0
    print(render_app_list(matches, installed, lang=lang, width=terminal_width(), color=color))
    return 0


def _cmd_info(args: argparse.Namespace, color: Color, lang: str) -> int:
    source = get_active_source(override=args.source)
    data = load_registry(source, auto_update=not args.no_update)
    app, suggestions = resolve_target(data.get("apps", []), args.target)
    if not app:
        _print_suggestions(args.target, suggestions, color)
        return 1
    installed = get_installed_packages()
    if args.json:
        st, inst_ver = app_status(app, installed)
        payload = dict(app)
        payload["status"] = st
        payload["installed_version"] = inst_ver
        _print_json(payload)
        return 0
    print(render_app_info(app, installed, lang=lang, width=terminal_width(), color=color))
    return 0


def _cmd_install(args: argparse.Namespace, color: Color) -> int:
    source = get_active_source(override=args.source)
    data = load_registry(source, auto_update=not args.no_update)
    apps = data.get("apps", [])

    resolved: list[dict[str, Any]] = []
    seen_pkgs: set[str] = set()
    for target in args.targets:
        app, suggestions = resolve_target(apps, target)
        if not app:
            _print_suggestions(target, suggestions, color)
            return 1
        pkg = get_package_name(app)
        if pkg not in seen_pkgs:
            seen_pkgs.add(pkg)
            resolved.append(app)

    installed = get_installed_packages()
    to_install: list[dict[str, Any]] = []
    for app in resolved:
        st, inst_ver = app_status(app, installed)
        if st == "installed" and not args.reinstall:
            print(
                f"{app.get('share_code')} ({app.get('title')}) "
                f"is already installed ({inst_ver}); skipping."
            )
            continue
        to_install.append(app)

    if not to_install:
        return 0

    return _download_and_install(
        to_install,
        yes=args.yes,
        keep_cache=args.keep_cache,
        color=color,
    )


def _cmd_remove(args: argparse.Namespace, color: Color) -> int:
    source = get_active_source(override=args.source)
    apps: list[dict[str, Any]] = []
    try:
        data = load_registry(source, auto_update=False, allow_stale=True, quiet=True)
        apps = data.get("apps", [])
    except RegistryError:
        apps = []

    installed = get_installed_packages()
    packages: list[str] = []
    for target in args.targets:
        app, suggestions = resolve_target(apps, target) if apps else (None, [])
        if app:
            pkg = get_package_name(app)
        elif target in installed:
            pkg = target
        else:
            _print_suggestions(target, suggestions, color)
            return 1
        if pkg not in packages:
            packages.append(pkg)

    ensure_privileges()
    return apt_remove(packages, purge=args.purge, yes=args.yes)


def _cmd_list(args: argparse.Namespace, color: Color, lang: str) -> int:
    source = get_active_source(override=args.source)
    data = load_registry(source, auto_update=not args.no_update)
    apps = data.get("apps", [])
    installed = get_installed_packages()

    if args.category:
        apps = search_apps(apps, [], category=args.category)

    show_installed = args.installed or (not args.upgradable and not args.all and not args.category)
    filtered: list[dict[str, Any]] = []
    for app in apps:
        st, _ = app_status(app, installed)
        if args.upgradable:
            if st == "upgradable":
                filtered.append(app)
        elif show_installed and not args.all:
            if st in ("installed", "upgradable"):
                filtered.append(app)
        else:
            filtered.append(app)

    filtered.sort(key=lambda a: str(a.get("title", "")).lower())

    if args.json:
        _print_json([_app_json_entry(a, installed, lang) for a in filtered])
        return 0
    print(render_app_list(filtered, installed, lang=lang, width=terminal_width(), color=color))
    return 0


def _cmd_upgrade(args: argparse.Namespace, color: Color) -> int:
    source = get_active_source(override=args.source)
    data = load_registry(source, auto_update=not args.no_update)
    apps = data.get("apps", [])
    installed = get_installed_packages()

    candidates: list[dict[str, Any]] = []
    if args.targets:
        for target in args.targets:
            app, suggestions = resolve_target(apps, target)
            if not app:
                _print_suggestions(target, suggestions, color)
                return 1
            st, _ = app_status(app, installed)
            if st == "upgradable":
                candidates.append(app)
            elif st == "installed":
                print(f"{app.get('share_code')} ({app.get('title')}) is already up to date.")
            else:
                print(
                    color.yellow(f"{app.get('share_code')} ({app.get('title')}) is not installed."),
                    file=sys.stderr,
                )
    else:
        for app in apps:
            st, _ = app_status(app, installed)
            if st == "upgradable":
                candidates.append(app)

    if not candidates:
        print("All installed store apps are up to date.")
        return 0

    return _download_and_install(
        candidates,
        yes=args.yes,
        keep_cache=args.keep_cache,
        color=color,
    )


def _cmd_clean(args: argparse.Namespace, color: Color) -> int:
    removed_files = 0
    freed_bytes = 0

    dl_dir = downloads_dir()
    if dl_dir.is_dir():
        for entry in dl_dir.iterdir():
            if entry.is_file():
                try:
                    freed_bytes += entry.stat().st_size
                    entry.unlink()
                    removed_files += 1
                except OSError:
                    pass

    if args.all:
        cdir = cache_dir()
        if cdir.is_dir():
            for entry in cdir.glob("*.json"):
                try:
                    freed_bytes += entry.stat().st_size
                    entry.unlink()
                    removed_files += 1
                except OSError:
                    pass

    if args.json:
        _print_json({"removed_files": removed_files, "freed_bytes": freed_bytes})
        return 0
    print(f"Cleaned {removed_files} file(s), freed {format_size(freed_bytes)}.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0

    color = Color(should_use_color(no_color_flag=bool(args.no_color)))
    lang = detect_lang(args.lang)

    try:
        cmd = args.command
        if cmd in ("source", "src"):
            return _cmd_source(args, color)
        if cmd in ("update", "up"):
            return _cmd_update(args, color)
        if cmd in ("search", "s"):
            return _cmd_search(args, color, lang)
        if cmd in ("info", "show"):
            return _cmd_info(args, color, lang)
        if cmd in ("install", "i"):
            return _cmd_install(args, color)
        if cmd in ("remove", "rm"):
            return _cmd_remove(args, color)
        if cmd in ("list", "ls"):
            return _cmd_list(args, color, lang)
        if cmd in ("upgrade", "ug"):
            return _cmd_upgrade(args, color)
        if cmd == "clean":
            return _cmd_clean(args, color)
        parser.print_help()
        return 1
    except (RegistryError, DpkgError, ValueError) as exc:
        print(color.red(f"Error: {exc}"), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130
