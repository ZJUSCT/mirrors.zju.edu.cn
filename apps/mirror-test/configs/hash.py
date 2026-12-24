#!/usr/bin/env python3
# 1. Select a published image or snapshot from the mirror's JSON index.
# 2. Look up its exact filename in the checksum manifest.
# 3. Check the file size and, for ISOs, test HTTP range requests.
# 4. Let aria2c download and verify the file, then check the archive header.

import argparse
from contextlib import contextmanager
from http.client import HTTPConnection
import json
import os
import re
import subprocess
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

MIB = 1024 * 1024
host = os.environ.get("MIRROR_HOST", "mirrors.zju.edu.cn")
parser = argparse.ArgumentParser()
parser.add_argument("mirror", choices=["deepin-cd", "kali-images", "gentoo", "immortalwrt"])
mirror = parser.parse_args().mirror


@contextmanager
def request(path, *, method="GET", byte_range=None):
    conn = HTTPConnection(host, timeout=60)
    try:
        headers = {"Range": f"bytes={byte_range}"} if byte_range else {}
        conn.request(method, f"/{mirror}/{quote(path)}", headers=headers)
        response = conn.getresponse()
        if response.status != (206 if byte_range else 200):
            raise SystemExit(f"FAIL: {method} {path} returned HTTP {response.status}")
        yield response
    finally:
        conn.close()


def metadata(path):
    with request(path) as response:
        data = response.read(4 * MIB + 1)
    if len(data) > 4 * MIB:
        raise SystemExit(f"FAIL: metadata too large at {path}")
    return data.decode()


def index(directory):
    return json.loads(metadata(f".mirror-index/{directory}"))


def latest_release(directory):
    versions = [
        item["name"] for item in index(directory)
        if item["type"] == "directory" and re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", item["name"])
    ]
    if not versions:
        raise SystemExit(f"FAIL: no numbered release in {directory}")
    return max(versions, key=lambda v: tuple(map(int, v.split("."))))


def select_file():
    if mirror == "deepin-cd":
        directory = f"{latest_release('')}/amd64/"
        suffix = "-amd64.iso"
    elif mirror == "kali-images":
        directory = "kali-weekly/"
        suffix = "-installer-amd64.iso"
    elif mirror == "gentoo":
        directory = "snapshots/"
    else:
        directory = f"releases/{latest_release('releases/')}/targets/armsr/armv8/"

    files = {i["name"]: i["size"] for i in index(directory) if i["type"] == "file"}
    if mirror == "gentoo":
        name = max((n for n in files if re.fullmatch(r"gentoo-[0-9]{8}\.tar\.xz", n)), default=None)
        manifest, algorithm, limit = f"{name}.md5sum", "md5", 128 * MIB
    elif mirror == "immortalwrt":
        name = min((n for n in files if n.endswith(".img.gz")), key=files.get, default=None)
        manifest, algorithm, limit = "sha256sums", "sha-256", 10 * MIB
    else:
        name = next((n for n in sorted(files) if n.endswith(suffix)), None)
        manifest, algorithm, limit = "SHA256SUMS", "sha-256", 12 * 1024 * MIB

    if not name or manifest not in files or "/" in name:
        raise SystemExit(f"FAIL: missing artifact or checksum file in {directory}")
    if not 0 < files[name] <= limit:
        raise SystemExit(f"FAIL: unexpected size for {name}: {files[name]} bytes")
    return directory, name, files[name], manifest, algorithm


def download(path, size, checksum):
    with TemporaryDirectory() as directory:
        result = subprocess.run([
            "/tools/aria2c", "--no-conf", "--enable-color=false", "--check-integrity=true", f"--checksum={checksum}",
            "--split=4", "--max-connection-per-server=4", "--min-split-size=1M",
            "--file-allocation=none", "--connect-timeout=15", "--timeout=60",
            "--max-tries=2", "--retry-wait=3", "--summary-interval=10",
            "--follow-torrent=false", "--follow-metalink=false",
            f"--dir={directory}", "--out=artifact", f"http://{host}/{mirror}/{quote(path)}",
        ])
        if result.returncode:
            raise SystemExit(f"FAIL: aria2c exited with status {result.returncode}")
        artifact = Path(directory) / "artifact"
        if artifact.stat().st_size != size:
            raise SystemExit(f"FAIL: expected {size} bytes after download")
        if path.endswith(".tar.xz"):
            with tarfile.open(artifact, "r:xz") as archive:
                print(f"First tar entry: {archive.next().name}")
        if path.endswith(".img.gz"):
            with artifact.open("rb") as image:
                if image.read(2) != b"\x1f\x8b":
                    raise SystemExit("FAIL: invalid gzip header")


print(f"[1] Select an artifact on {host}/{mirror}")
directory, name, size, manifest, algorithm = select_file()
path = directory + name
print(f"[2] Find {name} in {directory}{manifest}")
hex_length = {"md5": 32, "sha-256": 64}[algorithm]
pattern = rf"^([a-fA-F0-9]{{{hex_length}}}) [ *]{re.escape(name)}$"
matches = re.findall(pattern, metadata(directory + manifest), re.M)
if len(matches) != 1:
    raise SystemExit(f"FAIL: expected one {algorithm} entry for {name}")
expected = matches[0].lower()

print(f"[3] Check HTTP metadata for {path} ({size} bytes)")
with request(path, method="HEAD") as response:
    if response.getheader("Content-Length") != str(size):
        raise SystemExit(f"FAIL: expected {size} bytes, got {response.getheader('Content-Length')}")
if name.endswith(".iso"):
    with request(path, byte_range="32769-32773") as response:
        if response.getheader("Content-Range") != f"bytes 32769-32773/{size}" or response.read(6) != b"CD001":
            raise SystemExit("FAIL: incorrect ISO identifier or byte range")

print(f"[4] Verify the full download against {algorithm}={expected}")
download(path, size, f"{algorithm}={expected}")
print(f"==== E2E PASS ({mirror}, {name}, {host}) ====")
