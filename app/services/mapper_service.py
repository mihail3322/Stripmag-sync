"""Category mapper service — auto-match and manual mapping helpers."""

import logging
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.category import Category, OzonCategory
from ..models.category_mapping import CategoryMapping

logger = logging.getLogger(__name__)


async def auto_map_categories(db: AsyncSession) -> dict:
    """Try to auto-match StripMag categories to Ozon categories by name similarity.

    Only creates mappings for categories not already mapped.
    Returns stats.
    """
    stats = {"attempted": 0, "mapped": 0}

    sm_cats = (await db.execute(select(Category))).scalars().all()
    ozon_cats = (
        await db.execute(
            select(OzonCategory).where(OzonCategory.disabled == False)
        )
    ).scalars().all()

    existing_mappings = {
        m.stripmag_category_id
        for m in (await db.execute(select(CategoryMapping))).scalars().all()
    }

    ozon_names = [(oc, oc.name.lower()) for oc in ozon_cats]

    for sm_cat in sm_cats:
        if sm_cat.id in existing_mappings:
            continue

        stats["attempted"] += 1
        best_match = None
        best_score = 0.0

        sm_name_lower = sm_cat.name.lower()
        for ozon_cat, ozon_name_lower in ozon_names:
            score = SequenceMatcher(None, sm_name_lower, ozon_name_lower).ratio()
            if score > best_score:
                best_score = score
                best_match = ozon_cat

        if best_match and best_score >= 0.6:
            db.add(
                CategoryMapping(
                    stripmag_category_id=sm_cat.id,
                    ozon_category_id=best_match.ozon_category_id,
                )
            )
            stats["mapped"] += 1
            logger.info(
                "Auto-mapped '%s' -> '%s' (score=%.2f)",
                sm_cat.name,
                best_match.name,
                best_score,
            )

    await db.commit()
    return stats


async def get_unmapped_categories(db: AsyncSession) -> list[Category]:
    """Return StripMag categories that have no Ozon mapping."""
    mapped_ids = (
        await db.execute(select(CategoryMapping.stripmag_category_id))
    ).scalars().all()

    stmt = select(Category)
    if mapped_ids:
        stmt = stmt.where(Category.id.notin_(mapped_ids))
    return (await db.execute(stmt.order_by(Category.name))).scalars().all()
