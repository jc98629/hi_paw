import hashlib
import hmac
import secrets
import string
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from threading import RLock
from uuid import uuid4
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.engine import Row
from sqlalchemy.orm import Session, sessionmaker

from app.clock import Clock
from app.errors import DomainError
from app.models import (
    ChatMessage,
    Contribution,
    DailyProgress,
    Event,
    Invite,
    Pair,
    PairMember,
    Pet,
    PetTrait,
    SessionRecord,
    User,
)
from app.modules.event_templates import DAY_TEMPLATES, TRAIT_LABELS


class ViewerContext(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: str
    pair_id: str
    nickname: str
    role: str


class ViewerSnapshot(BaseModel):
    nickname: str
    role: str
    gender: str | None = None


class MemberSnapshot(BaseModel):
    nickname: str
    role: str
    gender: str | None = None


class PairSnapshot(BaseModel):
    id: str
    status: str
    members: list[MemberSnapshot]


class NameProposalSnapshot(BaseModel):
    value: str
    by_me: bool
    by_nickname: str


class TraitSnapshot(BaseModel):
    trait: str
    label: str
    level: int


class PersonalityTraitSnapshot(BaseModel):
    name: str
    level: int


class PersonalitySnapshot(BaseModel):
    active_traits: list[PersonalityTraitSnapshot] = []
    all_traits: list[PersonalityTraitSnapshot] = []
    profile_version: int = 1
    updated_at: datetime | None = None


class ChatBadge(BaseModel):
    last_message_id: str | None = None
    last_message_at: datetime | None = None


class PetSnapshot(BaseModel):
    stage: str
    name: str | None = None
    name_proposal: NameProposalSnapshot | None = None
    rejected_proposal: NameProposalSnapshot | None = None
    appearance: dict[str, str] | None = None
    traits: list[TraitSnapshot] = []
    is_muted: bool = False
    personality: PersonalitySnapshot | None = None


class EventChoiceSnapshot(BaseModel):
    value: str
    label: str
    detail: str


class EventSnapshot(BaseModel):
    id: str
    type: str
    status: str
    day_index: int = 1
    title: str = ""
    prompt: str = ""
    reward: str = ""
    choices: list[EventChoiceSnapshot] = []
    viewer_contributed: bool
    partner_contributed: bool


class JourneySnapshot(BaseModel):
    days_settled: int
    today_settled: bool
    waiting_next_day_unlock: bool


class AppSnapshot(BaseModel):
    viewer: ViewerSnapshot
    pair: PairSnapshot
    pet: PetSnapshot
    current_event: EventSnapshot | None
    active_days: int = 0
    journey: JourneySnapshot | None = None
    chat: ChatBadge | None = None


class PairBootstrap(BaseModel):
    session_token: str
    invite_code: str | None
    snapshot: AppSnapshot


class PairingModule:
    _invite_alphabet = string.ascii_uppercase.replace("I", "").replace("O", "") + "23456789"

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        secret: str,
        clock: Clock,
        *,
        session_ttl_days: int = 30,
        invite_ttl_days: int = 7,
    ) -> None:
        self._session_factory = session_factory
        self._secret = secret.encode()
        self._clock = clock
        self._session_ttl = timedelta(days=session_ttl_days)
        self._invite_ttl = timedelta(days=invite_ttl_days)
        self._join_lock = RLock()

    def create_pair(self, nickname: str, gender: str | None = None) -> PairBootstrap:
        clean_nickname = self._validate_nickname(nickname)
        clean_gender = self._validate_gender(gender)
        now = self._clock.now()
        raw_session = secrets.token_urlsafe(32)
        raw_invite = "".join(secrets.choice(self._invite_alphabet) for _ in range(8))

        user = User(
            id=str(uuid4()), nickname=clean_nickname, gender=clean_gender, created_at=now
        )
        pair = Pair(id=str(uuid4()), status="invited", created_at=now, paired_at=None)

        with self._session_factory.begin() as session:
            session.add_all([user, pair])
            session.flush()
            session.add_all(
                [
                    PairMember(
                        id=str(uuid4()),
                        pair_id=pair.id,
                        user_id=user.id,
                        role="a",
                        created_at=now,
                    ),
                    SessionRecord(
                        id=str(uuid4()),
                        user_id=user.id,
                        token_hash=self._hash(raw_session),
                        expires_at=now + self._session_ttl,
                        revoked_at=None,
                        created_at=now,
                    ),
                    Invite(
                        id=str(uuid4()),
                        pair_id=pair.id,
                        code_hash=self._hash(raw_invite),
                        status="active",
                        expires_at=now + self._invite_ttl,
                        created_at=now,
                    ),
                    Pet(id=str(uuid4()), pair_id=pair.id, stage="egg_day_0", created_at=now),
                ]
            )

        viewer = ViewerContext(user_id=user.id, pair_id=pair.id, nickname=user.nickname, role="a")
        return PairBootstrap(
            session_token=raw_session,
            invite_code=raw_invite,
            snapshot=self.get_app_snapshot(viewer),
        )

    def join_pair(
        self, invite_code: str, nickname: str, gender: str | None = None
    ) -> PairBootstrap:
        # SQLite ignores SELECT FOR UPDATE. The process lock ensures two local
        # requests cannot claim role B together; database row locks cover
        # deployments on engines that support them.
        with self._join_lock:
            return self._join_pair_locked(invite_code, nickname, gender)

    def _join_pair_locked(
        self, invite_code: str, nickname: str, gender: str | None
    ) -> PairBootstrap:
        clean_nickname = self._validate_nickname(nickname)
        clean_gender = self._validate_gender(gender)
        clean_code = invite_code.strip().upper()
        now = self._clock.now()
        raw_session = secrets.token_urlsafe(32)
        invite_expired = False
        pair_id: str | None = None
        user_id: str | None = None

        with self._session_factory.begin() as session:
            invite = session.scalar(
                select(Invite).where(Invite.code_hash == self._hash(clean_code)).with_for_update()
            )
            if invite is None or invite.status != "active":
                raise DomainError("INVITE_INVALID", "邀请已失效或不存在", status_code=404)
            if self._as_utc(invite.expires_at) <= now:
                invite.status = "expired"
                invite_expired = True
            else:
                pair_id, user_id = self._accept_invite(
                    session,
                    invite,
                    clean_nickname,
                    clean_gender,
                    raw_session,
                    now,
                )

        if invite_expired:
            raise DomainError("INVITE_EXPIRED", "邀请已过期", status_code=410)
        if pair_id is None or user_id is None:
            raise RuntimeError("accepted invite did not produce a pair member")

        viewer = ViewerContext(user_id=user_id, pair_id=pair_id, nickname=clean_nickname, role="b")
        return PairBootstrap(
            session_token=raw_session,
            invite_code=None,
            snapshot=self.get_app_snapshot(viewer),
        )

    def _accept_invite(
        self,
        session: Session,
        invite: Invite,
        nickname: str,
        gender: str | None,
        raw_session: str,
        now: datetime,
    ) -> tuple[str, str]:
        pair = session.scalar(select(Pair).where(Pair.id == invite.pair_id).with_for_update())
        if pair is None or pair.status != "invited":
            raise DomainError("PAIR_FULL", "这个关系已经有两名成员", status_code=409)

        user = User(
            id=str(uuid4()), nickname=nickname, gender=self._validate_gender(gender), created_at=now
        )
        session.add(user)
        session.flush()
        day1 = DAY_TEMPLATES[1]
        session.add_all(
            [
                PairMember(
                    id=str(uuid4()),
                    pair_id=pair.id,
                    user_id=user.id,
                    role="b",
                    created_at=now,
                ),
                SessionRecord(
                    id=str(uuid4()),
                    user_id=user.id,
                    token_hash=self._hash(raw_session),
                    expires_at=now + self._session_ttl,
                    revoked_at=None,
                    created_at=now,
                ),
                Event(
                    id=str(uuid4()),
                    pair_id=pair.id,
                    type=day1.type,
                    status="active",
                    template_version=day1.template_version,
                    day_index=1,
                    created_at=now,
                    completed_at=None,
                ),
            ]
        )
        pair.status = "active"
        pair.paired_at = now
        invite.status = "accepted"
        return pair.id, user.id

    def restore_session(self, session_token: str) -> ViewerContext:
        now = self._clock.now()
        with self._session_factory() as session:
            record = session.scalar(
                select(SessionRecord).where(SessionRecord.token_hash == self._hash(session_token))
            )
            if (
                record is None
                or record.revoked_at is not None
                or self._as_utc(record.expires_at) <= now
            ):
                raise DomainError("SESSION_INVALID", "登录状态已失效", status_code=401)

            user = session.get(User, record.user_id)
            membership = session.scalar(
                select(PairMember).where(PairMember.user_id == record.user_id)
            )
            if user is None or membership is None:
                raise DomainError("SESSION_INVALID", "登录状态已失效", status_code=401)
            return ViewerContext(
                user_id=user.id,
                pair_id=membership.pair_id,
                nickname=user.nickname,
                role=membership.role,
            )

    def get_app_snapshot(self, viewer: ViewerContext) -> AppSnapshot:
        product_timezone = ZoneInfo("Asia/Shanghai")
        now = self._clock.now()
        today = now.astimezone(product_timezone).date()
        with self._session_factory() as session:
            pair = session.get(Pair, viewer.pair_id)
            pet = session.scalar(select(Pet).where(Pet.pair_id == viewer.pair_id))
            if pair is None or pet is None:
                raise DomainError("PAIR_NOT_FOUND", "关系不存在", status_code=404)

            member_rows = session.execute(
                select(PairMember, User)
                .join(User, User.id == PairMember.user_id)
                .where(PairMember.pair_id == viewer.pair_id)
                .order_by(PairMember.role)
            ).all()
            event = session.scalar(
                select(Event)
                .where(Event.pair_id == viewer.pair_id)
                .order_by(Event.created_at.desc())
            )
            contributor_ids = (
                set(
                    session.scalars(
                        select(Contribution.user_id).where(Contribution.event_id == event.id)
                    ).all()
                )
                if event is not None
                else set()
            )
            partner_ids = {
                membership.user_id
                for membership, _user in member_rows
                if membership.user_id != viewer.user_id
            }
            settled_day_keys = session.scalars(
                select(DailyProgress.day_key)
                .where(DailyProgress.pair_id == viewer.pair_id)
                .order_by(DailyProgress.day_key.desc())
            ).all()
            active_days = len(settled_day_keys)
            today_settled = bool(settled_day_keys) and settled_day_keys[0] == today
            waiting_next_day_unlock = active_days in (1, 2) and today_settled

            nickname_by_user = {user.id: user.nickname for _membership, user in member_rows}

            def build_proposal(kind: str) -> NameProposalSnapshot | None:
                if pet.name_proposal is None or pet.name_status != kind:
                    return None
                return NameProposalSnapshot(
                    value=pet.name_proposal,
                    by_me=pet.name_proposed_by == viewer.user_id,
                    by_nickname=nickname_by_user.get(pet.name_proposed_by, "对方"),
                )

            name_proposal = build_proposal("proposed")
            rejected_proposal = build_proposal("rejected")
            trait_rows = session.scalars(
                select(PetTrait).where(PetTrait.pet_id == pet.id).order_by(PetTrait.trait)
            ).all()
            template = DAY_TEMPLATES.get(event.day_index) if event is not None else None
            last_message = session.scalar(
                select(ChatMessage)
                .where(ChatMessage.pair_id == viewer.pair_id)
                .order_by(ChatMessage.created_at.desc())
                .limit(1)
            )
            personality = (
                PersonalitySnapshot(
                    active_traits=[
                        PersonalityTraitSnapshot(
                            name=str(row.get("name", "")), level=int(row.get("level", 0))
                        )
                        for row in (pet.personality_profile or {}).get("active_traits", [])
                    ],
                    all_traits=[
                        PersonalityTraitSnapshot(
                            name=str(row.get("name", "")), level=int(row.get("level", 0))
                        )
                        for row in (pet.personality_profile or {}).get("all_traits", [])
                    ],
                    profile_version=pet.profile_version or 1,
                    updated_at=pet.personality_updated_at,
                )
                if pet.personality_profile
                else None
            )

            return AppSnapshot(
                viewer=ViewerSnapshot(
                    nickname=viewer.nickname,
                    role=viewer.role,
                    gender=self._gender_of(member_rows, viewer.user_id),
                ),
                pair=PairSnapshot(
                    id=pair.id,
                    status=pair.status,
                    members=[
                        MemberSnapshot(
                            nickname=user.nickname, role=membership.role, gender=user.gender
                        )
                        for membership, user in member_rows
                    ],
                ),
                pet=PetSnapshot(
                    stage=pet.stage,
                    name=pet.name,
                    name_proposal=name_proposal,
                    rejected_proposal=rejected_proposal,
                    appearance=pet.appearance,
                    traits=[
                        TraitSnapshot(
                            trait=row.trait,
                            label=TRAIT_LABELS.get(row.trait, row.trait),
                            level=row.level,
                        )
                        for row in trait_rows
                    ],
                    is_muted=pet.is_muted,
                    personality=personality,
                ),
                current_event=(
                    EventSnapshot(
                        id=event.id,
                        type=event.type,
                        status=event.status,
                        day_index=event.day_index,
                        title=template.title if template else "",
                        prompt=template.prompt if template else "",
                        reward=template.reward if template else "",
                        choices=(
                            [
                                EventChoiceSnapshot(value=c.value, label=c.label, detail=c.detail)
                                for c in template.choices
                            ]
                            if template
                            else []
                        ),
                        viewer_contributed=viewer.user_id in contributor_ids,
                        partner_contributed=bool(partner_ids & contributor_ids),
                    )
                    if event is not None
                    else None
                ),
                active_days=active_days,
                journey=JourneySnapshot(
                    days_settled=active_days,
                    today_settled=today_settled,
                    waiting_next_day_unlock=waiting_next_day_unlock,
                ),
                chat=ChatBadge(
                    last_message_id=last_message.id if last_message else None,
                    last_message_at=last_message.created_at if last_message else None,
                ),
            )

    @staticmethod
    def _gender_of(
        member_rows: Sequence[Row[tuple[PairMember, User]]], user_id: str
    ) -> str | None:
        for row in member_rows:
            user: User = row[1]
            if user.id == user_id:
                return user.gender
        return None

    @staticmethod
    def _validate_gender(gender: str | None) -> str | None:
        if gender is None:
            return None
        if gender not in {"female", "male"}:
            raise DomainError("GENDER_INVALID", "性别选项不正确")
        return gender

    def _hash(self, value: str) -> str:
        return hmac.new(self._secret, value.encode(), hashlib.sha256).hexdigest()

    @staticmethod
    def _validate_nickname(nickname: str) -> str:
        clean = nickname.strip()
        if not 1 <= len(clean) <= 12:
            raise DomainError("NICKNAME_INVALID", "昵称需要 1–12 个字符")
        return clean

    @staticmethod
    def _as_utc(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
