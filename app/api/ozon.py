"""REST API — Ozon-specific endpoints (status checks, manual actions)."""

import logging
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db, async_session
from ..models.ozon_product import OzonProduct

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ozon", tags=["ozon"])


@router.get("/stats")
async def ozon_stats(db: AsyncSession = Depends(get_db)):
    """Return counts grouped by Ozon sync status."""
    rows = (
        await db.execute(
            select(OzonProduct.status, func.count(OzonProduct.id)).group_by(
                OzonProduct.status
            )
        )
    ).all()
    return {status: count for status, count in rows}


@router.post("/fetch-products")
async def fetch_ozon_products(
    background_tasks: BackgroundTasks,
    limit: Optional[int] = Query(None, ge=1, description="Limit number of products to fetch"),
):
    """Fetch existing products from Ozon account and save to local DB."""
    background_tasks.add_task(_fetch_ozon_products_bg, limit)
    msg = f"Загрузка товаров из Ozon запущена (лимит: {limit})" if limit else "Загрузка всех товаров из Ozon запущена"
    return {"ok": True, "message": msg}


@router.get("/fetched-products")
async def list_fetched_ozon_products(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
):
    """Return paginated list of ozon_products with linked local product info."""
    total = (await db.execute(select(func.count(OzonProduct.id)))).scalar_one()

    stmt = (
        select(OzonProduct)
        .order_by(OzonProduct.updated_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = (await db.execute(stmt)).scalars().all()

    items = []
    for op in rows:
        item = {
            "id": op.id,
            "ozon_product_id": op.ozon_product_id,
            "offer_id": op.offer_id,
            "status": op.status,
            "ozon_category_id": op.ozon_category_id,
            "ozon_name": op.ozon_name,
            "ozon_barcode": op.ozon_barcode,
            "ozon_images": op.ozon_images,
            "ozon_price": op.ozon_price,
            "ozon_stock": op.ozon_stock,
            "last_sync_at": op.last_sync_at.isoformat() if op.last_sync_at else None,
            "last_error": op.last_error,
            "product_id": op.product_id,
            "local_name": op.product.name if op.product else None,
        }
        items.append(item)

    return {"total": total, "page": page, "items": items}


async def _fetch_ozon_products_bg(limit: int | None):
    """Background task: fetch products from Ozon API and upsert into DB."""
    from datetime import datetime
    from ..ozon.client import OzonClient
    from ..models.sync_task import SyncTask

    async with async_session() as db:
        task = SyncTask(type="ozon_fetch", status="running", started_at=datetime.utcnow())
        db.add(task)
        await db.flush()

        try:
            client = OzonClient()
            ozon_items = await client.get_all_products(limit_total=limit)
            await client.close()

            logger.info("Fetched %d products from Ozon", len(ozon_items))

            new_count = 0
            updated_count = 0

            for item in ozon_items:
                ozon_product_id = item.get("id")
                offer_id = item.get("offer_id", "")
                status = item.get("status", {}).get("state", "unknown") if isinstance(item.get("status"), dict) else str(item.get("status", "unknown"))
                category_id = item.get("description_category_id") or item.get("category_id")
                name = item.get("name", "")
                barcode = item.get("barcode", "")
                price = item.get("price", "")
                images = [img for img in (item.get("images") or item.get("primary_image") or [])]
                if isinstance(images, str):
                    images = [images] if images else []

                # Collect stocks
                stock_val = 0
                stocks_data = item.get("stocks", {})
                if isinstance(stocks_data, dict):
                    coming = stocks_data.get("coming", 0)
                    present = stocks_data.get("present", 0)
                    reserved = stocks_data.get("reserved", 0)
                    stock_val = present or 0
                elif isinstance(stocks_data, list):
                    for s in stocks_data:
                        stock_val += s.get("present", 0)

                # Upsert by ozon_product_id
                existing = None
                if ozon_product_id:
                    existing = (
                        await db.execute(
                            select(OzonProduct).where(
                                OzonProduct.ozon_product_id == ozon_product_id
                            )
                        )
                    ).scalar_one_or_none()

                if existing:
                    existing.offer_id = offer_id or existing.offer_id
                    existing.status = status
                    existing.ozon_category_id = category_id
                    existing.ozon_name = name or existing.ozon_name
                    existing.ozon_barcode = barcode or existing.ozon_barcode
                    existing.ozon_images = images or existing.ozon_images
                    existing.ozon_price = price or existing.ozon_price
                    existing.ozon_stock = stock_val
                    existing.last_sync_at = datetime.utcnow()
                    updated_count += 1
                else:
                    new_op = OzonProduct(
                        ozon_product_id=ozon_product_id,
                        offer_id=offer_id,
                        status=status,
                        ozon_category_id=category_id,
                        ozon_name=name,
                        ozon_barcode=barcode,
                        ozon_images=images,
                        ozon_price=price,
                        ozon_stock=stock_val,
                        last_sync_at=datetime.utcnow(),
                    )
                    db.add(new_op)
                    new_count += 1

                if (new_count + updated_count) % 500 == 0:
                    await db.flush()

            task.status = "completed"
            task.total_items = len(ozon_items)
            task.succeeded = new_count + updated_count
            task.processed = new_count + updated_count
            task.finished_at = datetime.utcnow()
            await db.commit()

            logger.info("Ozon fetch complete: %d new, %d updated", new_count, updated_count)

        except Exception as exc:
            logger.error("Ozon fetch failed", exc_info=True)
            task.status = "failed"
            task.error = str(exc)[:500]
            task.finished_at = datetime.utcnow()
            await db.commit()
