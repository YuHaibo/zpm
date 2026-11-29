# zpm (Zero Package Manager) Design Document

> A command-line client for the official **M5Stack Cardputer Zero** App Store, inspired by `apt`, supporting search, installation, removal, inspection, and upgrades via 4-character share codes (`share_code`) or Debian package names.

---

## 1. Background & Goals

Operating the built-in graphical App Store on Cardputer Zero's physical mini keyboard can be cumbersome. The official store (`https://cardputer.cc`) maintains a well-structured static index (`registry.json`) where every app is a standard `.deb` package with a unique 4-character `share_code`, Debian package name, and `sha256` checksum.

**Design Goals:**
- **Minimal input**: Tailored for Cardputer Zero's physical keyboard and narrow onboard terminal (compact output for 320×170 screens), case-insensitive share codes, and short aliases (e.g., `zpm i zsub`).
- **Zero external dependencies**: Implemented purely with Python 3's standard library.
- **Seamless APT integration**: Delegates installation, removal, and version comparison directly to `apt-get`, `dpkg-query`, and `dpkg --compare-versions`, keeping system dependencies and state consistent.
- **Security**: Enforces `sha256` verification on every downloaded `.deb` before installation; aborts and removes temporary files on mismatch.

---

## 2. Target Environment

- **Device**: M5Stack Cardputer Zero (Raspberry Pi Compute Module 0, `arm64`)
- **OS**: Raspberry Pi OS / Debian 13 (`trixie`)
- **Python**: System Python 3 (3.10+, 3.13 on Debian 13)
- **Privileges**: Standard user with `sudo` (invoked only for `apt-get install/remove/purge`)

---

## 3. Upstream Registries & Schema

### 3.1 Official Dual-Source Support
The official graphical store (`M5CardputerZero-AppStore`) ships with two synchronized static registries sharing `schema_version: 2`, identical app lists, and identical `sha256` checksums, differing only in index and `.deb` host endpoints:

| Source Key | Aliases | Name | Registry Index URL | `.deb` Download Host |
| --- | --- | --- | --- | --- |
| `github` | `gh`, `global` | CardputerZero Hub | `https://cardputerzero.github.io/generated/registry.json` (alias of `https://cardputer.cc/generated/registry.json`) | `https://github.com/CardputerZero/packages/releases/download/apt-pool/...` |
| `oss` | `cn`, `aliyun` | CardputerZero Hub CN | `https://cardputer-zero-repo.oss-cn-shenzhen.aliyuncs.com/packages/cn/registry.json` | `https://cardputer-zero-repo.oss-cn-shenzhen.aliyuncs.com/packages/pool/main/...` |

- **Default source detection**: On first run without an explicit `zpm` config, checks `~/.config/cardputerzero/config.json` (`appstore.registry.active_region`). Defaults to `oss` when `CN`, otherwise `github`.

### 3.2 Top-Level Schema (`schema_version: 2`)
```json
{
  "schema_version": 2,
  "generated_at": "2026-11-29T19:20:03+08:00",
  "registry_id": "cardputerzero-appstore",
  "device_targets": ["CardputerZero"],
  "i18n": {
    "default_locale": "en",
    "fallback_locale": "en",
    "supported_locales": ["zh-CN", "en", "ja"]
  },
  "apps": []
}
```

### 3.3 Local Configuration & Per-Source Cache
- **Config directory**: `${XDG_CONFIG_HOME:-~/.config}/zpm/`
  - `config.json`: Persists the active source (`{"source": "oss"}` or `{"source": "custom", "custom_url": "https://..."}`).
- **Cache directory**: `${XDG_CACHE_HOME:-~/.cache}/zpm/`
  - `registry-<source>.json`: Per-source registry cache (e.g., `registry-github.json`, `registry-oss.json`) so download URLs never collide when switching sources.
  - `meta-<source>.json`: Per-source metadata (`fetched_at`, `url`, `etag`, `last_modified`).
  - `downloads/`: Temporary `.deb` download directory (cleaned after successful install unless `--keep-cache` is passed).
