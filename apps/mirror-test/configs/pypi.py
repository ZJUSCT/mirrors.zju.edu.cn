#!/usr/bin/env python3
# 1. Select the mirror's PyPI simple index and a test package.
# 2. Install a fresh wheel with pip in a temporary directory.
# 3. Check that pip obtained the wheel from the mirror's package directory.
# 4. Import the installed module and verify its location and version.

from importlib import import_module, metadata
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

host = os.environ.get("MIRROR_HOST", "mirrors.zju.edu.cn")
package = os.environ.get("PKG") or "idna"
base = f"http://{host}/pypi/web"
print(f"[1] Use {base}/simple/ for {package}")

with TemporaryDirectory() as work:
    target = Path(work) / "site"
    report = Path(work) / "report.json"

    print("[2] Install a fresh wheel")
    subprocess.run([
        sys.executable, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check",
        "install", "--index-url", f"{base}/simple/", "--trusted-host", host,
        "--only-binary=:all:", "--no-deps", "--no-cache-dir", "--ignore-installed",
        "--retries", "1", "--timeout", "30", "--target", target, "--report", report,
        package,
    ], check=True)

    print("[3] Check the wheel URL")
    (install,) = json.loads(report.read_text())["install"]
    url = install["download_info"]["url"]
    if not url.startswith(f"{base}/packages/") or not url.endswith(".whl"):
        raise SystemExit(f"FAIL: unexpected wheel URL {url}")

    print("[4] Import the installed package")
    sys.path.insert(0, str(target))
    module = import_module("yaml" if package.lower() == "pyyaml" else package.replace("-", "_"))
    if not Path(module.__file__).resolve().is_relative_to(target):
        raise SystemExit("FAIL: imported a package outside the temporary directory")
    version = metadata.version(package)
    if version != install["metadata"]["version"]:
        raise SystemExit(f"FAIL: installed version {version} differs from the pip report")
    print(f"==== E2E PASS (pypi, {package} {version}, {host}) ====")
