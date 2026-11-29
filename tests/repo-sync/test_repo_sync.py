"""Unit tests for apt-sync-wrapper.py, yum-sync-wrapper.py, and gen-mirrors.py."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
MIRROR_PROD = REPO_ROOT / "apps" / "mirror-production"
REPO_SYNC_DIR = MIRROR_PROD / "configs" / "repo-sync"
if str(REPO_SYNC_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_SYNC_DIR))


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


apt_sync = load_module("apt_sync_wrapper", REPO_SYNC_DIR / "apt-sync-wrapper.py")
yum_sync = load_module("yum_sync_wrapper", REPO_SYNC_DIR / "yum-sync-wrapper.py")
gen_mirrors = load_module("gen_mirrors", MIRROR_PROD / "gen-mirrors.py")


class FakeResponse:
    def __init__(self, *, status_code: int = 200, content: bytes = b"", json_data=None, url: str = "") -> None:
        self.status_code = status_code
        self._content = content
        self._json = json_data
        self.url = url

    @property
    def text(self) -> str:
        return self._content.decode("utf-8", errors="replace")

    @property
    def content(self) -> bytes:
        return self._content

    def json(self):
        return self._json

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class FakeSession:
    def __init__(self, routes: dict[tuple[str, str], FakeResponse]) -> None:
        self.routes = routes

    def get(self, url: str, params=None, **kwargs):
        resp = self.routes.get(("GET", url), FakeResponse(status_code=404))
        if not resp.url:
            resp.url = url
        return resp

    def head(self, url: str, **kwargs):
        if ("HEAD", url) in self.routes:
            return self.routes[("HEAD", url)]
        if ("GET", url) in self.routes:
            return FakeResponse(status_code=self.routes[("GET", url)].status_code)
        return FakeResponse(status_code=404)


class AptSyncWrapperTests(unittest.TestCase):
    def test_html_and_salsa_discovery_and_excludes(self) -> None:
        deb_csv = (
            b"version,codename,series,created,release,eol,eol-lts,eol-elts\n"
            b"11,Bullseye,bullseye,2019-07-06,2021-08-14,2024-08-14,2026-06-30,\n"
            b"12,Bookworm,bookworm,2021-08-14,2023-06-10,2026-07-11,2028-06-30,\n"
        )
        ubu_csv = (
            b"version,codename,series,created,release,eol,eol-server,eol-esm\n"
            b"22.04 LTS,Jammy,jammy,2021-10-14,2022-04-21,2027-04-21,,\n"
            b"24.04 LTS,Noble,noble,2023-10-12,2024-04-25,2029-04-25,,\n"
        )
        sess = FakeSession({
            ("GET", f"{apt_sync.SALSA_BASE}/debian.csv"): FakeResponse(content=deb_csv),
            ("GET", f"{apt_sync.SALSA_BASE}/ubuntu.csv"): FakeResponse(content=ubu_csv),
            ("GET", apt_sync.MINT_RELEASES_URL): FakeResponse(json_data={"codenames": ["faye", "zena"]}),
            ("GET", "https://apt.example.com/dists/"): FakeResponse(
                url="https://cdn.example.com/mirror/dists/",
                content=(
                    b'<!-- <a href="fake/">fake/</a> -->'
                    b'<script>const s = "<a href=\\"bad/\\">";</script>'
                    b'<a href="?C=N;O=D">Name</a>'
                    b'<a href="bookworm/">bookworm/</a><a href="./buster/">buster/</a><a href="../">../</a>'
                ),
            ),
        })
        self.assertEqual(
            apt_sync.resolve_suites(sess, "https://apt.example.com", ["@html"], ["buster"]),
            ["bookworm"],
        )
        self.assertEqual(
            apt_sync.resolve_suites(sess, "https://apt.example.com", ["@debian", "@ubuntu", "@linuxmint"], ["bullseye"]),
            ["bookworm", "jammy", "noble", "faye", "zena"],
        )
        self.assertEqual(
            apt_sync.resolve_suites(sess, "https://apt.example.com", ["stable", "testing"], []),
            ["stable", "testing"],
        )

    def test_main_sync_delete_and_failure_protection(self) -> None:
        release_body = (
            b"Components: main\nArchitectures: amd64 arm64\nSHA256:\n"
            b" 000 main/binary-amd64/Packages.gz\n 000 main/binary-arm64/Packages.gz\n"
        )
        sess = FakeSession({
            ("GET", "https://apt.example.com/key.gpg"): FakeResponse(content=b"KEYDATA"),
            ("GET", "https://apt.example.com/dists/stable/Release"): FakeResponse(content=release_body),
            ("HEAD", "https://apt.example.com/dists/stable/main/binary-amd64/Packages.gz"): FakeResponse(status_code=200),
            ("HEAD", "https://apt.example.com/dists/stable/main/binary-arm64/Packages.gz"): FakeResponse(status_code=404),
        })
        fake_upstream = mock.MagicMock()
        fake_upstream.apt_mirror.return_value = 0

        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td)
            argv = [
                "apt-sync-wrapper.py",
                "--url=https://apt.example.com",
                f"--data-dir={data_dir}",
                "--dest=sub",
                "--suite=stable",
                "--file=https://apt.example.com/key.gpg:sub/key.gpg",
                "--skip-missing-index",
                "--delete",
            ]
            with mock.patch.object(apt_sync.requests, "Session", return_value=sess), \
                 mock.patch.object(apt_sync, "load_upstream_apt_sync", return_value=fake_upstream), \
                 mock.patch.object(sys, "argv", argv):
                apt_sync.main()

            self.assertEqual((data_dir / "sub" / "key.gpg").read_bytes(), b"KEYDATA")
            fake_upstream.apt_mirror.assert_called_once_with(
                "https://apt.example.com", "stable", "main", "amd64", (data_dir / "sub").resolve(), deb_set={}
            )
            fake_upstream.apt_delete_old_debs.assert_called_once()

            fake_upstream.reset_mock()
            fake_upstream.apt_mirror.return_value = 1
            with mock.patch.object(apt_sync.requests, "Session", return_value=sess), \
                 mock.patch.object(apt_sync, "load_upstream_apt_sync", return_value=fake_upstream), \
                 mock.patch.object(sys, "argv", argv):
                with self.assertRaises(SystemExit) as ctx:
                    apt_sync.main()
                self.assertEqual(ctx.exception.code, 1)
            fake_upstream.apt_delete_old_debs.assert_not_called()

    def test_release_without_components_when_explicit(self) -> None:
        release_body = b"Architectures: amd64\nSHA256:\n 000 extras/binary-amd64/Packages.xz\n"
        sess = FakeSession({
            ("GET", "https://termux.example.com/dists/termux/Release"): FakeResponse(content=release_body),
        })
        with tempfile.TemporaryDirectory() as td:
            argv = [
                "apt-sync-wrapper.py",
                "--url=https://termux.example.com",
                f"--data-dir={td}",
                "--suite=termux",
                "--component=extras",
                "--arch=amd64",
                "--dry-run",
            ]
            with mock.patch.object(apt_sync.requests, "Session", return_value=sess), \
                 mock.patch.object(sys, "argv", argv):
                apt_sync.main()


class YumSyncWrapperTests(unittest.TestCase):
    def test_yum_discovery_and_dnf_invocation(self) -> None:
        repomd = b'<?xml version="1.0"?><repomd xmlns="http://linux.duke.edu/metadata/repo"/>'
        sess = FakeSession({
            ("GET", "https://rpm.example.com/latest/"): FakeResponse(
                content=b'<a href="RHEL_8/">RHEL_8/</a><a href="RHEL_9/">RHEL_9/</a>'
            ),
            ("GET", "https://rpm.example.com/el/9/"): FakeResponse(
                content=b'<a href="x86_64/">x86_64/</a><a href="aarch64/">aarch64/</a>'
            ),
            ("GET", "https://rpm.example.com/latest/RHEL_9/repodata/repomd.xml"): FakeResponse(content=repomd),
            ("GET", "https://rpm.example.com/latest/RHEL_9/repodata/repomd.xml.asc"): FakeResponse(content=b"ASC"),
            ("GET", "https://rpm.example.com/key.pub"): FakeResponse(content=b"PUB"),
        })
        self.assertEqual(yum_sync.expand_os_versions(["8-10", "10"]), ["8", "9", "10"])
        self.assertEqual(
            yum_sync.expand_combos(
                sess,
                "https://rpm.example.com/el/@{os_ver}/@{arch}/",
                {"os_ver": ["9", "10"], "comp": ["default"], "arch": ["@html"]},
            ),
            [
                {"os_ver": "9", "arch": "aarch64", "comp": "default"},
                {"os_ver": "9", "arch": "x86_64", "comp": "default"},
            ],
        )
        with self.assertRaises(ValueError):
            yum_sync.expand_combos(
                sess,
                "https://rpm.example.com/el/@{os_ver}/",
                {"os_ver": ["9"], "comp": ["default"], "arch": ["@html"]},
            )
        with tempfile.TemporaryDirectory() as td, \
             mock.patch.object(sys, "argv", [
                 "yum-sync-wrapper.py",
                 "--url-template=https://rpm.example.com/el/@{os_ver}/@{arch}/",
                 f"--data-dir={td}",
                 "--repo-name=el@{os_ver}-@{arch}",
                 "--os-version=9",
                 "--dry-run",
             ]), \
             self.assertRaises(ValueError):
            yum_sync.main()

        recorded: list[list[str]] = []

        def fake_run(cmd, check=True):
            recorded.append(cmd)
            if cmd[0] == "dnf":
                p_idx = cmd.index("-p")
                (Path(cmd[p_idx + 1]) / "repodata").mkdir(parents=True, exist_ok=True)
            return mock.MagicMock(returncode=0)

        with tempfile.TemporaryDirectory() as td:
            argv = [
                "yum-sync-wrapper.py",
                "--url-template=https://rpm.example.com/latest/RHEL_@{os_ver}/",
                f"--data-dir={td}",
                "--dest=rpm",
                "--repo-name=rudderlatest-RHEL_@{os_ver}",
                "--os-version=@html",
                "--min-os-version=9",
                "--file=https://rpm.example.com/key.pub:rpm/key.pub",
                "--delete",
            ]
            with mock.patch.object(yum_sync.requests, "Session", return_value=sess), \
                 mock.patch.object(yum_sync.subprocess, "run", side_effect=fake_run), \
                 mock.patch.object(sys, "argv", argv):
                yum_sync.main()

            self.assertEqual((Path(td) / "rpm" / "key.pub").read_bytes(), b"PUB")
            self.assertEqual((Path(td) / "rpm" / "rudderlatest-RHEL_9" / "repodata" / "repomd.xml.asc").read_bytes(), b"ASC")
            self.assertEqual(recorded[0][0], "dnf")
            self.assertIn("--norepopath", recorded[0])
            self.assertIn("--download-metadata", recorded[0])
            self.assertIn("--delete", recorded[0])
            self.assertIn("--releasever=9", recorded[0])


class GenMirrorsTests(unittest.TestCase):
    def _entry(self, sync_type: str, key: str, opts: dict, upstream: str = "https://example.com/"):
        return {
            "metadata": {"name": "sample"},
            "info": {"description": "Sample", "upstream": upstream},
            "sync": {"type": sync_type, "interval": "24h", "timeout": "24h", key: opts},
            "storage": {"size": "4Gi"},
            "publish": {"http": {"tier": "small", "replicas": 1}},
        }

    def test_valid_apt_and_yum(self) -> None:
        apt_e = self._entry("apt-sync", "apt_sync", {"suites": ["stable"], "files": [{"url": "https://example.com/k.gpg", "dest": "k.gpg"}]})
        gen_mirrors.validate(apt_e)
        apt_yaml = gen_mirrors.render(apt_e)
        self.assertIn("ustcmirror/apt-sync:latest", apt_yaml)
        self.assertIn("/scripts/apt-sync-wrapper.py", apt_yaml)
        self.assertIn("--suite=stable", apt_yaml)
        self.assertIn("BIND_ADDRESS", apt_yaml)

        yum_e = self._entry("yum-sync", "yum_sync", {"repo_name": "el@{os_ver}", "os_versions": ["8-10"]}, upstream="https://example.com/el@{os_ver}/")
        yum_e["sync"]["ipv6"] = False
        gen_mirrors.validate(yum_e)
        yum_yaml = gen_mirrors.render(yum_e)
        self.assertIn("ustcmirror/yum-sync:latest", yum_yaml)
        self.assertIn("/scripts/yum-sync-wrapper.py", yum_yaml)
        self.assertNotIn("BIND_ADDRESS", yum_yaml)

    def test_s3_sync_preserves_extra_args(self) -> None:
        entry = self._entry(
            "s3", "s3",
            {
                "region": "eu-west-1",
                "extra_args": ["--filter", "+ /apt/**", "--filter", "- **"],
            },
            upstream="s3://bucket/prefix/",
        )
        expected = [
            "sync", ":s3,provider=AWS:bucket/prefix/", "/data/", "--config=/dev/null",
            "--use-server-modtime", "--modify-window=1ns", "--transfers=8",
            "--stats=30s", "--stats-one-line", "--log-level=INFO", "--s3-region=eu-west-1",
            "--s3-use-dual-stack", "--bind=::0", "--filter", "+ /apt/**", "--filter", "- **",
        ]
        gen_mirrors.validate(entry)
        pod = gen_mirrors.yaml.safe_load(gen_mirrors.render(entry))["spec"]["sync"]["podTemplate"]["spec"]
        container = pod["containers"][0]
        self.assertEqual(container["image"], "docker.io/rclone/rclone:latest")
        self.assertEqual(container["command"], ["rclone"])
        self.assertEqual(container["args"], expected)

    def test_invalid_rejected(self) -> None:
        bad = [
            self._entry("apt-sync", "apt_sync", {"suites": ["stable"]}, upstream="rsync://example.com/x"),
            self._entry("apt-sync", "apt_sync", {"suites": []}),
            self._entry("apt-sync", "apt_sync", {"suites": ["stable"], "files": [{"url": "https://example.com/k", "dest": "../bad"}]}),
            self._entry("yum-sync", "yum_sync", {"repo_name": "../bad"}),
        ]
        for entry in bad:
            with self.assertRaises(SystemExit):
                gen_mirrors.validate(entry)



if __name__ == "__main__":
    unittest.main()