- **Cache TTL**: 6 hours by default. Automatically fetches if missing; refreshes silently on expiration (falling back to cached data on transient network errors). Supports `--no-update` for offline operation.

---

## 4. CLI Design

### 4.1 Commands

| Command | Alias | Description | Example |
| --- | --- | --- | --- |
| `zpm source [name\|url]` | `src` | Show or switch registry source (`github` / `oss` / custom URL) | `zpm src oss` |
| `zpm update` | `up` | Force refresh local registry index cache | `zpm update` |
| `zpm search <query...>` | `s` | Search by share code, title, package, summary, or category | `zpm s cc1101` |
| `zpm info <target>` | `show` | Show details, version, dependencies, permissions, and status | `zpm info zrad` |
| `zpm install <target...>` | `i` | Install one or more apps | `zpm i zsub rfhm` |
| `zpm remove <target...>` | `rm` | Remove one or more installed apps (`--purge` supported) | `zpm rm zerosdr` |
| `zpm list` | `ls` | List apps (`-i/--installed` default, `-u/--upgradable`, `-a/--all`, `-c/--category`) | `zpm ls -i` |
| `zpm upgrade [target...]` | `ug` | Upgrade all or specified installed store apps | `zpm upgrade` |
| `zpm clean` | - | Remove downloaded `.deb` cache files (`--all` also clears index caches) | `zpm clean` |

### 4.2 Global Options
- `-y, --yes`: Pass `-y` to `apt-get`
- `--source github|oss|<url>`: Temporarily override the registry source for one invocation
- `--lang zh|en|ja`: Override summary language
- `--json`: Output JSON
- `--no-color`: Disable ANSI colors (auto-disabled when stdout is not a TTY)
- `--no-update`: Disable automatic network refresh

### 4.3 Target Resolution Priority
Case-insensitive exact match in order:
1. `share_code` (e.g., `zsub` → `ZSUB`)
2. `download.package` (e.g., `zerosub`)
3. `title` (e.g., `ZeroSub`)
4. If unmatched, return fuzzy/substring suggestions.

---

## 5. Core Workflows

1. **Install (`zpm install`)**: Load cache → resolve all targets before downloading → skip already up-to-date packages unless `--reinstall` → display summary & `risk_flags` → download `.deb`s with progress bar and retries → verify `sha256` → invoke `sudo apt-get install [-y] <deb...>` → clean temporary `.deb` files.
2. **Status & Upgrade (`zpm list` / `zpm upgrade`)**: Query installed packages via `dpkg-query -W -f='${Package}\t${Version}\t${Status}\n'` → intersect with `download.package` → compare versions via `dpkg --compare-versions <installed> lt <registry>` → batch upgrade outdated apps.
3. **Remove (`zpm remove`)**: Map share code/title to `download.package` (falling back to literal installed Debian package names) → invoke `sudo apt-get remove` (or `purge` with `--purge`).
4. **Source Switching (`zpm source`)**: Normalize aliases (`gh`/`global` → `github`, `cn`/`aliyun` → `oss`), fetch & validate the new source if not cached (or when `-u/--update` is specified), and persist only on success.

---

## 6. Narrow-Screen & Interactive UX

- **Adaptive width**: Reads terminal width via `shutil.get_terminal_size()`. Switches to compact 2-line cards when `< 72` columns and wide tables otherwise, with East Asian wide-character truncation.
- **Zsh completion**: Ships `completions/_zpm` supporting subcommands and dynamic completion of cached `share_code` and `package` names.

---

## 7. Project Layout

```text
zpm/
├── DESIGN.md
├── LICENSE
├── README.md
├── bin/
│   └── zpm
├── zpm/
│   ├── __init__.py
│   ├── cli.py
│   ├── config.py
│   ├── registry.py
│   ├── dpkg.py
│   ├── downloader.py
│   └── ui.py
├── completions/
│   └── _zpm
├── scripts/
│   ├── build-deb.sh
│   ├── install.sh
│   └── deploy.sh
└── tests/
    └── test_zpm.py
```
