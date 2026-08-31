"""Stage 2 incubation: day scheduling, deterministic hatch and shared naming.

State machines and rules are defined in docs/04-阶段2技术开发文档. All writes
happen inside the process write lock plus database row locks, mirroring the
stage 1 interaction cycle boundaries.
"""

from threading import RLock
from uuid import uuid4
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.clock import Clock
from app.errors import DomainError
from app.models import Contribution, DailyProgress, Event, Pet, PetTrait
from app.modules.event_templates import (
    DAY_TEMPLATES,
    HATCH_RULES_VERSION,
    STAGE_BY_SETTLED_DAYS,
    compute_hatch,
)
from app.modules.pairing import AppSnapshot, PairingModule, ViewerContext

_PRODUCT_TIMEZONE = ZoneInfo("Asia/Shanghai")


class HatchResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    snapshot: AppSnapshot
    replayed: bool


class NamingResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    snapshot: AppSnapshot


class IncubationModule:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        pairing: PairingModule,
        clock: Clock,
    ) -> None:
        self._session_factory = session_factory
        self._pairing = pairing
        self._clock = clock
        self._write_lock = RLock()

    @staticmethod
    def stage_for_settled_days(days: int) -> str | None:
        return STAGE_BY_SETTLED_DAYS.get(days)

    def ensure_current_event(self, pair_id: str) -> None:
        """Create the next day's incubation event once a later natural day begins.

        Idempotent and concurrency-safe: the (pair_id, day_index) unique
        constraint backs the in-process lock for multi-worker deployments.
        """
        with self._write_lock:
            try:
                with self._session_factory.begin() as session:
                    settled_days = session.scalars(
                        select(DailyProgress.day_key)
                        .where(DailyProgress.pair_id == pair_id)
                        .order_by(DailyProgress.day_key.desc())
                    ).all()
                    if len(settled_days) not in (1, 2):
                        return
                    today = self._clock.now().astimezone(_PRODUCT_TIMEZONE).date()
                    if settled_days[0] >= today:
                        # 今日互动日已结算，下一天的事件明天才解锁。
                        return
                    next_day = len(settled_days) + 1
                    existing = session.scalar(
                        select(Event).where(
                            Event.pair_id == pair_id, Event.day_index == next_day
                        )
                    )
                    if existing is not None:
                        return
                    template = DAY_TEMPLATES[next_day]
                    session.add(
                        Event(
                            id=str(uuid4()),
                            pair_id=pair_id,
                            type=template.type,
                            status="active",
                            template_version=template.template_version,
                            day_index=next_day,
                            created_at=self._clock.now(),
                            completed_at=None,
                        )
                    )
            except IntegrityError:
                # 另一个并发请求已经创建了同一天的事件。
                return

    def hatch(self, viewer: ViewerContext) -> HatchResult:
        with self._write_lock:
            replayed = False
            with self._session_factory.begin() as session:
                pet = session.scalar(
                    select(Pet).where(Pet.pair_id == viewer.pair_id).with_for_update()
                )
                if pet is None:
                    raise DomainError("PET_NOT_FOUND", "宠物不存在", status_code=404)
                if pet.stage == "hatched":
                    replayed = True
                elif pet.stage != "ready":
                    raise DomainError(
                        "PET_NOT_READY", "完成三天的共同事件后才能孵化", status_code=409
                    )
                else:
                    self._apply_hatch(session, viewer.pair_id, pet)

            return HatchResult(
                snapshot=self._pairing.get_app_snapshot(viewer),
                replayed=replayed,
            )

    def _apply_hatch(self, session: Session, pair_id: str, pet: Pet) -> None:
        settled_days = session.scalar(
            select(func.count())
            .select_from(DailyProgress)
            .where(DailyProgress.pair_id == pair_id)
        )
        if not settled_days or settled_days < 3:
            raise DomainError("PET_NOT_READY", "完成三天的共同事件后才能孵化", status_code=409)

        events = session.scalars(
            select(Event)
            .where(Event.pair_id == pair_id, Event.day_index.in_([1, 2, 3]))
            .order_by(Event.day_index)
        ).all()
        event_ids_by_day = {event.day_index: event.id for event in events}
        contributions_by_day: dict[int, list[str]] = {}
        for event in events:
            payloads = session.scalars(
                select(Contribution.payload).where(Contribution.event_id == event.id)
            ).all()
            contributions_by_day[event.day_index] = [
                payload["choice"] for payload in payloads if "choice" in payload
            ]

        outcome = compute_hatch(contributions_by_day, event_ids_by_day)
        now = self._clock.now()
        pet.stage = "hatched"
        pet.hatched_at = now
        pet.hatch_rules_version = HATCH_RULES_VERSION
        pet.appearance = outcome.appearance
        for trait, level, source_event_id in outcome.traits:
            session.add(
                PetTrait(
                    id=str(uuid4()),
                    pet_id=pet.id,
                    trait=trait,
                    level=level,
                    source_event_id=source_event_id,
                    created_at=now,
                )
            )

    def propose_name(self, viewer: ViewerContext, name: str) -> NamingResult:
        clean = name.strip()
        if not 1 <= len(clean) <= 12:
            raise DomainError("NAME_INVALID", "名字需要 1–12 个字符")

        with self._write_lock, self._session_factory.begin() as session:
            pet = session.scalar(
                select(Pet).where(Pet.pair_id == viewer.pair_id).with_for_update()
            )
            if pet is None:
                raise DomainError("PET_NOT_FOUND", "宠物不存在", status_code=404)
            if pet.stage != "hatched":
                raise DomainError("PET_NOT_HATCHED", "宠物孵化后才能命名", status_code=409)
            if pet.name_status == "confirmed":
                raise DomainError("NAME_LOCKED", "名字已经确认，不能修改", status_code=409)
            if pet.name_status == "proposed" and pet.name_proposed_by != viewer.user_id:
                raise DomainError(
                    "NAME_PROPOSAL_EXISTS", "对方已经提议了名字，请先确认或否决它", status_code=409
                )
            # none / 自己的在途提案 / 被否决后，双方都可以（重新）提案。
            pet.name_proposal = clean
            pet.name_proposed_by = viewer.user_id
            pet.name_status = "proposed"

        return NamingResult(snapshot=self._pairing.get_app_snapshot(viewer))

    def reject_name(self, viewer: ViewerContext) -> NamingResult:
        with self._write_lock, self._session_factory.begin() as session:
            pet = session.scalar(
                select(Pet).where(Pet.pair_id == viewer.pair_id).with_for_update()
            )
            if pet is None:
                raise DomainError("PET_NOT_FOUND", "宠物不存在", status_code=404)
            if pet.name_status != "proposed" or not pet.name_proposal:
                raise DomainError("NO_NAME_PROPOSAL", "当前没有待处理的命名提议", status_code=409)
            if pet.name_proposed_by == viewer.user_id:
                raise DomainError(
                    "CANNOT_REJECT_OWN_NAME",
                    "自己提议的名字可以重新修改，不需要否决",
                    status_code=409,
                )
            # 保留被否决的提议内容供双方查看，下一次提案会覆盖。
            pet.name_status = "rejected"

        return NamingResult(snapshot=self._pairing.get_app_snapshot(viewer))

    def confirm_name(self, viewer: ViewerContext) -> NamingResult:
        with self._write_lock, self._session_factory.begin() as session:
            pet = session.scalar(
                select(Pet).where(Pet.pair_id == viewer.pair_id).with_for_update()
            )
            if pet is None:
                raise DomainError("PET_NOT_FOUND", "宠物不存在", status_code=404)
            if pet.name_status == "rejected":
                raise DomainError(
                    "PROPOSAL_REJECTED", "这个名字提议已被否决，等一个新提议", status_code=409
                )
            if pet.name_status != "proposed" or not pet.name_proposal:
                raise DomainError("NO_NAME_PROPOSAL", "还没有待确认的名字", status_code=409)
            if pet.name_proposed_by == viewer.user_id:
                raise DomainError(
                    "CANNOT_CONFIRM_OWN_NAME", "这个名字需要由对方来确认", status_code=409
                )
            pet.name = pet.name_proposal
            pet.name_status = "confirmed"

        return NamingResult(snapshot=self._pairing.get_app_snapshot(viewer))
