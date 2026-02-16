"""StripMag data loader — download XML feed and parse into local DB.

Primary source: http://stripmag.ru/datafeed/p5s_full.xml
This is the official product feed from "Поставщик счастья" (p5s.ru).

The feed uses a proprietary p5s XML format:
  <p5s FileDate="14:32:06 16.02.2026">
    <product prodID="57" vendorCode="0212-02-CD" name="…" vendor="Doc Johnson"
             brutto="445" material="…" lenght="29.50" diameter="4.00"
             pack="…" batteries="" CollectionName="The Classics">
      <description>…</description>
      <categories>
        <category Name="Фаллоимитаторы" subName="Двусторонние"/>
      </categories>
      <price RetailPrice="4440.00" WholePrice="2457.00" Discount="0" …/>
      <pictureSmall>…</pictureSmall>
      <pictures>
        <picture>…</picture>
      </pictures>
      <assortiment>
        <assort aID="61" sklad="0" color="телесный" size=""
                barcode="782421104207" ShippingDate=""/>
      </assortiment>
    </product>
  </p5s>
"""

import logging
import xml.etree.ElementTree as ET
from datetime import datetime

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..models.category import Category
from ..models.product import Product

logger = logging.getLogger(__name__)

FEED_TIMEOUT = 300.0  # full feed is ~33 MB


