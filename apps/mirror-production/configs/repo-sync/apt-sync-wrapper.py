#!/usr/bin/env python3
"""Thin CLI wrapper around ustcmirror/apt-sync's apt-sync.py."""

from __future__ import annotations

import argparse
import csv
import fnmatch
import importlib.util
import io
import os
import re
import sys
from pathlib import Path

import requests
from repo_sync_common import download_files, list_subdirs, safe_rel_path

RELEASE_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+/-]*$")
ARCH_NO_PKGIDX = {"dep11", "i18n", "cnf", "neon"}
SALSA_BASE = "https://salsa.debian.org/debian/distro-info-data/-/raw/main"
MINT_RELEASES_URL = "http://packages.linuxmint.com/releases.json"


def fetch_distro_series(sess: requests.Session, distro: str) -> list[str]:
    if distro == "linuxmint":
        resp = sess.get(MINT_RELEASES_URL, timeout=(15, 30))
        resp.raise_for_status()
        values = [str(c).strip() for c in (resp.json().get("codenames") or []) if str(c).strip()]
        if not values:
            raise RuntimeError(f"No codenames found in {MINT_RELEASES_URL}")
        return list(dict.fromkeys(values))
    url = f"{SALSA_BASE}/{distro}.csv"
    resp = sess.get(url, timeout=(15, 30))
    resp.raise_for_status()
    values = list(dict.fromkeys(
        (r.get("series") or "").strip()
        for r in csv.DictReader(io.StringIO(resp.text))
        if (r.get("series") or "").strip()
    ))
    if not values:
        raise RuntimeError(f"No series found in {url}")
    return values


def resolve_suites(sess: requests.Session, base_url: str, raw_suites: list[str], excludes: list[str]) -> list[str]:
    expanded: list[str] = []
    for item in raw_suites:
        if item == "@html":
            expanded.extend(list_subdirs(sess, f"{base_url.rstrip('/')}/dists/"))
        elif item in ("@debian", "@ubuntu", "@linuxmint"):
            expanded.extend(fetch_distro_series(sess, item[1:]))
        else:
            expanded.append(item)
    suites = [s for s in dict.fromkeys(expanded) if not any(fnmatch.fnmatchcase(s, p) for p in excludes)]
    if not suites:
        raise RuntimeError(f"No APT suites resolved for {base_url}")
    return suites


def load_upstream_apt_sync():
    mod_path = os.environ.get("APT_SYNC_MODULE", "/usr/local/lib/tunasync/apt-sync.py")
    spec = importlib.util.spec_from_file_location("ustc_apt_sync", mod_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load upstream apt-sync module at {mod_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> None:
    parser = argparse.ArgumentParser(description="Thin APT sync wrapper")
    parser.add_argument("--url", required=True, help="APT repository base URL")
    parser.add_argument("--dest", default=".", help="Relative destination under --data-dir")
    parser.add_argument("--data-dir", type=Path, default=Path("/data"), help="Root data directory")
    parser.add_argument("--suite", action="append", required=True, help="Suite, @html, @debian, @ubuntu, or @linuxmint")
    parser.add_argument("--exclude-suite", action="append", default=[], help="Glob pattern to exclude suites")
    parser.add_argument("--component", action="append", dest="components", help="Component or @auto")
    parser.add_argument("--arch", action="append", dest="arches", help="Architecture or @auto")
    parser.add_argument("--file", action="append", default=[], dest="files", help="Companion file <url>:<dest>")
    parser.add_argument("--skip-missing-index", action="store_true", help="Skip Release entries whose Packages* 404")
    parser.add_argument("--delete", action=argparse.BooleanOptionalAction, default=False, help="Delete unreferenced .deb packages after full success")
    parser.add_argument("--dry-run", action="store_true", help="Resolve suites and Release targets without syncing")
    args = parser.parse_args()

    base_url = args.url.rstrip("/")
    dest_dir = safe_rel_path(args.data_dir, args.dest, allow_root=True)
    raw_comps = args.components or ["@auto"]
    raw_arches = args.arches or ["@auto"]

    sess = requests.Session()
    download_files(sess, args.data_dir, args.files, dry_run=args.dry_run)
    suites = resolve_suites(sess, base_url, args.suite, args.exclude_suite)
    print(f"APT {base_url} resolved {len(suites)} suites: {suites}", flush=True)

    apt_sync = None if args.dry_run else load_upstream_apt_sync()
    if not args.dry_run:
        dest_dir.mkdir(parents=True, exist_ok=True)

    deb_set: dict[str, int] = {}
    failed: list[tuple[str, str, str]] = []
    synced_targets = 0

    for suite in suites:
        rel = sess.get(f"{base_url}/dists/{suite}/Release", timeout=(15, 30))
        if rel.status_code == 404:
            rel = sess.get(f"{base_url}/dists/{suite}/InRelease", timeout=(15, 30))
        if rel.status_code == 404:
            print(f"Skipping missing suite {suite} at {base_url}", flush=True)
            continue
        rel.raise_for_status()

        fields = dict(re.findall(r"^([A-Za-z][A-Za-z-]*):[ \t]*(.*)$", rel.text, re.MULTILINE))
        for key in ("Components", "Architectures"):
            if key in fields:
                for tok in fields[key].split():
                    if not RELEASE_TOKEN_RE.fullmatch(tok) or ".." in tok.split("/"):
                        raise RuntimeError(f"Unsafe Release {key} token {tok!r} in {suite}")

        if "@auto" in raw_comps:
            if not fields.get("Components"):
                raise RuntimeError(f"Missing Components in Release for @auto: {suite}")
            comps = fields["Components"].split()
        else:
            comps = raw_comps
        if "@auto" in raw_arches:
            if not fields.get("Architectures"):
                raise RuntimeError(f"Missing Architectures in Release for @auto: {suite}")
            arches = fields["Architectures"].split()
        else:
            arches = raw_arches

        for comp in dict.fromkeys(comps):
            for arch in dict.fromkeys(arches):
                marker = f"{comp}/{arch}/" if arch in ARCH_NO_PKGIDX else f"{comp}/binary-{arch}/Packages"
                if marker not in rel.text:
                    continue
                if args.skip_missing_index and arch not in ARCH_NO_PKGIDX and not any(
                    sess.head(f"{base_url}/dists/{suite}/{comp}/binary-{arch}/{idx}", timeout=(10, 15)).status_code == 200
                    for idx in ("Packages", "Packages.xz", "Packages.bz2", "Packages.gz")
                ):
                    print(f"Skipping unavailable index: {suite}/{comp}/{arch}", flush=True)
                    continue
                synced_targets += 1
                if apt_sync is None:
                    print(f"[dry-run] apt target: {base_url} suite={suite} comp={comp} arch={arch} -> {dest_dir}", flush=True)
                elif apt_sync.apt_mirror(base_url, suite, comp, arch, dest_dir, deb_set=deb_set) != 0:
                    failed.append((suite, comp, arch))

    if synced_targets == 0 or failed:
        print(f"ERROR: APT sync failed (targets={synced_targets}, failed={failed})", file=sys.stderr, flush=True)
        sys.exit(1)
    if args.delete and apt_sync is not None:
        apt_sync.apt_delete_old_debs(dest_dir, deb_set, dry_run=False)


if __name__ == "__main__":
    main()
