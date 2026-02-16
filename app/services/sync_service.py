"""Sync engine — orchestrates feed import, upload, price/stock sync."""

import logging
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from ..models.sync_task import SyncTask

logger = logging.getLogger(__name__)


async def _create_task(db: AsyncSession, task_type: str) -> SyncTask:
    task = SyncTask(type=task_type, status="running", started_at=datetime.utcnow())
    db.add(task)
    await db.flush()
    return task


async def _finish_task(db: AsyncSession, task: SyncTask, stats: dict):
    task.status = "failed" if stats.get("error") else "completed"
    task.total_items = stats.get("total", stats.get("products_found", 0))
    task.succeeded = stats.get("succeeded", stats.get("products_new", 0))
    task.failed_count = stats.get("failed", 0)
    task.processed = task.succeeded + task.failed_count
    task.error = stats.get("error")
    task.finished_at = datetime.utcnow()
    await db.commit()


# ---- Individual sync steps ----

async def run_scrape(db: AsyncSession, limit: int | None = None):
    """Import products from StripMag XML feed."""
    from ..scrapers.stripmag import StripMagFeedLoader

    task = await _create_task(db, "scrape")
    try:
        loader = StripMagFeedLoader()
        stats = await loader.load_all(db, limit=limit)
        await _finish_task(db, task, stats)
        logger.info("Feed import complete: %s", stats)
    except Exception as exc:
        logger.error("Feed import failed", exc_info=True)
        await _finish_task(db, task, {"error": str(exc)})


async def run_upload(db: AsyncSession):
    """Upload new products to Ozon."""
    from ..ozon.importer import upload_products

    task = await _create_task(db, "upload")
    try:
        stats = await upload_products(db)
        await _finish_task(db, task, stats)
        logger.info("Upload complete: %s", stats)
    except Exception as exc:
        logger.error("Upload failed", exc_info=True)
        await _finish_task(db, task, {"error": str(exc)})


async def run_price_sync(db: AsyncSession):
    """Sync prices to Ozon."""
    from ..ozon.prices import sync_prices

    task = await _create_task(db, "price_update")
    try:
        stats = await sync_prices(db)
        await _finish_task(db, task, stats)
        logger.info("Price sync complete: %s", stats)
    except Exception as exc:
        logger.error("Price sync failed", exc_info=True)
        await _finish_task(db, task, {"error": str(exc)})


async def run_stock_sync(db: AsyncSession):
    """Sync stock quantities to Ozon."""
    from ..ozon.stocks import sync_stocks

    task = await _create_task(db, "stock_update")
    try:
        stats = await sync_stocks(db)
        await _finish_task(db, task, stats)
        logger.info("Stock sync complete: %s", stats)
    except Exception as exc:
        logger.error("Stock sync failed", exc_info=True)
        await _finish_task(db, task, {"error": str(exc)})


async def run_full_sync(db: AsyncSession):
    """Full pipeline: feed import -> upload -> prices -> stocks."""
    task = await _create_task(db, "full_sync")
    total_stats = {"total": 0, "succeeded": 0, "failed": 0}

    try:
        # 1. Import from XML feed
        from ..scrapers.stripmag import StripMagFeedLoader

        loader = StripMagFeedLoader()
        scrape_stats = await loader.load_all(db)
        logger.info("Full sync — feed import: %s", scrape_stats)

        # 2. Upload new products
        from ..ozon.importer import upload_products

        upload_stats = await upload_products(db)
        logger.info("Full sync — upload: %s", upload_stats)

        # 3. Price sync
        from ..ozon.prices import sync_prices

        price_stats = await sync_prices(db)
        logger.info("Full sync — prices: %s", price_stats)

        # 4. Stock sync
        from ..ozon.stocks import sync_stocks

        stock_stats = await sync_stocks(db)
        logger.info("Full sync — stocks: %s", stock_stats)

        total_stats["total"] = (
            scrape_stats.get("products_found", 0)
            + upload_stats.get("total", 0)
            + price_stats.get("total", 0)
            + stock_stats.get("total", 0)
        )
        total_stats["succeeded"] = (
            scrape_stats.get("products_new", 0)
            + upload_stats.get("succeeded", 0)
            + price_stats.get("succeeded", 0)
            + stock_stats.get("succeeded", 0)
        )
        total_stats["failed"] = (
            upload_stats.get("failed", 0)
            + price_stats.get("failed", 0)
            + stock_stats.get("failed", 0)
        )

        await _finish_task(db, task, total_stats)
        logger.info("Full sync complete: %s", total_stats)

    except Exception as exc:
        logger.error("Full sync failed", exc_info=True)
        await _finish_task(db, task, {"error": str(exc)})
