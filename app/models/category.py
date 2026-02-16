"""Category models — StripMag categories and Ozon category cache."""

from sqlalchemy import Boolean, BigInteger, Integer, String, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..database import Base


class Category(Base):
    """StripMag product category."""

    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(300))
    parent_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("categories.id"), nullable=True
    )
    stripmag_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    product_count: Mapped[int] = mapped_column(Integer, default=0)

    products = relationship("Product", back_populates="category", lazy="noload")
    children = relationship("Category", back_populates="parent", lazy="selectin")
    parent = relationship("Category", back_populates="children", remote_side=[id], lazy="selectin")


class OzonCategory(Base):
    """Cached Ozon category tree."""

    __tablename__ = "ozon_categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ozon_category_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(500))
    parent_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    disabled: Mapped[bool] = mapped_column(Boolean, default=False)
