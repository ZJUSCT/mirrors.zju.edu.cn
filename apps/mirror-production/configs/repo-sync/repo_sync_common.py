"""Shared HTTP/path utilities for apt-sync-wrapper.py and yum-sync-wrapper.py."""

from __future__ import annotations

import os
import re
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urljoin, urlsplit

import requests

TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")


class LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            for k, v in attrs:
                if k.lower() == "href" and v:
                    self.hrefs.append(v)


def safe_rel_path(base: Path, rel: str, *, allow_root: bool = False) -> Path:
    cleaned = rel.strip()
    if cleaned in ("", "."):
        if allow_root:
            return base.resolve()
        raise ValueError(f"Empty or root relative path not allowed: {rel!r}")
    if cleaned.startswith("/") or "\\" in cleaned:
        raise ValueError(f"Path must be relative POSIX path: {rel!r}")
    if any(p in ("", ".", "..") for p in PurePosixPath(cleaned).parts):
        raise ValueError(f"Unsafe path segment in {rel!r}")
    base_res = base.resolve()
    target = (base_res / PurePosixPath(cleaned)).resolve()
    if not target.is_relative_to(base_res):
        raise ValueError(f"Path escapes {base_res}: {rel!r}")
    return target


def list_subdirs(sess: requests.Session, url: str, *, allow_missing: bool = False) -> list[str]:
    norm = url.rstrip("/") + "/"
    resp = sess.get(norm, timeout=(15, 30))
    if allow_missing and resp.status_code in (404, 410):
        print(f"Skipping missing directory ({resp.status_code}): {norm}", flush=True)
        return []
    resp.raise_for_status()
    final_url = (resp.url or norm).rstrip("/") + "/"
    base = urlsplit(final_url)
    parser = LinkParser()
    parser.feed(resp.text)
    parser.close()
    names: set[str] = set()
    for raw in parser.hrefs:
        if "#" in raw or "?" in raw or not raw.endswith("/"):
            continue
        target = urlsplit(urljoin(final_url, raw))
        if target.netloc == base.netloc and target.path.startswith(base.path):
            seg = unquote(target.path[len(base.path):]).strip("/")
            if "/" not in seg and TOKEN_RE.fullmatch(seg):
                names.add(seg)
    if not names and not allow_missing:
        raise RuntimeError(f"No subdirectories found at {final_url}")
    return sorted(names)


def download_files(sess: requests.Session, data_dir: Path, specs: list[str], *, dry_run: bool) -> None:
    for spec in specs:
        if ":" not in spec:
            raise ValueError(f"Invalid --file spec (expected <url>:<dest>): {spec!r}")
        url, rel_dest = spec.rsplit(":", 1)
        if not url.startswith(("http://", "https://")):
            raise ValueError(f"Invalid --file URL: {url!r}")
        dest = safe_rel_path(data_dir, rel_dest, allow_root=False)
        if dry_run:
            resp = sess.head(url, timeout=(15, 30), allow_redirects=True)
            if resp.status_code in (405, 501):
                with sess.get(url, timeout=(15, 30), stream=True) as gr:
                    gr.raise_for_status()
            else:
                resp.raise_for_status()
            print(f"[dry-run] file OK: {url} -> {dest}", flush=True)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        resp = sess.get(url, timeout=(15, 60))
        resp.raise_for_status()
        if not resp.content:
            raise RuntimeError(f"Empty response for companion file: {url}")
        tmp = dest.parent / f"._syncing_.{dest.name}"
        try:
            tmp.write_bytes(resp.content)
            os.chmod(tmp, 0o644)
            os.replace(tmp, dest)
        except BaseException:
            if tmp.exists():
                tmp.unlink()
            raise
        print(f"Downloaded companion file: {url} -> {dest}", flush=True)
