# zpm (Zero Package Manager)

A lightweight, zero-dependency command-line client for the official **M5Stack Cardputer Zero** App Store.

`zpm` works like `apt` for Cardputer Zero store apps: search, inspect, install, upgrade, and remove `.deb` packages directly by their 4-character `share_code` or Debian package name, with built-in switching between the official **GitHub** and **Aliyun OSS** registries.

## Features

- **Minimal typing**: Case-insensitive 4-character share codes and short command aliases (`src`, `up`, `s`, `i`, `rm`, `ls`, `ug`).
- **Dual official registries**: Built-in support for `github` (CardputerZero Hub) and `oss` (CardputerZero Hub CN on Aliyun OSS), plus custom registry URLs. Auto-detects the region configured in the official GUI store on first run.
- **Zero external dependencies**: Written in pure Python 3 standard library.
- **Native APT/DPKG integration**: Uses `dpkg-query`, `dpkg --compare-versions`, and `apt-get` directly so system dependencies and package state stay fully in sync.
- **Verified downloads**: Enforces `sha256` verification on every `.deb` before installation.
- **Narrow-screen friendly**: Automatically switches between wide tables (SSH) and compact 2-line layouts (< 72 columns) for Cardputer Zero's onboard terminal, with CJK width-aware truncation.
- **Zsh completion**: Dynamic completion for subcommands, share codes, and package names from the local registry cache.

## Installation

### Option 1: Install from `.deb` package (Recommended)

Download the latest `.deb` from [GitHub Releases](https://github.com/YuHaibo/zpm/releases) and install with `apt`:

```bash
sudo apt install ./zpm_0.1.0_all.deb
```

Uninstall anytime via:

```bash
sudo apt remove zpm
```

### Option 2: Install from source

```bash
git clone https://github.com/YuHaibo/zpm.git
cd zpm
bash scripts/install.sh
```

### Option 3: Deploy over SSH from a dev machine

```bash
bash scripts/deploy.sh pi@<cardputer-ip>
```

## Quick Start

```bash
# View or switch registry source (github / oss)
zpm source
zpm src oss
zpm src github

# Refresh the local registry cache
zpm update

# Search apps (supports English and Chinese queries)
zpm s cc1101
zpm s radio

# Show detailed app info
zpm info zrad

# Install one or more apps by share code, package name, or title
zpm i zsub rfhm
zpm i zsub -y

# List installed, upgradable, or all store apps
zpm ls
zpm ls -u
zpm ls -a -c Radio

# Upgrade installed store apps
zpm upgrade

# Remove installed apps
zpm rm zerosdr
zpm rm zerosdr --purge

# Clean cached .deb files (or --all to also clear registry caches)
zpm clean
zpm clean --all
```

## Command Reference

| Command | Alias | Description |
| --- | --- | --- |
| `zpm source [name\|url]` | `src` | Show or switch registry source (`github`, `oss`, `gh`, `cn`, `aliyun`, or custom URL) |
| `zpm update` | `up` | Force refresh the active registry index cache |
| `zpm search <query...>` | `s` | Search by share code, title, package name, summary, or category |
| `zpm info <target>` | `show` | Show version, size, dependencies, permissions, and install status |
| `zpm install <target...>` | `i` | Download, verify SHA256, and install one or more apps |
| `zpm remove <target...>` | `rm` | Remove one or more installed apps (`--purge` supported) |
| `zpm list` | `ls` | List apps (`-i/--installed` default, `-u/--upgradable`, `-a/--all`, `-c/--category`) |
| `zpm upgrade [target...]` | `ug` | Upgrade all or selected installed store apps |
| `zpm clean` | - | Delete downloaded `.deb` cache files (`--all` also removes index caches) |

## Global Options

- `--source github|oss|<url>`: Temporarily override the registry source for a single command
- `--lang zh|en|ja`: Override summary display language
- `--json`: Output machine-readable JSON
- `--no-color`: Disable ANSI color output
- `--no-update`: Use local cache only without network requests
- `-y, --yes`: Pass `-y` to `apt-get`

## Official Registry Sources

| Key | Aliases | Name | Registry URL |
| --- | --- | --- | --- |
| `github` | `gh`, `global` | CardputerZero Hub | `https://cardputerzero.github.io/generated/registry.json` |
| `oss` | `cn`, `aliyun` | CardputerZero Hub CN | `https://cardputer-zero-repo.oss-cn-shenzhen.aliyuncs.com/packages/cn/registry.json` |

## Building the `.deb` Package

Requires `dpkg-deb` (available on Debian/Ubuntu/Raspberry Pi OS, or via `brew install dpkg` on macOS):

```bash
bash scripts/build-deb.sh
# Output: dist/zpm_<version>_all.deb
```

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

This project is licensed under the [MIT License](LICENSE).
