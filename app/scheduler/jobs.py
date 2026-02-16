"""APScheduler — periodic sync jobs."""

import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from ..config import settings
from ..database import async_session

logger = logging.getLogger(__name__)
scheduler = AsyncIOScheduler()


async def scheduled_full_sync():
    """Run the full sync pipeline on schedule."""
    from ..services.sync_service import run_full_sync

    logger.info("Scheduled full sync started")
    async with async_session() as db:
        await run_full_sync(db)
    logger.info("Scheduled full sync finished")


def start_scheduler():
    interval = settings.sync_interval_hours
    if interval and interval > 0:
        scheduler.add_job(
            scheduled_full_sync,
            "interval",
            hours=interval,
            id="full_sync",
            replace_existing=True,
        )
        scheduler.start()
        logger.info("Scheduler started: full sync every %d hours", interval)
    else:
        logger.info("Scheduler disabled (sync_interval_hours=%s)", interval)


def stop_scheduler():
    if scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped")
