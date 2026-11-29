#!/usr/bin/env python3
"""Thin CLI wrapper around dnf reposync."""

from __future__ import annotations

import argparse
import fnmatch
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit

import requests
from repo_sync_common import download_files, list_subdirs, safe_rel_path


def expand_os_versions(raw_items: list[str]) -> list[str]:
    out: list[str] = []
    for item in raw_items:
        if re.fullmatch(r"[0-9]+-[0-9]+", item):
            lo, hi = item.split("-", 1)
            out.extend(str(n) for n in range(int(lo), int(hi) + 1))
        else:
            out.append(item)
    return list(dict.fromkeys(out))


def expand_combos(
    sess: requests.Session,
    url_template: str,
    raw_dims: dict[str, list[str]],
    *,
    min_os_version: int | None = None,
    exclude_os_versions: list[str] | None = None,
) -> list[dict[str, str]]:
    parsed = urlsplit(url_template)
    segments = [s for s in parsed.path.strip("/").split("/") if s]
    exclude_os = exclude_os_versions or []

    # Expand dimensions in URL path order so parent segments are bound before @html children.
    dim_idx = {
        k: next((i for i, s in enumerate(segments) if f"@{{{k}}}" in s), None)
        for k in ("os_ver", "comp", "arch")
    }
    order = sorted(dim_idx, key=lambda k: (dim_idx[k] is None, dim_idx[k] or 0))

    combos: list[dict[str, str]] = [{}]
    for key in order:
        raw_vals = raw_dims[key]
        use_html, explicit = "@html" in raw_vals, [v for v in raw_vals if v != "@html"]
        idx = dim_idx[key]
        if use_html and idx is None:
            raise ValueError(f"@html specified for {key}, but @{{{key}}} not in url_template")

        next_combos: list[dict[str, str]] = []
        for combo in combos:
            vals = list(explicit)
            if use_html:
                assert idx is not None
                bound = [
                    re.sub(r"@\{([a-z_]+)\}", lambda m, c=combo: c.get(m.group(1), m.group(0)), s)
                    for s in segments[: idx + 1]
                ]
                parent_segs, cur_seg = bound[:-1], bound[-1]
                if any("@{" in s for s in parent_segs) or "@{" in cur_seg.replace(f"@{{{key}}}", ""):
                    raise ValueError(f"Unbound placeholder before or alongside @html {key} in {url_template}")
                parent_url = f"{parsed.scheme}://{parsed.netloc}/" + ("/".join(parent_segs) + "/" if parent_segs else "")
                seg_rx = re.compile("^" + re.escape(cur_seg).replace(re.escape(f"@{{{key}}}"), r"(.+)") + "$")
                vals.extend(
                    m.group(1)
                    for d in list_subdirs(sess, parent_url, allow_missing=True)
                    if (m := seg_rx.fullmatch(d))
                )

            vals = list(dict.fromkeys(vals))
            if key == "os_ver":
                vals = [
                    v for v in vals
                    if (min_os_version is None or (v.isdigit() and int(v) >= min_os_version))
                    and not any(fnmatch.fnmatchcase(v, p) for p in exclude_os)
                ]
            next_combos.extend({**combo, key: v} for v in vals)

        if not next_combos:
            raise RuntimeError(f"No values resolved for {key} in {url_template}")
        combos = next_combos

    return combos


