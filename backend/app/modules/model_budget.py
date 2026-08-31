"""Shared per-Pair model-call budget for the single-process MVP."""

from datetime import UTC, datetime
from threading import RLock
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ModelCallLog

_PRODUCT_TIMEZONE = ZoneInfo("Asia/Shanghai")


class ModelCallBudget:
    """Reserve ordinary model calls under a strict daily ceiling."""

    def __init__(self, daily_limit: int) -> None:
        self._daily_limit = daily_limit
        self._reservation_lock = RLock()
        self._reserved_by_pair_day: dict[tuple[str, str], int] = {}

    def try_reserve(self, session: Session, pair_id: str, now: datetime) -> bool:
        """Atomically reserve one ordinary call without exceeding the limit."""
        local_now = now.astimezone(_PRODUCT_TIMEZONE)
        local_day_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
        day_start_utc = local_day_start.astimezone(UTC)
        reservation_key = (pair_id, local_now.date().isoformat())
        with self._reservation_lock:
            logged = session.scalar(
                select(func.count())
                .select_from(ModelCallLog)
                .where(
                    ModelCallLog.pair_id == pair_id,
                    ModelCallLog.module != "safety",
                    ModelCallLog.created_at >= day_start_utc,
                )
            )
            used = max(int(logged or 0), self._reserved_by_pair_day.get(reservation_key, 0))
            if used >= self._daily_limit:
                return False
            self._reserved_by_pair_day[reservation_key] = used + 1
            return True
