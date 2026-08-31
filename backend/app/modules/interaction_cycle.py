from threading import RLock
from uuid import uuid4
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.clock import Clock
from app.errors import DomainError
from app.models import Contribution, DailyProgress, Event, PairMember, Pet
from app.modules.event_templates import DAY_TEMPLATES, STAGE_BY_SETTLED_DAYS
from app.modules.pairing import AppSnapshot, PairingModule, ViewerContext


class ContributionInput(BaseModel):
    model_config = ConfigDict(frozen=True)

    choice: str = Field(min_length=1, max_length=16)


class InteractionResult(BaseModel):
    snapshot: AppSnapshot
    replayed: bool


class InteractionCycleModule:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        pairing: PairingModule,
        clock: Clock,
    ) -> None:
        self._session_factory = session_factory
        self._pairing = pairing
        self._clock = clock
        self._product_timezone = ZoneInfo("Asia/Shanghai")
        self._write_lock = RLock()

    def submit_contribution(
        self,
        viewer: ViewerContext,
        event_id: str,
        contribution: ContributionInput,
        *,
        idempotency_key: str,
    ) -> InteractionResult:
        # SQLite ignores SELECT FOR UPDATE. The process lock closes that local-only
        # gap; the row lock below provides the equivalent boundary on PostgreSQL.
        with self._write_lock:
            return self._submit_contribution_locked(
                viewer,
                event_id,
                contribution,
                idempotency_key=idempotency_key,
            )

    def _submit_contribution_locked(
        self,
        viewer: ViewerContext,
        event_id: str,
        contribution: ContributionInput,
        *,
        idempotency_key: str,
    ) -> InteractionResult:
        clean_key = idempotency_key.strip()
        if not 1 <= len(clean_key) <= 64:
            raise DomainError("IDEMPOTENCY_KEY_INVALID", "幂等键需要 1–64 个字符")

        payload = contribution.model_dump()
        now = self._clock.now()
        replayed = False

        with self._session_factory.begin() as session:
            membership = session.scalar(
                select(PairMember).where(
                    PairMember.pair_id == viewer.pair_id,
                    PairMember.user_id == viewer.user_id,
                )
            )
            event = session.scalar(select(Event).where(Event.id == event_id).with_for_update())
            if membership is None or event is None or event.pair_id != viewer.pair_id:
                raise DomainError("EVENT_NOT_FOUND", "事件不存在", status_code=404)

            template = DAY_TEMPLATES.get(event.day_index)
            allowed_choices = (
                {choice.value for choice in template.choices}
                if template
                else {"warm", "playful", "quiet", "curious"}
            )
            if contribution.choice not in allowed_choices:
                raise DomainError("CHOICE_INVALID", "这个选项不在当前事件里")

            prior_by_key = session.scalar(
                select(Contribution).where(Contribution.idempotency_key == clean_key)
            )
            if prior_by_key is not None:
                if (
                    prior_by_key.event_id == event_id
                    and prior_by_key.user_id == viewer.user_id
                    and prior_by_key.payload == payload
                ):
                    replayed = True
                else:
                    raise DomainError(
                        "IDEMPOTENCY_CONFLICT",
                        "这个幂等键已经用于不同的提交",
                        status_code=409,
                    )

            if not replayed:
                prior_for_user = session.scalar(
                    select(Contribution).where(
                        Contribution.event_id == event_id,
                        Contribution.user_id == viewer.user_id,
                    )
                )
                if prior_for_user is not None:
                    raise DomainError(
                        "ALREADY_CONTRIBUTED",
                        "你已经完成过这个事件",
                        status_code=409,
                    )
                if event.status not in {"active", "one_side_done"}:
                    raise DomainError(
                        "EVENT_NOT_ACTIONABLE",
                        "这个事件当前不能继续操作",
                        status_code=409,
                    )

                session.add(
                    Contribution(
                        id=str(uuid4()),
                        event_id=event.id,
                        user_id=viewer.user_id,
                        payload=payload,
                        idempotency_key=clean_key,
                        created_at=now,
                    )
                )
                session.flush()
                contribution_count = session.scalar(
                    select(func.count())
                    .select_from(Contribution)
                    .where(Contribution.event_id == event.id)
                )
                if contribution_count == 1:
                    event.status = "one_side_done"
                elif contribution_count == 2:
                    event.status = "completed"
                    event.completed_at = now
                    existing_progress = session.scalar(
                        select(DailyProgress).where(DailyProgress.source_event_id == event.id)
                    )
                    if existing_progress is None:
                        session.add(
                            DailyProgress(
                                id=str(uuid4()),
                                pair_id=viewer.pair_id,
                                day_key=now.astimezone(self._product_timezone).date(),
                                source_event_id=event.id,
                                completed_at=now,
                            )
                        )
                    settled_days = session.scalar(
                        select(func.count())
                        .select_from(DailyProgress)
                        .where(DailyProgress.pair_id == viewer.pair_id)
                    )
                    pet = session.scalar(select(Pet).where(Pet.pair_id == viewer.pair_id))
                    if pet is None:
                        raise DomainError("PET_NOT_FOUND", "宠物不存在", status_code=404)
                    next_stage = STAGE_BY_SETTLED_DAYS.get(settled_days or 0)
                    if next_stage is not None:
                        pet.stage = next_stage

        return InteractionResult(
            snapshot=self._pairing.get_app_snapshot(viewer),
            replayed=replayed,
        )
