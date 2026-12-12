"""SQLAlchemy ORM model for saved project briefs."""

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Brief(Base):
    """Persisted project brief stored in SQLite."""

    __tablename__ = "briefs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    request_text: Mapped[str] = mapped_column(Text, nullable=False)
    fields: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    questions_left: Mapped[int] = mapped_column(Integer, nullable=False)
    baseline_fields: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True, default=None)
    baseline_hours_min: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    baseline_hours_max: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    baseline_hourly_rate: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    baseline_set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    versions: Mapped[list["BriefVersion"]] = relationship(
        "BriefVersion",
        back_populates="brief",
        cascade="all, delete-orphan",
        order_by="BriefVersion.version_number.desc()",
    )


class BriefVersion(Base):
    """Immutable version snapshot of a persisted project brief."""

    __tablename__ = "brief_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True, autoincrement=True)
    brief_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("briefs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    request_text: Mapped[str] = mapped_column(Text, nullable=False)
    fields: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    questions_left: Mapped[int] = mapped_column(Integer, nullable=False)
    change_note: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)

    brief: Mapped["Brief"] = relationship("Brief", back_populates="versions")