class StripMagFeedLoader:
    """Download and parse the StripMag p5s XML product feed."""

    def __init__(self, feed_url: str | None = None):
        self.feed_url = feed_url or settings.stripmag_feed_url

    async def load_all(self, db: AsyncSession, limit: int | None = None) -> dict:
        """Download feed -> parse categories -> parse products -> save to DB.

        Args:
            db: async database session
            limit: if set, import only first N products from the feed
        """
        stats = {
            "categories": 0,
            "products_found": 0,
            "products_new": 0,
            "products_updated": 0,
            "products_deactivated": 0,
            "limit": limit,
        }

        # Step 1: Download XML
        logger.info("Downloading StripMag feed from %s ...", self.feed_url)
        xml_bytes = await self._download_feed()
        if not xml_bytes:
            return {**stats, "error": "Failed to download feed"}

        logger.info("Feed downloaded: %.1f MB", len(xml_bytes) / 1024 / 1024)

        # Step 2: Parse XML
        try:
            root = ET.fromstring(xml_bytes)
        except ET.ParseError as e:
            logger.error("XML parse error: %s", e)
            return {**stats, "error": f"XML parse error: {e}"}

        all_products_el = root.findall("product")
        if not all_products_el:
            return {**stats, "error": "No <product> elements in feed"}

        logger.info("Feed contains %d products (limit=%s)", len(all_products_el), limit)

        # Apply limit
        products_el = all_products_el[:limit] if limit else all_products_el

        # Step 3: Build category map from embedded <categories> in products
        cat_name_to_id = await self._build_category_map(db, products_el)
        stats["categories"] = len(cat_name_to_id)

        # Step 4: Parse and save products
        seen_ids: set[str] = set()
        batch_count = 0

        for product_el in products_el:
            try:
                result = await self._process_product(db, product_el, cat_name_to_id)
                stats["products_found"] += 1
                if result == "new":
                    stats["products_new"] += 1
                elif result == "updated":
                    stats["products_updated"] += 1

                prod_id = product_el.get("prodID", "")
                if prod_id:
                    seen_ids.add(prod_id)

                batch_count += 1
                if batch_count % 500 == 0:
                    await db.flush()
                    logger.info("Processed %d / %d ...", batch_count, len(products_el))
            except Exception:
                logger.warning(
                    "Failed processing product %s",
                    product_el.get("prodID"),
                    exc_info=True,
                )

        # Step 5: Deactivate products not in feed (only when full import, no limit)
        if seen_ids and not limit:
            deactivated = await self._deactivate_missing(db, seen_ids)
            stats["products_deactivated"] = deactivated

        await db.commit()
        logger.info("Feed import complete: %s", stats)
        return stats

    # ---- Download ----

    async def _download_feed(self) -> bytes | None:
        """Download the XML feed."""
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(FEED_TIMEOUT, connect=30.0),
                follow_redirects=True,
            ) as client:
                resp = await client.get(self.feed_url)
                resp.raise_for_status()
                return resp.content
        except httpx.HTTPError as e:
            logger.error("Feed download failed: %s", e)
            return None

    # ---- Categories ----

    async def _build_category_map(
        self, db: AsyncSession, products_el: list[ET.Element]
    ) -> dict[str, int]:
        """Extract unique categories from products and upsert into DB.

        In the p5s format categories are embedded per-product:
          <categories><category Name="Фаллоимитаторы" subName="Двусторонние"/></categories>

        We use "Name > subName" as the composite category name.
        Returns mapping: composite_name -> db Category.id
        """
        # Collect unique categories: {composite_name: (main_name, sub_name)}
        unique_cats: dict[str, tuple[str, str]] = {}
        for prod_el in products_el:
            cats_el = prod_el.find("categories")
            if cats_el is None:
                continue
            for cat_el in cats_el.findall("category"):
                main_name = (cat_el.get("Name") or "").strip()
                sub_name = (cat_el.get("subName") or "").strip()
                if not main_name:
                    continue
                composite = f"{main_name} > {sub_name}" if sub_name else main_name
                unique_cats[composite] = (main_name, sub_name)

        logger.info("Found %d unique categories in feed", len(unique_cats))

        # Ensure parent categories exist
        main_name_to_id: dict[str, int] = {}
        cat_name_to_id: dict[str, int] = {}

        for composite, (main_name, sub_name) in unique_cats.items():
            # Upsert parent (main) category
            if main_name not in main_name_to_id:
                tag = f"p5s:main:{main_name}"
                existing = (
                    await db.execute(
                        select(Category).where(Category.stripmag_url == tag)
                    )
                ).scalar_one_or_none()

                if existing:
                    existing.name = main_name
                    main_name_to_id[main_name] = existing.id
                else:
                    new_cat = Category(name=main_name, stripmag_url=tag)
                    db.add(new_cat)
                    await db.flush()
                    main_name_to_id[main_name] = new_cat.id

            # Upsert sub-category (if any)
            if sub_name:
                tag = f"p5s:sub:{main_name}:{sub_name}"
                existing = (
                    await db.execute(
                        select(Category).where(Category.stripmag_url == tag)
                    )
                ).scalar_one_or_none()

                if existing:
                    existing.name = sub_name
                    existing.parent_id = main_name_to_id[main_name]
                    cat_name_to_id[composite] = existing.id
                else:
                    new_cat = Category(
                        name=sub_name,
                        parent_id=main_name_to_id[main_name],
                        stripmag_url=tag,
                    )
                    db.add(new_cat)
                    await db.flush()
                    cat_name_to_id[composite] = new_cat.id
            else:
                cat_name_to_id[composite] = main_name_to_id[main_name]

        await db.flush()
        logger.info("Upserted %d categories into DB", len(cat_name_to_id))
        return cat_name_to_id

    # ---- Products ----

    async def _process_product(
        self, db: AsyncSession, prod_el: ET.Element, cat_map: dict[str, int]
    ) -> str:
        """Parse a single <product> and upsert into DB.

        Returns 'new', 'updated', or 'skipped'.
        """
        stripmag_id = (prod_el.get("prodID") or "").strip()
        if not stripmag_id:
            return "skipped"

        pa = prod_el.attrib
        name = pa.get("name", "").strip() or f"Product {stripmag_id}"
        vendor = pa.get("vendor", "").strip() or None
        vendor_code = pa.get("vendorCode", "").strip() or None
        brutto = pa.get("brutto", "").strip()
        material = pa.get("material", "").strip()
        length = pa.get("lenght", "").strip()  # typo in feed
        diameter = pa.get("diameter", "").strip()
        pack = pa.get("pack", "").strip()
        batteries = pa.get("batteries", "").strip()
        collection = pa.get("CollectionName", "").strip()

        # Description
        desc_el = prod_el.find("description")
        description = (desc_el.text or "").strip() if desc_el is not None else None

        # Category
        category_name = None
        category_id = None
        cats_el = prod_el.find("categories")
        if cats_el is not None:
            cat_el = cats_el.find("category")
            if cat_el is not None:
                main_name = (cat_el.get("Name") or "").strip()
                sub_name = (cat_el.get("subName") or "").strip()
                if main_name:
                    composite = f"{main_name} > {sub_name}" if sub_name else main_name
                    category_name = composite
                    category_id = cat_map.get(composite)

        # Price
        price = None
        old_price = None
        price_el = prod_el.find("price")
        if price_el is not None:
            price = _safe_float(price_el.get("RetailPrice"))
            base_price = _safe_float(price_el.get("BaseRetailPrice"))
            discount = _safe_float(price_el.get("Discount"))
            if base_price and price and base_price > price:
                old_price = base_price
            # wholesale_price stored in attributes
            wholesale = price_el.get("WholePrice")

        # Images
        images = []
        pics_el = prod_el.find("pictures")
        if pics_el is not None:
            for pic_el in pics_el.findall("picture"):
                url = (pic_el.text or "").strip()
                if url:
                    images.append(url)
        # Also add small picture as fallback
        small_pic = prod_el.find("pictureSmall")
        if small_pic is not None and not images:
            url = (small_pic.text or "").strip()
            if url:
                images.append(url)

        # Assortiment (variants: color, size, stock, barcode)
        barcode = None
        stock_quantity = 0
        colors = []
        sizes = []

        assort_el = prod_el.find("assortiment")
        if assort_el is not None:
            for a in assort_el.findall("assort"):
                # Stock
                sklad = a.get("sklad", "0")
                try:
                    stock_quantity += int(sklad)
                except ValueError:
                    pass

                # Barcode (take first non-empty)
                bc = (a.get("barcode") or "").strip()
                if bc and not barcode:
                    barcode = bc

                # Colors / sizes
                color = (a.get("color") or "").strip()
                if color and color not in colors:
                    colors.append(color)
                size = (a.get("size") or "").strip()
                if size and size not in sizes:
                    sizes.append(size)

        # Weight (brutto in grams)
        weight = None
        if brutto:
            try:
                weight = int(float(brutto))
            except ValueError:
                pass

        # Dimensions from length + diameter
        dimensions = None
        if length or diameter:
            dims = {}
            if length:
                try:
                    dims["length_cm"] = float(length)
                except ValueError:
                    pass
            if diameter:
                try:
                    dims["diameter_cm"] = float(diameter)
                except ValueError:
                    pass
            if dims:
                dimensions = dims

        # Attributes (all extra info)
        attributes: dict = {}
        if material:
            attributes["Материал"] = material
        if pack:
            attributes["Упаковка"] = pack
        if batteries:
            attributes["Батарейки"] = batteries
        if collection:
            attributes["Коллекция"] = collection
        if colors:
            attributes["Цвета"] = colors
        if sizes:
            attributes["Размеры"] = sizes
        if price_el is not None:
            wp = price_el.get("WholePrice")
            if wp:
                attributes["Оптовая цена"] = wp

        is_active = stock_quantity > 0

        # Upsert product
        existing = (
            await db.execute(
                select(Product).where(Product.stripmag_id == stripmag_id)
            )
        ).scalar_one_or_none()

        if existing:
            existing.name = name
            existing.description = description
            existing.price = price
            existing.old_price = old_price
            existing.currency = "RUB"
            existing.category_name = category_name
            existing.category_id = category_id
            existing.images = images or existing.images
            existing.attributes = attributes or existing.attributes
            existing.stock_quantity = stock_quantity
            existing.barcode = barcode or existing.barcode
            existing.vendor_code = vendor_code or existing.vendor_code
            existing.brand = vendor or existing.brand
            existing.weight = weight or existing.weight
            existing.dimensions = dimensions or existing.dimensions
            existing.is_active = is_active
            existing.scraped_at = datetime.utcnow()
            return "updated"
        else:
            product = Product(
                stripmag_id=stripmag_id,
                name=name,
                description=description,
                price=price,
                old_price=old_price,
                currency="RUB",
                category_name=category_name,
                category_id=category_id,
                images=images,
                attributes=attributes,
                stock_quantity=stock_quantity,
                barcode=barcode,
                vendor_code=vendor_code,
                brand=vendor,
                weight=weight,
                dimensions=dimensions,
                is_active=is_active,
                scraped_at=datetime.utcnow(),
            )
            db.add(product)
            return "new"

    # ---- Deactivation ----

    async def _deactivate_missing(
        self, db: AsyncSession, seen_ids: set[str]
    ) -> int:
        """Mark products not in the feed as inactive."""
        all_products = (
            await db.execute(
                select(Product).where(Product.is_active == True)  # noqa: E712
            )
        ).scalars().all()

        count = 0
        for p in all_products:
            if p.stripmag_id not in seen_ids:
                p.is_active = False
                count += 1

        if count:
            logger.info("Deactivated %d products not in feed", count)
        return count


# ---- Helpers ----

def _safe_float(value: str | None) -> float | None:
    """Convert string to float, return None on failure."""
    if not value:
        return None
    try:
        return float(value.replace(",", ".").strip())
    except (ValueError, AttributeError):
        return None
