"""Ozon category tree fetcher and local cache."""

import logging

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.category import OzonCategory
from .client import OzonClient

logger = logging.getLogger(__name__)


async def fetch_and_store_categories(db: AsyncSession) -> int:
    """Fetch the full Ozon category tree and replace local cache.

    Returns the number of categories stored.
    """
    client = OzonClient()
    try:
        tree = await client.get_category_tree()
    finally:
        await client.close()

    # Flatten tree into a list
    flat: list[dict] = []
    _flatten(tree, flat, parent_id=None)

    logger.info("Fetched %d Ozon categories", len(flat))

    # Replace all cached categories
    await db.execute(delete(OzonCategory))

    for cat in flat:
        db.add(
            OzonCategory(
                ozon_category_id=cat["category_id"],
                name=cat["name"],
                parent_id=cat["parent_id"],
                disabled=cat.get("disabled", False),
            )
        )

    await db.commit()
    return len(flat)


def _flatten(nodes: list[dict], out: list[dict], parent_id: int | None):
    """Recursively flatten the nested category tree."""
    for node in nodes:
        cat_id = node.get("description_category_id") or node.get("category_id")
        if cat_id is None:
            continue
        out.append(
            {
                "category_id": cat_id,
                "name": node.get("category_name", ""),
                "parent_id": parent_id,
                "disabled": node.get("disabled", False),
            }
        )
        children = node.get("children") or []
        _flatten(children, out, parent_id=cat_id)
