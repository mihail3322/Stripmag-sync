"""REST API — category and mapping endpoints."""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..models.category import Category, OzonCategory
from ..models.category_mapping import CategoryMapping

router = APIRouter(prefix="/categories", tags=["categories"])


@router.get("/stripmag")
async def list_stripmag_categories(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(Category).order_by(Category.name))).scalars().all()
    return [
        {"id": c.id, "name": c.name, "parent_id": c.parent_id, "product_count": c.product_count}
        for c in rows
    ]


@router.get("/ozon")
async def list_ozon_categories(db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(select(OzonCategory).where(OzonCategory.disabled == False).order_by(OzonCategory.name))
    ).scalars().all()
    return [
        {"id": c.id, "ozon_category_id": c.ozon_category_id, "name": c.name, "parent_id": c.parent_id}
        for c in rows
    ]


@router.get("/mappings")
async def list_mappings(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(CategoryMapping))).scalars().all()
    return [
        {
            "id": m.id,
            "stripmag_category_id": m.stripmag_category_id,
            "ozon_category_id": m.ozon_category_id,
            "attribute_mapping": m.attribute_mapping,
        }
        for m in rows
    ]


@router.post("/mappings")
async def save_mapping(
    stripmag_category_id: int,
    ozon_category_id: int,
    db: AsyncSession = Depends(get_db),
):
    existing = (
        await db.execute(
            select(CategoryMapping).where(
                CategoryMapping.stripmag_category_id == stripmag_category_id
            )
        )
    ).scalar_one_or_none()

    if existing:
        existing.ozon_category_id = ozon_category_id
    else:
        db.add(
            CategoryMapping(
                stripmag_category_id=stripmag_category_id,
                ozon_category_id=ozon_category_id,
            )
        )
    await db.commit()
    return {"ok": True}


@router.post("/ozon/refresh")
async def refresh_ozon_categories(db: AsyncSession = Depends(get_db)):
    """Fetch category tree from Ozon API and store locally."""
    from ..ozon.categories import fetch_and_store_categories

    count = await fetch_and_store_categories(db)
    return {"ok": True, "count": count}


@router.post("/auto-map")
async def auto_map(db: AsyncSession = Depends(get_db)):
    """Auto-match StripMag categories to Ozon categories by name similarity."""
    from ..services.mapper_service import auto_map_categories

    stats = await auto_map_categories(db)
    return stats
