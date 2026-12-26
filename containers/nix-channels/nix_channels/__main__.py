import asyncio
import logging
import sys
from concurrent.futures import ThreadPoolExecutor

from curl_cffi import CurlHttpVersion, CurlOpt
from curl_cffi.requests import AsyncSession

from .channels import ChannelStatus, sync_channels
from .config import RELEASES_DIR, STORE_DIR, StoreHash, SyncConfig
from .gc import garbage_collect
from .narinfo import NarInfoCache, scan_store_dir
from .store import sync_stores

logger = logging.getLogger(__name__)


async def main() -> int:
    cfg = SyncConfig()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s [%(module)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    asyncio.get_running_loop().set_default_executor(
        ThreadPoolExecutor(max_workers=max(32, cfg.query_threads + cfg.threads))
    )
    (cfg.working_dir / RELEASES_DIR).mkdir(parents=True, exist_ok=True)
    (cfg.working_dir / STORE_DIR / "nar").mkdir(parents=True, exist_ok=True)
    async with (
        AsyncSession(
            max_clients=cfg.threads,
            http_version=CurlHttpVersion.V1_1,
            discard_cookies=True,
        ) as client,
        AsyncSession(
            max_clients=cfg.query_threads,
            http_version=CurlHttpVersion.V2TLS,
            discard_cookies=True,
            curl_options={CurlOpt.PIPEWAIT: 1},
        ) as query_client,
    ):
        channel_results = await sync_channels(cfg, client)
        channels = [
            channel
            for channel, status in channel_results.items()
            if status is ChannelStatus.STAGED
        ]
        channels_ok = all(
            status is not ChannelStatus.FAILED for status in channel_results.values()
        )
        stores_ok = True
        cache: NarInfoCache | None = None
        present: set[StoreHash] | None = None
        if channels or cfg.delete_old:
            present = await asyncio.to_thread(
                scan_store_dir, cfg.working_dir / STORE_DIR
            )
            cache = await asyncio.to_thread(NarInfoCache.load, cfg.working_dir, present)
        if channels and cache is not None and present is not None:
            stores_ok = await sync_stores(
                channels, cfg, cache, present, client, query_client
            )
            await asyncio.to_thread(cache.save, cfg.working_dir)
    gc_ok = True
    if cfg.delete_old and cache is not None:
        if stores_ok:
            gc_ok = garbage_collect(cfg, cache, present=present)
            cache.save(cfg.working_dir)
        else:
            logger.warning(
                "Skipping GC because binary cache sync failed; keeping downloaded files"
            )
    return 0 if channels_ok and stores_ok and gc_ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
