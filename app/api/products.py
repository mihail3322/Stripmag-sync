"""REST API — product endpoints."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..models.product import Product
from ..models.ozon_product import OzonProduct

router = APIRouter(prefix="/products", tags=["products"])


@router.get("/")
async def list_products(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    search: str = "",
    category: str = "",
    ozon_status: str = "",
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Product)

    if search:
        pattern = f"%{search}%"
        stmt = stmt.where(Product.name.ilike(pattern))
    if category:
        stmt = stmt.where(Product.category_name == category)

    count_q = select(func.count()).select_from(stmt.subquery())
    total = (await db.execute(count_q)).scalar_one()

    stmt = stmt.order_by(Product.updated_at.desc())
    stmt = stmt.offset((page - 1) * page_size).limit(page_size)
    rows = (await db.execute(stmt)).scalars().all()

    return {"total": total, "page": page, "items": [_prod_dict(p) for p in rows]}


@router.get("/{product_id}")
async def get_product(product_id: int, db: AsyncSession = Depends(get_db)):
    p = await db.get(Product, product_id)
    if not p:
        return {"error": "not found"}
    ozon = (
        await db.execute(select(OzonProduct).where(OzonProduct.product_id == p.id))
    ).scalar_one_or_none()
    return {"product": _prod_dict(p), "ozon": _ozon_dict(ozon) if ozon else None}


def _prod_dict(p: Product) -> dict:
    return {
        "id": p.id,
        "stripmag_id": p.stripmag_id,
        "name": p.name,
        "price": float(p.price) if p.price else None,
        "old_price": float(p.old_price) if p.old_price else None,
        "category_name": p.category_name,
        "brand": p.brand,
        "images": p.images or [],
        "stock_quantity": p.stock_quantity,
        "is_active": p.is_active,
        "scraped_at": p.scraped_at.isoformat() if p.scraped_at else None,
    }


def _ozon_dict(o: OzonProduct) -> dict:
    return {
        "id": o.id,
        "ozon_product_id": o.ozon_product_id,
        "offer_id": o.offer_id,
        "status": o.status,
        "last_sync_at": o.last_sync_at.isoformat() if o.last_sync_at else None,
        "last_error": o.last_error,
    }
