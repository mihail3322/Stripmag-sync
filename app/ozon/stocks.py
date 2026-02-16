"""Ozon stock sync — update stock quantities for existing products."""

import logging
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.ozon_product import OzonProduct
from ..models.product import Product
from .client import OzonClient, OzonAPIError

logger = logging.getLogger(__name__)

BATCH_SIZE = 100


async def sync_stocks(db: AsyncSession) -> dict:
    """Push current stock quantities from local DB to Ozon."""
    stats = {"total": 0, "succeeded": 0, "failed": 0}

    rows = (
        await db.execute(
            select(OzonProduct, Product)
            .join(Product, OzonProduct.product_id == Product.id)
            .where(OzonProduct.status.in_(["active", "pending", "moderation"]))
            .where(Product.is_active == True)
        )
    ).all()

    stats["total"] = len(rows)
    if not rows:
        return stats

    client = OzonClient()
    try:
        for i in range(0, len(rows), BATCH_SIZE):
            batch = rows[i : i + BATCH_SIZE]
            stocks = []

            for ozon_prod, product in batch:
                stock_entry = {
                    "offer_id": ozon_prod.offer_id,
                    "stock": product.stock_quantity or 0,
                }
                if ozon_prod.ozon_product_id:
                    stock_entry["product_id"] = ozon_prod.ozon_product_id
                stocks.append(stock_entry)

            try:
                await client.update_stocks(stocks)
                stats["succeeded"] += len(stocks)

                for ozon_prod, _ in batch:
                    ozon_prod.last_sync_at = datetime.utcnow()

            except OzonAPIError as e:
                logger.error("Stock sync batch failed: %s", e)
                stats["failed"] += len(stocks)

        await db.commit()
    finally:
        await client.close()

    return stats
