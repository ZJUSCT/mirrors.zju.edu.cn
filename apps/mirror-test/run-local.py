#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
# 1. Render the CronJobs with Kustomize.
# 2. Select a test and apply local environment overrides.
# 3. Prepare any shared tools, then run the test in the same client image.
"""Run a mirror test locally. Example: PKG=jq ./run-local.py debian"""

import argparse
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import yaml

root = Path(__file__).resolve().parent
manifests = subprocess.check_output(["kubectl", "kustomize", root])
jobs = {
    obj["metadata"]["name"]: obj["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    for obj in yaml.safe_load_all(manifests)
    if obj["kind"] == "CronJob"
}
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("mirror", choices=sorted(jobs))
pod = jobs[parser.parse_args().mirror]


def docker_command(container, *flags):
    entry, *args = container["command"]
    return [
        "docker", "run", "--rm", *flags, "--entrypoint", entry, container["image"],
        *args, *container.get("args", []),
    ]


(container,) = pod["containers"]
flags = ["-v", f"{root}/configs:/tests:ro,z"]
for env in container["env"]:
    name = env["name"]
    flags.extend(["-e", f"{name}={os.environ.get(name, env['value'])}"])

with TemporaryDirectory() as tools:
    for init in pod.get("initContainers", []):
        subprocess.run(docker_command(
            init, "--network=none", "--user", str(os.getuid()), "-v", f"{tools}:/tools:z"
        ), check=True)
        flags.extend(["-v", f"{tools}:/tools:ro,z"])
    raise SystemExit(subprocess.call(docker_command(container, *flags)))
