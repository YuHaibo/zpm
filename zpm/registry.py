"""Registry fetching, per-source caching, target resolution, and search."""

from __future__ import annotations

import difflib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from . import __version__
from .config import SourceInfo, meta_cache_path, registry_cache_path

DEFAULT_TTL_SECONDS = 6 * 3600
USER_AGENT = f"zpm/{__version__}"


class RegistryError(RuntimeError):
    """Raised when registry data cannot be fetched or loaded."""


def read_meta(source: SourceInfo) -> dict[str, Any]:
    path = meta_cache_path(source)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def is_cache_expired(meta: dict[str, Any], ttl_seconds: int = DEFAULT_TTL_SECONDS) -> bool:
    fetched_at = meta.get("fetched_at")
    if not isinstance(fetched_at, (int, float)):
        return True
    return (time.time() - float(fetched_at)) > ttl_seconds


def fetch_registry(
    source: SourceInfo,
    force: bool = False,
    timeout: int = 20,
) -> tuple[dict[str, Any], bool]:
    """Fetch registry.json for the given source.

    Returns (registry_data, not_modified).
    """
    cache_path = registry_cache_path(source)
    meta = read_meta(source)

    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if not force and cache_path.is_file() and meta.get("url") == source.url:
        if meta.get("etag"):
            headers["If-None-Match"] = str(meta["etag"])
        if meta.get("last_modified"):
            headers["If-Modified-Since"] = str(meta["last_modified"])

    req = urllib.request.Request(source.url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            etag = resp.headers.get("ETag")
            last_modified = resp.headers.get("Last-Modified")
    except urllib.error.HTTPError as exc:
        if exc.code == 304 and cache_path.is_file():
            data = json.loads(cache_path.read_text(encoding="utf-8"))
            meta["fetched_at"] = time.time()
            meta["url"] = source.url
            meta["source"] = source.key
            _write_json_atomic(meta_cache_path(source), meta)
            return data, True
        raise RegistryError(f"HTTP {exc.code} fetching {source.url}: {exc.reason}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RegistryError(f"Failed to fetch {source.url}: {exc}") from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RegistryError(f"Invalid JSON from {source.url}: {exc}") from exc

    if not isinstance(data, dict) or not isinstance(data.get("apps"), list):
        raise RegistryError(f"Unexpected registry format from {source.url}: missing 'apps' list")

    _write_json_atomic(cache_path, data)
    new_meta = {
        "source": source.key,
        "url": source.url,
        "fetched_at": time.time(),
        "etag": etag,
        "last_modified": last_modified,
        "generated_at": data.get("generated_at"),
        "registry_id": data.get("registry_id"),
        "app_count": len(data.get("apps", [])),
    }
    _write_json_atomic(meta_cache_path(source), new_meta)
    return data, False


def load_registry(
    source: SourceInfo,
    *,
    auto_update: bool = True,
    allow_stale: bool = False,
    force_update: bool = False,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    quiet: bool = False,
) -> dict[str, Any]:
    """Load registry from local cache, refreshing when missing or expired."""
    cache_path = registry_cache_path(source)
    meta = read_meta(source)
    has_cache = cache_path.is_file()

    if force_update or not has_cache:
        if not auto_update and not has_cache:
            raise RegistryError(
                f"No cached registry for source '{source.key}'. Run 'zpm update' first."
            )
        data, _ = fetch_registry(source, force=force_update)
        return data

    if auto_update and not allow_stale and is_cache_expired(meta, ttl_seconds=ttl_seconds):
        try:
            data, _ = fetch_registry(source, force=False)
            return data
        except RegistryError as exc:
            if not quiet:
                print(f"Warning: {exc}; using cached index.", file=sys.stderr)

    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("apps"), list):
            raise RegistryError("Corrupted registry cache.")
        return data
    except (OSError, json.JSONDecodeError, RegistryError):
        if auto_update:
            data, _ = fetch_registry(source, force=True)
            return data
        raise RegistryError(
            f"Cached registry for '{source.key}' is corrupted. Run 'zpm update'."
        )


def get_package_name(app: dict[str, Any]) -> str:
    dl = app.get("download")
    if isinstance(dl, dict):
        pkg = dl.get("package")
        if isinstance(pkg, str):
            return pkg
    return ""


def resolve_target(
    apps: list[dict[str, Any]], query: str
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Resolve user target by priority: share_code > download.package > title.

    Returns (matched_app, suggestions_if_not_found).
    """
    q = query.strip().lower()
    if not q:
        return None, []

    # 1. share_code exact match
    for app in apps:
        if str(app.get("share_code", "")).lower() == q:
            return app, []

    # 2. download.package exact match
    for app in apps:
        if get_package_name(app).lower() == q:
            return app, []

    # 3. title exact match
    for app in apps:
        if str(app.get("title", "")).lower() == q:
            return app, []

    # 4. fuzzy / substring suggestions
    scored: list[tuple[float, dict[str, Any]]] = []
    for app in apps:
        code = str(app.get("share_code", "")).lower()
        pkg = get_package_name(app).lower()
        title = str(app.get("title", "")).lower()

        best = 0.0
        for field in (code, pkg, title):
            if not field:
                continue
            if q in field:
                best = max(best, 0.85)
            else:
                ratio = difflib.SequenceMatcher(None, q, field).ratio()
                best = max(best, ratio)
        if best >= 0.55:
            scored.append((best, app))

    scored.sort(key=lambda item: (-item[0], str(item[1].get("share_code", ""))))
    return None, [app for _, app in scored[:5]]


def _app_search_blob(app: dict[str, Any]) -> str:
    parts: list[str] = [
        str(app.get("share_code", "")),
        str(app.get("title", "")),
        get_package_name(app),
        str(app.get("summary", "")),
        str(app.get("description", "")),
    ]
    cats = app.get("categories")
    if isinstance(cats, list):
        parts.extend(str(c) for c in cats)
    author = app.get("author")
    if isinstance(author, dict):
        parts.append(str(author.get("display_name", "")))
        parts.append(str(author.get("github", "")))
    i18n = app.get("i18n")
    if isinstance(i18n, dict):
        for loc_data in i18n.values():
            if isinstance(loc_data, dict):
                parts.append(str(loc_data.get("summary", "")))
                parts.append(str(loc_data.get("title", "")))
    return " ".join(parts).lower()


def search_apps(
    apps: list[dict[str, Any]],
    queries: list[str],
    category: str | None = None,
) -> list[dict[str, Any]]:
    """Search apps matching all query terms (AND) and optional category."""
    terms = [q.strip().lower() for q in queries if q.strip()]
    cat_filter = category.strip().lower() if category else None

    results: list[tuple[int, str, dict[str, Any]]] = []
    for app in apps:
        if cat_filter:
            cats = [str(c).lower() for c in (app.get("categories") or [])]
            if not any(cat_filter in c for c in cats):
                continue

        if not terms:
            results.append((10, str(app.get("title", "")).lower(), app))
            continue

        blob = _app_search_blob(app)
        if not all(term in blob for term in terms):
            continue

        code = str(app.get("share_code", "")).lower()
        pkg = get_package_name(app).lower()
        title = str(app.get("title", "")).lower()
        joined = " ".join(terms)

        if code == joined:
            rank = 0
        elif pkg == joined or title == joined:
            rank = 1
        elif any(pkg.startswith(t) or title.startswith(t) or code.startswith(t) for t in terms):
            rank = 2
        elif any(t in pkg or t in title for t in terms):
            rank = 3
        else:
            rank = 4

        results.append((rank, title, app))

    results.sort(key=lambda item: (item[0], item[1]))
    return [app for _, _, app in results]
