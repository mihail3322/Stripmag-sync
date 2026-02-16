"""OzonProduct — tracks the state of a product on Ozon marketplace."""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..database import Base


class OzonProduct(Base):
    __tablename__ = "ozon_products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True
    )

    ozon_product_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, unique=True)
    offer_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)

    status: Mapped[str] = mapped_column(
        String(30), default="not_synced", index=True,
        comment="not_synced | pending | moderation | active | failed | archived",
    )

    ozon_category_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    # Data fetched from Ozon
    ozon_name: Mapped[str | None] = mapped_column(String(500), nullable=True)
    ozon_barcode: Mapped[str | None] = mapped_column(String(100), nullable=True)
    ozon_images: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    ozon_price: Mapped[str | None] = mapped_column(String(50), nullable=True)
    ozon_stock: Mapped[int | None] = mapped_column(Integer, nullable=True, default=0)

    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )

    # Relationship
    product = relationship("Product", back_populates="ozon_product", lazy="selectin")
