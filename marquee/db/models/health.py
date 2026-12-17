"""The Settings page's health check: the last few results, each in two halves.

``api_results`` are the checks the API process runs (off its event loop), written when they
end; ``gpu_results`` are the checks that touch CUDA, run by a ``health_check`` job in the
worker's GPU child (``gpu_job_id``) and written by that job. Each half is the doctor's own
rows (name, status, detail); the page shows a plain name and a line written for it, never
the detail.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from marquee.db.base import Base, TimestampMixin


class HealthCheck(TimestampMixin, Base):
    __tablename__ = "health_checks"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    gpu_job_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("jobs.id", ondelete="SET NULL")
    )
    api_results: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    api_finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    gpu_results: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    gpu_finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
