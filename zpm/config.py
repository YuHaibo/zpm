"""Configuration and registry source management for zpm."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class SourceInfo:
    key: str
    name: str
    url: str
    aliases: tuple[str, ...] = ()
    is_builtin: bool = True

    @property
    def cache_id(self) -> str:
        if self.is_builtin:
            return self.key
        digest = hashlib.sha256(self.url.encode("utf-8")).hexdigest()[:8]
        return f"custom-{digest}"


BUILTIN_SOURCES: dict[str, SourceInfo] = {
    "github": SourceInfo(
        key="github",
        name="CardputerZero Hub",
        url="https://cardputerzero.github.io/generated/registry.json",
        aliases=("gh", "global"),
        is_builtin=True,
    ),
    "oss": SourceInfo(
        key="oss",
        name="CardputerZero Hub CN",
        url="https://cardputer-zero-repo.oss-cn-shenzhen.aliyuncs.com/packages/cn/registry.json",
        aliases=("cn", "aliyun"),
        is_builtin=True,
    ),
}

_ALIAS_MAP: dict[str, str] = {}
for _key, _src in BUILTIN_SOURCES.items():
    _ALIAS_MAP[_key] = _key
    for _alias in _src.aliases:
        _ALIAS_MAP[_alias] = _key


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    if base:
        return Path(base) / "zpm"
    return Path.home() / ".config" / "zpm"


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME")
    if base:
        return Path(base) / "zpm"
    return Path.home() / ".cache" / "zpm"


def downloads_dir() -> Path:
    return cache_dir() / "downloads"


def config_file_path() -> Path:
    return config_dir() / "config.json"


def registry_cache_path(source: SourceInfo) -> Path:
    return cache_dir() / f"registry-{source.cache_id}.json"


def meta_cache_path(source: SourceInfo) -> Path:
    return cache_dir() / f"meta-{source.cache_id}.json"


def resolve_source(spec: str) -> SourceInfo:
    """Resolve a built-in source name/alias or a custom HTTP(S) URL."""
    cleaned = spec.strip()
    if not cleaned:
        raise ValueError("Source cannot be empty.")

    lowered = cleaned.lower()
    if lowered in _ALIAS_MAP:
        return BUILTIN_SOURCES[_ALIAS_MAP[lowered]]

    if lowered.startswith("http://") or lowered.startswith("https://"):
        return SourceInfo(
            key="custom",
            name="Custom Registry",
            url=cleaned,
            aliases=(),
            is_builtin=False,
        )

    valid = ", ".join(
        f"{k} ({'/'.join(v.aliases)})" if v.aliases else k
        for k, v in BUILTIN_SOURCES.items()
    )
    raise ValueError(f"Unknown source '{spec}'. Valid sources: {valid}, or an https:// URL.")


def detect_default_source_key(official_config_path: Path | None = None) -> str:
    """Detect default source from official CardputerZero AppStore config if available."""
    path = official_config_path or (Path.home() / ".config" / "cardputerzero" / "config.json")
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            region = (
                data.get("appstore", {})
                .get("registry", {})
                .get("active_region", "")
            )
            if isinstance(region, str) and region.strip().upper() == "CN":
                return "oss"
    except (OSError, json.JSONDecodeError, AttributeError):
        pass
    return "github"


def load_config() -> dict[str, Any]:
    path = config_file_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_config(data: dict[str, Any]) -> None:
    path = config_file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def get_active_source(override: str | None = None) -> SourceInfo:
    """Return the active registry source, respecting an optional CLI override."""
    if override:
        return resolve_source(override)

    cfg = load_config()
    src_key = cfg.get("source")
    if src_key == "custom":
        custom_url = cfg.get("custom_url")
        if isinstance(custom_url, str) and custom_url.strip():
            return resolve_source(custom_url)
    elif isinstance(src_key, str) and src_key.strip():
        try:
            return resolve_source(src_key)
        except ValueError:
            pass

    return BUILTIN_SOURCES[detect_default_source_key()]


def set_active_source(source: SourceInfo) -> None:
    cfg = load_config()
    if source.is_builtin:
        cfg["source"] = source.key
        cfg.pop("custom_url", None)
    else:
        cfg["source"] = "custom"
        cfg["custom_url"] = source.url
    save_config(cfg)
