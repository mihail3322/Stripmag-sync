"""UI routes — Jinja2 HTML pages."""

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select, case
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..models.product import Product
from ..models.ozon_product import OzonProduct
from ..models.category import Category, OzonCategory
from ..models.category_mapping import CategoryMapping
from ..models.sync_task import SyncTask

router = APIRouter(tags=["ui"])
templates = Jinja2Templates(directory="app/ui/templates")


# ---------- Dashboard ----------

@router.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, db: AsyncSession = Depends(get_db)):
    total_products = (await db.execute(select(func.count(Product.id)))).scalar_one()
    total_ozon = (await db.execute(select(func.count(OzonProduct.id)))).scalar_one()
    active_on_ozon = (
        await db.execute(
            select(func.count(OzonProduct.id)).where(OzonProduct.status == "active")
        )
    ).scalar_one()
    failed_on_ozon = (
        await db.execute(
            select(func.count(OzonProduct.id)).where(OzonProduct.status == "failed")
        )
    ).scalar_one()
    pending_sync = total_products - total_ozon
    total_categories = (await db.execute(select(func.count(Category.id)))).scalar_one()
    mapped_categories = (
        await db.execute(select(func.count(CategoryMapping.id)))
    ).scalar_one()

    return templates.TemplateResponse(
        "dashboard.html",
        {
            "request": request,
            "total_products": total_products,
            "total_ozon": total_ozon,
            "active_on_ozon": active_on_ozon,
            "failed_on_ozon": failed_on_ozon,
            "pending_sync": pending_sync,
            "total_categories": total_categories,
            "mapped_categories": mapped_categories,
        },
    )


# ---------- Products ----------

@router.get("/products", response_class=HTMLResponse)
async def products_page(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    search: str = "",
    category: str = "",
    ozon_status: str = "",
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Product)

    if search:
        stmt = stmt.where(Product.name.ilike(f"%{search}%"))
    if category:
        stmt = stmt.where(Product.category_name == category)

    total = (
        await db.execute(select(func.count()).select_from(stmt.subquery()))
    ).scalar_one()
    total_pages = max(1, (total + page_size - 1) // page_size)

    stmt = stmt.order_by(Product.updated_at.desc())
    stmt = stmt.offset((page - 1) * page_size).limit(page_size)
    products = (await db.execute(stmt)).scalars().all()

    # Load ozon status for visible products
    product_ids = [p.id for p in products]
    ozon_map = {}
    if product_ids:
        ozon_rows = (
            await db.execute(
                select(OzonProduct).where(OzonProduct.product_id.in_(product_ids))
            )
        ).scalars().all()
        ozon_map = {o.product_id: o for o in ozon_rows}

    # Category list for filter
    cats = (
        await db.execute(
            select(Product.category_name).distinct().order_by(Product.category_name)
        )
    ).scalars().all()

    return templates.TemplateResponse(
        "products.html",
        {
            "request": request,
            "products": products,
            "ozon_map": ozon_map,
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
            "categories": cats,
            "filter_search": search,
            "filter_category": category,
            "filter_ozon_status": ozon_status,
        },
    )


# ---------- Product detail ----------

@router.get("/product/{product_id}", response_class=HTMLResponse)
async def product_detail(
    request: Request,
    product_id: int,
    db: AsyncSession = Depends(get_db),
):
    product = await db.get(Product, product_id)
    if not product:
        return HTMLResponse("<h1>Not found</h1>", status_code=404)

    ozon = (
        await db.execute(
            select(OzonProduct).where(OzonProduct.product_id == product_id)
        )
    ).scalar_one_or_none()

    return templates.TemplateResponse(
        "product_detail.html",
        {"request": request, "p": product, "ozon": ozon},
    )


# ---------- Ozon Products ----------

@router.get("/ozon-products", response_class=HTMLResponse)
async def ozon_products_page(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
):
    total = (await db.execute(select(func.count(OzonProduct.id)))).scalar_one()
    total_pages = max(1, (total + page_size - 1) // page_size)

    active = (
        await db.execute(
            select(func.count(OzonProduct.id)).where(
                OzonProduct.status.in_(["active", "price_sent", "processed"])
            )
        )
    ).scalar_one()
    moderation = (
        await db.execute(
            select(func.count(OzonProduct.id)).where(
                OzonProduct.status.in_(["moderation", "moderating"])
            )
        )
    ).scalar_one()
    linked = (
        await db.execute(
            select(func.count(OzonProduct.id)).where(OzonProduct.product_id.isnot(None))
        )
    ).scalar_one()

    stmt = (
        select(OzonProduct)
        .order_by(OzonProduct.updated_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    products = (await db.execute(stmt)).scalars().all()

    return templates.TemplateResponse(
        "ozon_products.html",
        {
            "request": request,
            "products": products,
            "total": total,
            "active": active,
            "moderation": moderation,
            "linked": linked,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
        },
    )


# ---------- Categories ----------

@router.get("/categories", response_class=HTMLResponse)
async def categories_page(request: Request, db: AsyncSession = Depends(get_db)):
    sm_cats = (
        await db.execute(select(Category).order_by(Category.name))
    ).scalars().all()
    ozon_cats = (
        await db.execute(
            select(OzonCategory)
            .where(OzonCategory.disabled == False)
            .order_by(OzonCategory.name)
        )
    ).scalars().all()
    mappings = (await db.execute(select(CategoryMapping))).scalars().all()
    mapping_dict = {m.stripmag_category_id: m.ozon_category_id for m in mappings}

    return templates.TemplateResponse(
        "categories.html",
        {
            "request": request,
            "sm_cats": sm_cats,
            "ozon_cats": ozon_cats,
            "mapping_dict": mapping_dict,
        },
    )


# ---------- Sync ----------

@router.get("/sync", response_class=HTMLResponse)
async def sync_page(request: Request, db: AsyncSession = Depends(get_db)):
    tasks = (
        await db.execute(
            select(SyncTask).order_by(SyncTask.created_at.desc()).limit(50)
        )
    ).scalars().all()
    return templates.TemplateResponse("sync.html", {"request": request, "tasks": tasks})


# ---------- Settings ----------

@router.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request):
    from ..config import settings as app_settings

    return templates.TemplateResponse(
        "settings.html",
        {
            "request": request,
            "ozon_client_id": app_settings.ozon_client_id,
            "stripmag_feed_url": app_settings.stripmag_feed_url,
            "sync_interval": app_settings.sync_interval_hours,
        },
    )
