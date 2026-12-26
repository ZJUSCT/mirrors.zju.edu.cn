import asyncio
import hashlib
import logging
from pathlib import Path

from curl_cffi.requests import AsyncSession, Response, exceptions as curl_exceptions
from tenacity import (
    RetryCallState,
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from .config import VerificationError, atomic_path
from .narinfo import NarInfo, to_nix32, verify_nar_file

MAX_RETRIES = 5
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
WORKER_ERRORS = (
    OSError,
    ValueError,
    curl_exceptions.RequestException,
    VerificationError,
)

logger = logging.getLogger(__name__)


def is_retryable(exc: BaseException) -> bool:
    # raise_for_status() raises HTTPError with code=0; non-zero codes are
    # transport/protocol errors (e.g. IncompleteRead / PARTIAL_FILE, HTTP2_STREAM).
    if isinstance(exc, curl_exceptions.HTTPError) and exc.code == 0:
        return (
            exc.response is not None
            and exc.response.status_code in RETRYABLE_STATUS_CODES
        )
    return isinstance(exc, curl_exceptions.RequestException | VerificationError)


def log_retry(state: RetryCallState) -> None:
    exc = state.outcome.exception() if state.outcome else None
    url = state.kwargs.get("url") or (state.args[1] if len(state.args) > 1 else "?")
    logger.warning(
        "Retrying (%d/%d) in %.0fs for %s: %r",
        state.attempt_number,
        MAX_RETRIES,
        state.upcoming_sleep,
        url,
        exc,
    )


with_retry = retry(
    retry=retry_if_exception(is_retryable),
    stop=stop_after_attempt(MAX_RETRIES + 1),
    wait=wait_exponential(multiplier=1, min=1, max=16),
    before_sleep=log_retry,
    reraise=True,
)


def _raise_for_non_2xx(res: Response) -> None:
    res.raise_for_status()
    if not 200 <= res.status_code < 300:
        raise curl_exceptions.HTTPError(
            f"HTTP Error {res.status_code}: {res.reason}", 0, res
        )


@with_retry
async def get_text(
    client: AsyncSession,
    url: str,
    params: dict[str, str] | None = None,
) -> str:
    res = await client.get(url, params=params)
    _raise_for_non_2xx(res)
    return res.text


@with_retry
async def get_header(client: AsyncSession, url: str, header: str) -> str:
    async with client.stream("GET", url, allow_redirects=False) as res:
        res.raise_for_status()
        if (val := res.headers.get(header)) is None:
            raise VerificationError(f"Missing {header!r} header from {url}")
        return val


# A cancelled download must wait for the writer before closing the file.
async def _write_batch(f, hasher, chunks):
    def write():
        f.writelines(chunks)
        for chunk in chunks:
            hasher.update(chunk)

    pending = asyncio.get_running_loop().run_in_executor(None, write)
    cancelled = False
    while not pending.done():
        try:
            await asyncio.shield(pending)
        except asyncio.CancelledError:
            cancelled = True
    pending.result()
    if cancelled:
        raise asyncio.CancelledError


@with_retry
async def download(
    client: AsyncSession,
    url: str,
    dest: Path,
    expected_sha256: str | None = None,
    nar_meta: NarInfo | None = None,
) -> None:
    with atomic_path(dest) as tmp:
        async with client.stream(
            "GET",
            url,
            headers={"Accept-Encoding": "identity"},
            accept_encoding=None,
        ) as res:
            _raise_for_non_2xx(res)
            hasher = hashlib.sha256()
            with tmp.open("wb") as f:
                chunks = []
                size = 0
                async for chunk in res.aiter_content():
                    chunks.append(chunk)
                    size += len(chunk)
                    if size >= 4 * 1024 * 1024:
                        await _write_batch(f, hasher, chunks)
                        chunks = []
                        size = 0
                if chunks:
                    await _write_batch(f, hasher, chunks)
            if expected_sha256 is not None and hasher.hexdigest() != expected_sha256:
                raise VerificationError(
                    f"Wrong hash for {url}: expected {expected_sha256}"
                )
            if nar_meta is not None and (
                f"sha256:{to_nix32(hasher.digest())}" != nar_meta.file_hash
                or tmp.stat().st_size != nar_meta.file_size
            ):
                # Recompression can change FileHash/FileSize without changing the NAR.
                await asyncio.to_thread(verify_nar_file, tmp, nar_meta, label=url)
