"""CategoryMapping — links a StripMag category to an Ozon category."""

from sqlalchemy import ForeignKey, Integer, BigInteger
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class CategoryMapping(Base):
    __tablename__ = "category_mappings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    stripmag_category_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("categories.id", ondelete="CASCADE"), unique=True, index=True
    )
    ozon_category_id: Mapped[int] = mapped_column(BigInteger)
    attribute_mapping: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
