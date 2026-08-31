from abc import ABC, abstractmethod
from datetime import UTC, datetime
from threading import Lock


class Clock(ABC):
    @abstractmethod
    def now(self) -> datetime:
        """Return the current timezone-aware instant."""


class SystemClock(Clock):
    def now(self) -> datetime:
        return datetime.now(UTC)


class MutableClock(Clock):
    """System clock whose value can be overridden, used for test/dev time travel.

    The override is process-wide and never enabled through a public API unless
    the dev clock router is explicitly registered (HIPAW_ENABLE_DEV_CLOCK=1).
    """

    def __init__(self, initial: datetime | None = None) -> None:
        self._override: datetime | None = initial
        self._lock = Lock()

    def now(self) -> datetime:
        with self._lock:
            if self._override is not None:
                return self._override
        return datetime.now(UTC)

    def set_now(self, value: datetime) -> None:
        with self._lock:
            self._override = value.astimezone(UTC)

    def clear_override(self) -> None:
        with self._lock:
            self._override = None