def main() -> None:
    parser = argparse.ArgumentParser(description="Thin YUM/DNF sync wrapper around dnf reposync")
    parser.add_argument("--url-template", required=True, help="Baseurl template with @{os_ver}/@{comp}/@{arch}")
    parser.add_argument("--dest", default=".", help="Relative base directory under --data-dir")
    parser.add_argument("--data-dir", type=Path, default=Path("/data"), help="Root data directory")
    parser.add_argument("--repo-name", required=True, help="Relative repo dir template under --dest")
    parser.add_argument("--os-version", action="append", dest="os_versions", help="OS version, range (e.g. 8-10), or @html")
    parser.add_argument("--min-os-version", type=int, default=None, help="Minimum numeric os_ver")
    parser.add_argument("--exclude-os-version", action="append", default=[], help="Glob pattern to exclude os_ver")
    parser.add_argument("--component", action="append", dest="components", help="Component or @html")
    parser.add_argument("--arch", action="append", dest="arches", help="Architecture or @html")
    parser.add_argument("--file", action="append", default=[], dest="files", help="Companion file <url>:<dest>")
    parser.add_argument("--delete", action=argparse.BooleanOptionalAction, default=False, help="Pass --delete to dnf reposync")
    parser.add_argument("--createrepo", action="store_true", help="Run createrepo_c instead of --download-metadata")
    parser.add_argument("--pass-arch", action="store_true", help="Pass --arch to dnf reposync")
    parser.add_argument("--releasever", default=None, help="Explicit dnf --releasever override")
    parser.add_argument("--dry-run", action="store_true", help="Probe repomd.xml without running dnf")
    args = parser.parse_args()

    dest_dir = safe_rel_path(args.data_dir, args.dest, allow_root=True)
    sess = requests.Session()
    download_files(sess, args.data_dir, args.files, dry_run=args.dry_run)

    templates_text = f"{args.url_template}\n{args.repo_name}"
    raw_dims = {
        "os_ver": expand_os_versions(args.os_versions) if args.os_versions else None,
        "comp": args.components or None,
        "arch": args.arches or None,
    }
    for key, opt in (("os_ver", "--os-version"), ("comp", "--component"), ("arch", "--arch")):
        if (f"@{{{key}}}" in templates_text or (key == "arch" and args.pass_arch)) and not raw_dims[key]:
            raise ValueError(f"{opt} is required when @{{{key}}} or --pass-arch is used")

    combos = expand_combos(
        sess,
        args.url_template,
        {k: v or [""] for k, v in raw_dims.items()},
        min_os_version=args.min_os_version,
        exclude_os_versions=args.exclude_os_version,
    )

    if not args.dry_run:
        dest_dir.mkdir(parents=True, exist_ok=True)
        Path("/tmp/dnf-cache").mkdir(parents=True, exist_ok=True)
        Path("/tmp/dnf-ir").mkdir(parents=True, exist_ok=True)
        Path("/tmp/createrepo-cache").mkdir(parents=True, exist_ok=True)

    synced = 0
    failed: list[str] = []
    seen: set[tuple[str, str]] = set()

    for bindings in combos:
        os_ver = bindings["os_ver"]
        arch = bindings["arch"]
        baseurl = args.url_template.rstrip("/")
        repo_name = args.repo_name
        for k, v in bindings.items():
            baseurl = baseurl.replace(f"@{{{k}}}", v)
            repo_name = repo_name.replace(f"@{{{k}}}", v)
        repo_dir = safe_rel_path(dest_dir, repo_name, allow_root=False)
        if (str(repo_dir), baseurl) in seen:
            continue
        seen.add((str(repo_dir), baseurl))

        probe = sess.get(f"{baseurl}/repodata/repomd.xml", timeout=(15, 30))
        if probe.status_code in (404, 410):
            print(f"Skipping unavailable repomd ({probe.status_code}): {baseurl}", flush=True)
            continue
        probe.raise_for_status()
        if not ET.fromstring(probe.content).tag.endswith("repomd"):
            raise RuntimeError(f"Invalid repomd XML at {baseurl}")

        synced += 1
        if args.dry_run:
            print(f"[dry-run] yum repo: {baseurl} -> {repo_dir}", flush=True)
            continue

        repo_dir.mkdir(parents=True, exist_ok=True)
        repo_id = re.sub(r"[^A-Za-z0-9._-]", "-", repo_name.strip("/")) or "repo"
        conf_path = Path(f"/tmp/dnf-{repo_id}.conf")
        conf_lines = [
            "[main]",
            "reposdir=/dev/null",
            "plugins=1",
            "keepcache=0",
            "cachedir=/tmp/dnf-cache",
            "logdir=/tmp/dnf-cache",
            "persistdir=/tmp/dnf-cache",
            "skip_if_unavailable=0",
        ]
        if os.environ.get("BIND_ADDRESS") == "::":
            conf_lines.append("ip_resolve=6")
        conf_lines.extend([
            "",
            f"[{repo_id}]",
            f"name={repo_id}",
            f"baseurl={baseurl}/",
            "repo_gpgcheck=0",
            "gpgcheck=0",
            "enabled=1",
            "skip_if_unavailable=0",
        ])
        conf_path.write_text("\n".join(conf_lines) + "\n", encoding="utf-8")
        relver = args.releasever or (os_ver if os_ver.isdigit() else "0")
        cmd = [
            "dnf", "--installroot=/tmp/dnf-ir", f"--releasever={relver}",
            "-c", str(conf_path), "reposync", "--norepopath", "--remote-time",
            "-p", str(repo_dir), f"--repoid={repo_id}",
        ]
        if args.delete:
            cmd.append("--delete")
        if not args.createrepo:
            cmd.append("--download-metadata")
        if args.pass_arch:
            cmd.extend(["--arch", arch])

        print(f"Syncing YUM repo {repo_id} from {baseurl} -> {repo_dir}", flush=True)
        try:
            subprocess.run(cmd, check=True)
            if not args.createrepo:
                asc = sess.get(f"{baseurl}/repodata/repomd.xml.asc", timeout=(15, 30))
                if asc.status_code == 200 and asc.content:
                    asc_path = repo_dir / "repodata" / "repomd.xml.asc"
                    tmp = asc_path.parent / "._syncing_.repomd.xml.asc"
                    tmp.write_bytes(asc.content)
                    os.chmod(tmp, 0o644)
                    os.replace(tmp, asc_path)
            else:
                shutil.rmtree(repo_dir / ".repodata", ignore_errors=True)
                subprocess.run(
                    ["createrepo_c", "--update", "-c", "/tmp/createrepo-cache", "-o", str(repo_dir), str(repo_dir)],
                    check=True,
                )
        except (subprocess.SubprocessError, OSError, requests.RequestException) as exc:
            print(f"ERROR syncing {repo_id} ({baseurl}): {exc}", file=sys.stderr, flush=True)
            failed.append(repo_name)

    if synced == 0 or failed:
        print(f"ERROR: YUM sync failed (synced={synced}, failed={failed})", file=sys.stderr, flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
