"""Unit tests for zpm."""

from __future__ import annotations

import hashlib
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from zpm import cli, config, downloader, dpkg, registry, ui


SAMPLE_REGISTRY = {
    "schema_version": 2,
    "generated_at": "2026-11-29T19:20:03+08:00",
    "registry_id": "cardputerzero-appstore",
    "apps": [
        {
            "share_code": "ZRAD",
            "title": "ZeroRadio",
            "summary": "Pocket radio lab: SDR, scanner",
            "i18n": {
                "zh-CN": {"summary": "掌上无线电实验室：SDR、频段扫描"},
                "en": {"summary": "Pocket radio lab: SDR, scanner"},
            },
            "categories": ["Radio & Comms"],
            "author": {"github": "andreahaku", "display_name": "Andrea"},
            "version": "1.2.0",
            "license": "MIT",
            "source_repo": "https://github.com/andreahaku/zeroradio",
            "download": {
                "type": "deb",
                "package": "zeroradio",
                "url": "https://example.invalid/zeroradio_1.2.0_arm64.deb",
                "sha256": hashlib.sha256(b"fake-zeroradio-deb").hexdigest(),
                "size": 18,
            },
            "depends": "rtl-sdr",
            "permissions": {"additional_hardware": True, "network": False},
            "risk_flags": [],
        },
        {
            "share_code": "ZSUB",
            "title": "ZeroSub",
            "summary": "Sub-GHz, infrared, NFC toolkit",
            "i18n": {
                "zh-CN": {"summary": "Sub-GHz、红外与 NFC 工具箱"},
            },
            "categories": ["RF", "Tools"],
            "author": {"github": "dev", "display_name": "Dev"},
            "version": "0.18.18-rev2",
            "license": "GPL-3.0",
            "download": {
                "type": "deb",
                "package": "zerosub",
                "url": "https://example.invalid/zerosub_0.18.18-rev2_arm64.deb",
                "sha256": hashlib.sha256(b"fake-zerosub-deb").hexdigest(),
                "size": 16,
            },
            "depends": "",
            "permissions": {},
            "risk_flags": ["rf-tx"],
        },
    ],
}


class _FakeHTTPResponse:
    def __init__(self, body: bytes, headers: dict[str, str] | None = None) -> None:
        self._buf = io.BytesIO(body)
        self.headers = headers or {"Content-Length": str(len(body))}

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, *args: object) -> None:
        pass


class ZpmTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self._env_patch = mock.patch.dict(
            os.environ,
            {
                "XDG_CONFIG_HOME": str(self.tmp_path / "config"),
                "XDG_CACHE_HOME": str(self.tmp_path / "cache"),
                "NO_COLOR": "1",
            },
        )
        self._env_patch.start()

    def tearDown(self) -> None:
        self._env_patch.stop()
        self._tmp.cleanup()

    def _seed_cache(self, source_key: str = "github") -> None:
        src = config.resolve_source(source_key)
        cpath = config.registry_cache_path(src)
        mpath = config.meta_cache_path(src)
        cpath.parent.mkdir(parents=True, exist_ok=True)
        cpath.write_text(json.dumps(SAMPLE_REGISTRY), encoding="utf-8")
        mpath.write_text(
            json.dumps({"source": src.key, "url": src.url, "fetched_at": 9999999999}),
            encoding="utf-8",
        )

    def test_source_resolution_and_detection(self) -> None:
        self.assertEqual(config.resolve_source("gh").key, "github")
        self.assertEqual(config.resolve_source("cn").key, "oss")
        self.assertEqual(config.resolve_source("aliyun").key, "oss")
        custom = config.resolve_source("https://mirror.example.com/registry.json")
        self.assertEqual(custom.key, "custom")
        self.assertFalse(custom.is_builtin)
        with self.assertRaises(ValueError):
            config.resolve_source("invalid-source")

        official_cfg = self.tmp_path / "official.json"
        official_cfg.write_text(
            json.dumps({"appstore": {"registry": {"active_region": "CN"}}}),
            encoding="utf-8",
        )
        self.assertEqual(config.detect_default_source_key(official_cfg), "oss")

    def test_target_resolution_priority_and_suggestions(self) -> None:
        apps = SAMPLE_REGISTRY["apps"]
        app, sugg = registry.resolve_target(apps, "zrad")
        self.assertIsNotNone(app)
        self.assertEqual(app["share_code"], "ZRAD")
        self.assertEqual(sugg, [])

        app, _ = registry.resolve_target(apps, "zerosub")
        self.assertEqual(app["share_code"], "ZSUB")

        app, _ = registry.resolve_target(apps, "ZeroRadio")
        self.assertEqual(app["share_code"], "ZRAD")

        app, sugg = registry.resolve_target(apps, "zerorad")
        self.assertIsNone(app)
        self.assertTrue(any(a["share_code"] == "ZRAD" for a in sugg))

    def test_search_multilingual_and_category(self) -> None:
        apps = SAMPLE_REGISTRY["apps"]
        res = registry.search_apps(apps, ["无线电"])
        self.assertEqual([a["share_code"] for a in res], ["ZRAD"])

        res = registry.search_apps(apps, ["toolkit"], category="RF")
        self.assertEqual([a["share_code"] for a in res], ["ZSUB"])

    def test_downloader_sha256_verification(self) -> None:
        payload = b"fake-zeroradio-deb"
        good_sha = hashlib.sha256(payload).hexdigest()
        dest = self.tmp_path / "pkg.deb"

        with mock.patch(
            "urllib.request.urlopen", return_value=_FakeHTTPResponse(payload)
        ):
            out = downloader.download_file(
                "https://example.invalid/pkg.deb",
                dest,
                expected_sha256=good_sha,
                show_progress=False,
            )
        self.assertEqual(out, dest)
        self.assertEqual(dest.read_bytes(), payload)

        bad_dest = self.tmp_path / "bad.deb"
        with mock.patch(
            "urllib.request.urlopen", return_value=_FakeHTTPResponse(b"corrupted")
        ):
            with self.assertRaises(downloader.ChecksumError):
                downloader.download_file(
                    "https://example.invalid/bad.deb",
                    bad_dest,
                    expected_sha256=good_sha,
                    show_progress=False,
                )
        self.assertFalse(bad_dest.exists())

    def test_cli_source_switch_and_list(self) -> None:
        self._seed_cache("oss")
        out = io.StringIO()
        with redirect_stdout(out):
            rc = cli.main(["src", "oss", "--no-update"])
        self.assertEqual(rc, 0)
        self.assertEqual(config.get_active_source().key, "oss")

        out = io.StringIO()
        with redirect_stdout(out):
            rc = cli.main(["source", "--json"])
        self.assertEqual(rc, 0)
        parsed = json.loads(out.getvalue())
        self.assertEqual(parsed["active"], "oss")

    def test_cli_install_upgrade_and_list_with_mocks(self) -> None:
        config.set_active_source(config.resolve_source("github"))
        self._seed_cache("github")

        installed_map = {"zerosub": "0.18.18-rev1"}
        out = io.StringIO()
        with mock.patch("zpm.cli.get_installed_packages", return_value=installed_map), redirect_stdout(out):
            rc = cli.main(["ls", "-u", "--json"])
        self.assertEqual(rc, 0)
        items = json.loads(out.getvalue())
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["share_code"], "ZSUB")
        self.assertEqual(items[0]["status"], "upgradable")

        # Install ZRAD
        fake_deb = b"fake-zeroradio-deb"
        out = io.StringIO()
        with (
            mock.patch("zpm.cli.get_installed_packages", return_value=installed_map),
            mock.patch("zpm.cli.ensure_privileges"),
            mock.patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(fake_deb)),
            mock.patch("zpm.cli.apt_install", return_value=0) as mock_apt,
            redirect_stdout(out),
        ):
            rc = cli.main(["i", "zrad", "-y", "--no-update"])
        self.assertEqual(rc, 0)
        mock_apt.assert_called_once()
        deb_arg = mock_apt.call_args[0][0][0]
        # Cleaned up after successful install
        self.assertFalse(deb_arg.exists())

    def test_cli_install_checks_privileges_before_download(self) -> None:
        config.set_active_source(config.resolve_source("github"))
        self._seed_cache("github")

        out = io.StringIO()
        err = io.StringIO()
        with (
            mock.patch("zpm.cli.get_installed_packages", return_value={}),
            mock.patch("zpm.cli.ensure_privileges", side_effect=dpkg.DpkgError("sudo required")),
            mock.patch("urllib.request.urlopen") as mock_urlopen,
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            rc = cli.main(["i", "zrad", "-y", "--no-update"])
        self.assertEqual(rc, 1)
        self.assertIn("sudo required", err.getvalue())
        mock_urlopen.assert_not_called()

    def test_apt_install_stages_world_readable_deb(self) -> None:
        src_dir = self.tmp_path / "private_cache"
        src_dir.mkdir(mode=0o700)
        src_deb = src_dir / "sample_1.0_arm64.deb"
        src_deb.write_bytes(b"deb-content")
        os.chmod(src_deb, 0o600)

        captured_paths: list[Path] = []
        captured_modes: list[tuple[int, int]] = []

        def fake_run(cmd: list[str], check: bool = False) -> mock.Mock:
            staged = Path(cmd[-1])
            captured_paths.append(staged)
            captured_modes.append(
                (staged.parent.stat().st_mode & 0o777, staged.stat().st_mode & 0o777)
            )
            return mock.Mock(returncode=0)

        with (
            mock.patch("zpm.dpkg._is_root", return_value=True),
            mock.patch("subprocess.run", side_effect=fake_run),
        ):
            rc = dpkg.apt_install([src_deb], yes=True)

        self.assertEqual(rc, 0)
        self.assertEqual(len(captured_paths), 1)
        self.assertNotEqual(captured_paths[0].parent, src_dir)
        self.assertEqual(captured_modes[0], (0o755, 0o644))
        # Staging directory cleaned up after apt_install returns
        self.assertFalse(captured_paths[0].exists())

    def test_ensure_privileges_paths(self) -> None:
        with mock.patch("zpm.dpkg._is_root", return_value=True):
            dpkg.ensure_privileges()

        with (
            mock.patch("zpm.dpkg._is_root", return_value=False),
            mock.patch("shutil.which", return_value=None),
        ):
            with self.assertRaises(dpkg.DpkgError):
                dpkg.ensure_privileges()

        with (
            mock.patch("zpm.dpkg._is_root", return_value=False),
            mock.patch("shutil.which", return_value="/usr/bin/sudo"),
            mock.patch("subprocess.run", return_value=mock.Mock(returncode=0)),
        ):
            dpkg.ensure_privileges()

        with (
            mock.patch("zpm.dpkg._is_root", return_value=False),
            mock.patch("shutil.which", return_value="/usr/bin/sudo"),
            mock.patch("subprocess.run", return_value=mock.Mock(returncode=1)),
            mock.patch("sys.stdin.isatty", return_value=False),
        ):
            with self.assertRaises(dpkg.DpkgError):
                dpkg.ensure_privileges()

    def test_ui_narrow_and_wide_rendering(self) -> None:
        apps = SAMPLE_REGISTRY["apps"]
        installed = {"zeroradio": "1.2.0", "zerosub": "0.18.18-rev1"}
        narrow = ui.render_app_list(apps, installed, lang="zh-CN", width=44, color=ui.Color(False))
        self.assertIn("ZRAD", narrow)
        self.assertIn("[installed]", narrow)
        self.assertIn("[0.18.18-rev1->0.18.18-rev2]", narrow)

        wide = ui.render_app_list(apps, installed, lang="en", width=100, color=ui.Color(False))
        self.assertIn("CODE", wide)
        self.assertIn("upgradable", wide)


if __name__ == "__main__":
    unittest.main()
