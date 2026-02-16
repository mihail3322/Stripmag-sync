"""REST API — sync task endpoints."""

import xml.etree.ElementTree as ET
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, BackgroundTasks, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..database import get_db, async_session
from ..models.sync_task import SyncTask

router = APIRouter(prefix="/sync", tags=["sync"])


@router.get("/tasks")
async def list_tasks(db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(select(SyncTask).order_by(SyncTask.created_at.desc()).limit(100))
    ).scalars().all()
    return [_task_dict(t) for t in rows]


@router.get("/test-feed")
async def test_feed():
    """Quick test: download StripMag XML feed and count products."""
    try:
        async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
            resp = await client.get(settings.stripmag_feed_url)
            resp.raise_for_status()
            data = resp.content
            root = ET.fromstring(data)
            products = root.findall("product")
            file_date = root.get("FileDate", "?")
            return {
                "ok": True,
                "size_mb": round(len(data) / 1024 / 1024, 1),
                "products": len(products),
                "file_date": file_date,
            }
    except Exception as e:
        return {"ok": False, "error": str(e)}


@router.post("/scrape")
async def launch_scrape(
    background_tasks: BackgroundTasks,
    limit: Optional[int] = Query(None, ge=1, description="Import only first N products"),
):
    """Import products from StripMag XML feed in background."""
    from ..services.sync_service import run_scrape

    background_tasks.add_task(_run_in_session_with_limit, run_scrape, limit)
    msg = f"Импорт из XML-фида запущен (лимит: {limit})" if limit else "Импорт из XML-фида запущен (все товары)"
    return {"ok": True, "message": msg}


@router.post("/upload")
async def launch_upload(background_tasks: BackgroundTasks):
    """Upload new/changed products to Ozon."""
    from ..services.sync_service import run_upload

    background_tasks.add_task(_run_in_session, run_upload)
    return {"ok": True, "message": "Upload task started"}


@router.post("/prices")
async def launch_price_sync(background_tasks: BackgroundTasks):
    """Sync prices to Ozon."""
    from ..services.sync_service import run_price_sync

    background_tasks.add_task(_run_in_session, run_price_sync)
    return {"ok": True, "message": "Price sync started"}


@router.post("/stocks")
async def launch_stock_sync(background_tasks: BackgroundTasks):
    """Sync stock quantities to Ozon."""
    from ..services.sync_service import run_stock_sync

    background_tasks.add_task(_run_in_session, run_stock_sync)
    return {"ok": True, "message": "Stock sync started"}


@router.post("/full")
async def launch_full_sync(background_tasks: BackgroundTasks):
    """Full pipeline: scrape -> upload -> prices -> stocks."""
    from ..services.sync_service import run_full_sync

    background_tasks.add_task(_run_in_session, run_full_sync)
    return {"ok": True, "message": "Full sync started"}


async def _run_in_session(coro_func):
    """Run an async service function with a fresh DB session."""
    async with async_session() as db:
        await coro_func(db)


async def _run_in_session_with_limit(coro_func, limit: int | None):
    """Run an async service function with a fresh DB session, passing limit."""
    async with async_session() as db:
        await coro_func(db, limit=limit)


def _task_dict(t: SyncTask) -> dict:
    return {
        "id": t.id,
        "type": t.type,
        "status": t.status,
        "total_items": t.total_items,
        "processed": t.processed,
        "succeeded": t.succeeded,
        "failed_count": t.failed_count,
        "error": t.error,
        "started_at": t.started_at.isoformat() if t.started_at else None,
        "finished_at": t.finished_at.isoformat() if t.finished_at else None,
        "created_at": t.created_at.isoformat() if t.created_at else None,
    }
