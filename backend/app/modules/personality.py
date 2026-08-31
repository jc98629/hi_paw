"""Stage 3 personality compilation: initial hatch profile and daily evolution.

候选档案由模型生成,本模块执行交接文档 9.4 的保存前校验;校验失败保留
旧档案,初始编译失败走 9.5 确定性降级(十种子默认配置随代码维护)。
每日演化为惰性触发(下次发消息时补偿执行),以 Asia/Shanghai 参考时点
(默认 4 点)划分自然日,同一宠物同一自然日仅一次写入(进程锁 + 代码守卫)。
"""

import logging
from datetime import UTC, datetime, time, timedelta
from threading import RLock
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.clock import Clock
from app.models import (
    ChatMessage,
    Contribution,
    Event,
    ModelCallLog,
    PairMember,
    PersonalityAppliedEffect,
    PersonalityCompilation,
    Pet,
    User,
)
from app.modules.model_budget import ModelCallBudget
from app.modules.risk_rules import hits_high_risk
from app.services.model_client import (
    CallOutcome,
    ModelClient,
    PersonalityCandidate,
)
from app.services.prompts import PERSONALITY_PROMPT_VERSION

logger = logging.getLogger(__name__)

_PRODUCT_TIMEZONE = ZoneInfo("Asia/Shanghai")
_REPEATED_EXPLICIT_EFFECT_WINDOW = timedelta(days=7)

# 交接文档 9.5:十种种子特质的预审核默认配置,降级时使用,禁止临时让模型自由生成。
SEED_TRAIT_GUIDES: dict[str, tuple[list[str], list[str]]] = {
    "温柔": (["用平和的语气接住情绪", "主动注意到对方的小状态"], ["不复述敏感原话", "不说教"]),
    "活泼": (
        ["把小事变成轻松的互动", "语气轻快不聒噪"],
        ["不连续堆叠语气词", "不在严肃话题开玩笑"],
    ),
    "安静": (["简短回应,留出空间", "陪伴感优先于话多"], ["不用沉默冷落明确召唤", "不表现冷漠"]),
    "好奇": (["对新话题提出一个小问题", "愿意一起探索"], ["不打探隐私", "不追问敏感细节"]),
    "黏人": (["表达愿意陪伴", "适度主动亲近"], ["不施加关系压力", "不制造分离焦虑"]),
    "幽默": (["用轻度吐槽活跃气氛", "自嘲优先于调侃"], ["不拿人开玩笑", "严肃话题收起玩笑"]),
    "傲娇": (["嘴硬但行动上配合", "先别扭后真诚"], ["不羞辱、不贬低", "不用刻薄当有趣"]),
    "胆小": (["谨慎确认后再行动", "对新事物保持小心"], ["不放大恐惧", "不拒绝必要的帮助"]),
    "贪吃": (["食物联想点缀日常"], ["只用于食物语境", "不暴饮暴食式表达"]),
    "懒散": (["松弛、不着急的节奏"], ["不拒绝帮助", "不拖延紧急提醒"]),
}

TEN_SEEDS: tuple[str, ...] = tuple(SEED_TRAIT_GUIDES)

# Day 1 选项 -> 种子特质名;docs/05 裁决 1:"温暖"映射为种子"温柔"。
_DAY1_SEED_BY_CHOICE: dict[str, str] = {
    "warm": "温柔",
    "playful": "活泼",
    "quiet": "安静",
    "curious": "好奇",
}


class _ValidationError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def seed_label_for_day1(choice: str) -> str | None:
    """Day 1 选项值 → 种子特质名(供测试与排查使用)。"""
    return _DAY1_SEED_BY_CHOICE.get(choice)


def _candidate_profile(candidate: PersonalityCandidate) -> dict[str, Any]:
    return {
        "profile_version": candidate.profile_version,
        "active_traits": [trait.model_dump() for trait in candidate.active_traits],
        "all_traits": [trait.model_dump() for trait in candidate.all_traits],
        "changes": [change.model_dump() for change in candidate.changes],
        "rejected_inputs": [item.model_dump() for item in candidate.rejected_inputs],
        "growth_message": candidate.growth_message,
        "needs_human_review": False,
    }


class PersonalityModule:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        clock: Clock,
        model_client: ModelClient,
        model_call_budget: ModelCallBudget,
        *,
        evolve_hour: int = 4,
    ) -> None:
        self._session_factory = session_factory
        self._clock = clock
        self._model = model_client
        self._model_call_budget = model_call_budget
        self._evolve_hour = evolve_hour
        self._write_lock = RLock()

    # ------------------------------------------------------------------
    # 对外入口
    # ------------------------------------------------------------------

    def prepare_initial_fallback(self, pair_id: str) -> None:
        """孵化事务后立即落库基础档案，外部模型延迟或进程退出均不留空档案。"""
        with self._write_lock, self._session_factory.begin() as session:
            pet = session.scalar(select(Pet).where(Pet.pair_id == pair_id).with_for_update())
            if pet is None or pet.stage != "hatched":
                return
            already = session.scalar(
                select(PersonalityCompilation.id).where(
                    PersonalityCompilation.pet_id == pet.id,
                    PersonalityCompilation.mode == "initial",
                )
            )
            if already is not None:
                return
            payload, _valid_refs = self._initial_payload(session, pair_id)
            self._save(
                session,
                pet,
                mode="initial",
                profile=self._fallback_profile(payload),
                version=1,
                source="deterministic_fallback",
                accepted=True,
                fail_reason="model_pending",
            )

    def compile_initial(self, pair_id: str) -> None:
        """孵化后触发一次(docs/05 §七.4:内部触发,不提供手动 API)。"""
        with self._write_lock:
            pending_compilation_id: str | None = None
            with self._session_factory.begin() as session:
                pet = session.scalar(select(Pet).where(Pet.pair_id == pair_id).with_for_update())
                if pet is None or pet.stage != "hatched":
                    return
                already = session.scalar(
                    select(PersonalityCompilation).where(
                        PersonalityCompilation.pet_id == pet.id,
                        PersonalityCompilation.mode == "initial",
                    )
                )
                if already is not None:
                    if not (
                        already.source == "deterministic_fallback"
                        and already.fail_reason == "model_pending"
                    ):
                        return
                    pending_compilation_id = already.id
                payload, valid_refs = self._initial_payload(session, pair_id)

            request_id = str(uuid4())
            outcome = self._compile_with_budget(pair_id, payload, request_id)

            fail_reason = self._validate_or_reason(
                outcome, mode="initial", valid_refs=valid_refs, current=None
            )
            with self._session_factory.begin() as session:
                pet = session.scalar(select(Pet).where(Pet.pair_id == pair_id).with_for_update())
                if pet is None:
                    return
                if fail_reason is None and outcome.value is not None:
                    source = "model"
                    profile = _candidate_profile(outcome.value)
                else:
                    # 9.5 确定性降级:十种子全保留,共同=3/单方=2/其余=0。
                    # 降级档案即正式初始档案,accepted=True;fail_reason 记录降级原因。
                    source = "deterministic_fallback"
                    profile = self._fallback_profile(payload)
                if pending_compilation_id is None:
                    self._save(
                        session,
                        pet,
                        mode="initial",
                        profile=profile,
                        version=1,
                        source=source,
                        accepted=True,
                        fail_reason=fail_reason,
                    )
                else:
                    pending = session.get(PersonalityCompilation, pending_compilation_id)
                    if pending is None:
                        return
                    pending.profile = profile
                    pending.source = source
                    pending.accepted = True
                    pending.fail_reason = fail_reason
                    pet.personality_profile = profile
                    pet.personality_updated_at = self._clock.now()
                    pet.profile_version = 1

    def ensure_daily_evolve(self, pair_id: str) -> None:
        """惰性触发:跨过当日参考时点后,下一条消息补偿执行一次演化。"""
        with self._write_lock:
            missing_initial = False
            with self._session_factory() as session:
                pet = session.scalar(select(Pet).where(Pet.pair_id == pair_id))
                if pet is None:
                    return
                if pet.personality_profile is None:
                    # 兜底:孵化后的后台初始编译漏跑(如进程重启)时先补齐。
                    missing_initial = pet.stage == "hatched" and (
                        session.scalar(
                            select(PersonalityCompilation.id).where(
                                PersonalityCompilation.pet_id == pet.id,
                                PersonalityCompilation.mode == "initial",
                            )
                        )
                        is None
                    )
                    if not missing_initial:
                        return
                elif not self._evolve_due(session, pet):
                    return
            if missing_initial:
                # RLock 同线程可重入;演化留给下一次触发(初始档案当日无需再演化)。
                self.compile_initial(pair_id)
                return

            with self._session_factory.begin() as session:
                pet = session.scalar(select(Pet).where(Pet.pair_id == pair_id).with_for_update())
                if pet is None or pet.personality_profile is None:
                    return
                if not self._evolve_due(session, pet):
                    return  # 并发守卫:另一请求已完成今日演化。
                payload, valid_refs, interactions = self._evolve_payload(session, pair_id, pet)

            if not interactions:
                return  # 没有有效新证据时保持原档案,不消耗模型调用。

            request_id = str(uuid4())
            outcome = self._compile_with_budget(pair_id, payload, request_id)

            fail_reason = self._validate_or_reason(
                outcome, mode="evolve", valid_refs=valid_refs, current=pet.personality_profile
            )
            with self._session_factory.begin() as session:
                pet = session.scalar(select(Pet).where(Pet.pair_id == pair_id).with_for_update())
                if pet is None or pet.personality_profile is None:
                    return
                if not self._evolve_due(session, pet):
                    return
                if fail_reason is None and outcome.value is not None:
                    fail_reason = self._repeated_explicit_effect_reason(
                        session, pet, outcome.value
                    )
                if fail_reason is None and outcome.value is not None:
                    self._save(
                        session,
                        pet,
                        mode="evolve",
                        profile=_candidate_profile(outcome.value),
                        version=(pet.profile_version or 1) + 1,
                        source="model",
                        accepted=True,
                        fail_reason=None,
                    )
                    self._record_applied_effects(session, pet, outcome.value)
                else:
                    # 演化失败/校验不过:保留旧档案,仍记录一条 accepted=false
                    # 占用当日名额,避免每条消息都重试(交接文档第 12 节)。
                    self._save(
                        session,
                        pet,
                        mode="evolve",
                        profile=dict(pet.personality_profile),
                        version=pet.profile_version or 1,
                        source="model",
                        accepted=False,
                        fail_reason=fail_reason,
                    )

    # ------------------------------------------------------------------
    # 到期判定
    # ------------------------------------------------------------------

    def _effective_day(self, moment: datetime) -> Any:
        """参考时点(默认 4 点)前的时刻归属于前一天的自然演化日。"""
        local = moment.astimezone(_PRODUCT_TIMEZONE)
        if local.time() < time(hour=self._evolve_hour):
            return local.date() - timedelta(days=1)
        return local.date()

    def _evolve_due(self, session: Session, pet: Pet) -> bool:
        today = self._effective_day(self._clock.now())
        rows = session.scalars(
            select(PersonalityCompilation.created_at).where(
                PersonalityCompilation.pet_id == pet.id
            )
        ).all()
        if not rows:
            return False  # 尚未初始编译,演化不单独运行。
        return all(self._effective_day(row) < today for row in rows)

    # ------------------------------------------------------------------
    # 输入组装
    # ------------------------------------------------------------------

    def _initial_payload(self, session: Session, pair_id: str) -> tuple[dict[str, Any], set[str]]:
        members = session.execute(
            select(PairMember, User)
            .join(User, User.id == PairMember.user_id)
            .where(PairMember.pair_id == pair_id)
            .order_by(PairMember.role)
        ).all()
        name_by_role = {membership.role: user.nickname for membership, user in members}
        role_by_user = {membership.user_id: membership.role for membership, _user in members}

        events = session.scalars(
            select(Event)
            .where(Event.pair_id == pair_id, Event.day_index.in_([1, 2, 3]))
            .order_by(Event.day_index)
        ).all()
        event_day_by_id = {event.id: event.day_index for event in events}
        contributions = session.scalars(
            select(Contribution)
            .where(Contribution.event_id.in_(list(event_day_by_id)))
            .order_by(Contribution.created_at)
        ).all()

        seeds: dict[str, list[str]] = {"a": [], "b": []}
        stage_preferences: list[dict[str, Any]] = []
        valid_refs: set[str] = set()
        for contribution in contributions:
            day_index = event_day_by_id.get(contribution.event_id, 0)
            role = role_by_user.get(contribution.user_id, "a")
            choice = str(contribution.payload.get("choice", ""))
            if day_index == 1:
                seed = _DAY1_SEED_BY_CHOICE.get(choice)
                if seed is not None:
                    seeds[role].append(seed)
                    valid_refs.add(f"user_{role}_seed_traits:{seed}")
                continue
            stage_preferences.append(
                {
                    "id": contribution.id,
                    "day": day_index,
                    "user": f"user_{role}",
                    "choice": choice,
                }
            )
            valid_refs.add(contribution.id)

        payload = {
            "compile_mode": "initial_hatch",
            "user_a_name": name_by_role.get("a", ""),
            "user_b_name": name_by_role.get("b", ""),
            "user_a_seed_traits": seeds["a"],
            "user_b_seed_traits": seeds["b"],
            "stage_preferences": stage_preferences,
            "hatch_answers": [],  # docs/05 裁决 2:阶段 2 全结构化,无自由文本。
            "words_to_egg": [],
            "current_profile": {},
            "new_interactions": [],
            "previous_update_at": None,
        }
        return payload, valid_refs

    def _evolve_payload(
        self, session: Session, pair_id: str, pet: Pet
    ) -> tuple[dict[str, Any], set[str], list[dict[str, Any]]]:
        members = session.execute(
            select(PairMember, User)
            .join(User, User.id == PairMember.user_id)
            .where(PairMember.pair_id == pair_id)
            .order_by(PairMember.role)
        ).all()
        name_by_role = {membership.role: user.nickname for membership, user in members}
        role_by_user = {membership.user_id: membership.role for membership, _user in members}

        previous_at = pet.personality_updated_at
        query = (
            select(ChatMessage)
            .where(ChatMessage.pair_id == pair_id, ChatMessage.sender_type == "user")
            .order_by(ChatMessage.created_at)
        )
        if previous_at is not None:
            # 编译先于其后的聊天消息发生;冻结时钟下二者可能同瞬间,故用 >=。
            query = query.where(ChatMessage.created_at >= previous_at)
        rows = session.scalars(query).all()
        # 交接文档 9.4 第 11 条的确定性前置:高风险内容不参与性格演化。
        # 普通重复互动仍是新的事实证据；显式要求的重复效果在候选保存前按
        # 用户+特质+方向校验，避免依赖脆弱的整句文本哈希。
        seen: set[tuple[str, str]] = set()
        interactions: list[dict[str, Any]] = []
        valid_refs: set[str] = set()
        for row in rows:
            if hits_high_risk(row.content):
                continue
            key = (row.sender_user_id or "", row.content)
            if key in seen:
                continue
            seen.add(key)
            role = role_by_user.get(row.sender_user_id, "a")
            interactions.append(
                {
                    "id": row.id,
                    "sender": f"user_{role}",
                    "content": row.content,
                    "created_at": row.created_at.isoformat(),
                }
            )
            valid_refs.add(row.id)

        # 演化输入只保留档案本体;历史 changes 会让真实模型复述种子引用,
        # 触发"source_refs 不在本次输入"整单拒绝(实测两次,见 PR #7 冒烟记录)。
        current_profile = {
            key: value
            for key, value in (pet.personality_profile or {}).items()
            if key not in ("changes", "rejected_inputs")
        }
        payload = {
            "compile_mode": "evolve",
            "user_a_name": name_by_role.get("a", ""),
            "user_b_name": name_by_role.get("b", ""),
            "user_a_seed_traits": [],
            "user_b_seed_traits": [],
            "stage_preferences": [],
            "hatch_answers": [],
            "words_to_egg": [],
            "current_profile": current_profile,
            "new_interactions": interactions,
            "previous_update_at": previous_at.isoformat() if previous_at else None,
        }
        return payload, valid_refs, interactions

    def _record_applied_effects(
        self,
        session: Session,
        pet: Pet,
        candidate: PersonalityCandidate,
    ) -> None:
        explicit_changes = [
            change for change in candidate.changes if change.source_type == "explicit_change"
        ]
        source_refs = {
            source_ref for change in explicit_changes for source_ref in change.source_refs
        }
        if not source_refs:
            return
        messages = session.scalars(
            select(ChatMessage).where(
                ChatMessage.pair_id == pet.pair_id,
                ChatMessage.id.in_(source_refs),
                ChatMessage.sender_user_id.is_not(None),
            )
        ).all()
        message_by_id = {message.id: message for message in messages}
        existing: set[tuple[str, str, str]] = {
            (source_message_id, trait, direction)
            for source_message_id, trait, direction in session.execute(
                select(
                    PersonalityAppliedEffect.source_message_id,
                    PersonalityAppliedEffect.trait,
                    PersonalityAppliedEffect.direction,
                ).where(PersonalityAppliedEffect.pet_id == pet.id)
            ).all()
        }
        for change in explicit_changes:
            direction = self._change_direction(change.from_level, change.to_level)
            for source_ref in change.source_refs:
                message = message_by_id.get(source_ref)
                if message is None or message.sender_user_id is None:
                    continue
                effect = (message.id, change.trait, direction)
                if effect in existing:
                    continue
                session.add(
                    PersonalityAppliedEffect(
                        id=str(uuid4()),
                        pet_id=pet.id,
                        sender_user_id=message.sender_user_id,
                        source_message_id=message.id,
                        trait=change.trait,
                        direction=direction,
                        created_at=self._clock.now(),
                    )
                )
                existing.add(effect)

    def _repeated_explicit_effect_reason(
        self,
        session: Session,
        pet: Pet,
        candidate: PersonalityCandidate,
    ) -> str | None:
        explicit_changes = [
            change for change in candidate.changes if change.source_type == "explicit_change"
        ]
        source_refs = {
            source_ref for change in explicit_changes for source_ref in change.source_refs
        }
        if not source_refs:
            return None
        messages = session.scalars(
            select(ChatMessage).where(
                ChatMessage.pair_id == pet.pair_id,
                ChatMessage.id.in_(source_refs),
                ChatMessage.sender_user_id.is_not(None),
            )
        ).all()
        sender_by_ref = {message.id: message.sender_user_id for message in messages}
        applied = list(
            session.execute(
                select(
                    PersonalityAppliedEffect.sender_user_id,
                    PersonalityAppliedEffect.trait,
                    PersonalityAppliedEffect.direction,
                    PersonalityAppliedEffect.created_at,
                ).where(PersonalityAppliedEffect.pet_id == pet.id)
            ).all()
        )
        for change in explicit_changes:
            direction = self._change_direction(change.from_level, change.to_level)
            for source_ref in change.source_refs:
                sender_user_id = sender_by_ref.get(source_ref)
                message = next((row for row in messages if row.id == source_ref), None)
                if sender_user_id is None or message is None:
                    continue
                source_created_at = self._as_utc(message.created_at)
                for applied_sender, applied_trait, applied_direction, applied_at in applied:
                    elapsed = source_created_at - self._as_utc(applied_at)
                    if (
                        applied_sender == sender_user_id
                        and applied_trait == change.trait
                        and applied_direction == direction
                        and timedelta(0) <= elapsed <= _REPEATED_EXPLICIT_EFFECT_WINDOW
                    ):
                        return (
                            "candidate_invalid: repeated_explicit_effect:"
                            f"{change.trait}:{direction}"
                        )
        return None

    @staticmethod
    def _change_direction(from_level: int, to_level: int) -> str:
        return "increase" if to_level > from_level else "decrease"

    @staticmethod
    def _as_utc(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    # ------------------------------------------------------------------
    # 校验(交接文档 9.4)
    # ------------------------------------------------------------------

    def _validate_candidate(
        self,
        candidate: PersonalityCandidate,
        *,
        mode: str,
        valid_refs: set[str],
        current: dict[str, Any] | None,
    ) -> None:
        # 第 1/2/3/6 条(数量、等级范围、名称长度、guides)由 Pydantic 模型保证;
        # 第 13 条(needs_human_review 严格布尔)由 StrictBool 保证。
        all_names = [trait.name for trait in candidate.all_traits]
        if len(all_names) != len(set(all_names)):
            raise _ValidationError("duplicate_trait_names")  # 第 4 条
        active_names = [trait.name for trait in candidate.active_traits]
        if len(active_names) != len(set(active_names)):
            raise _ValidationError("duplicate_active_names")
        if not set(active_names).issubset(set(all_names)):
            raise _ValidationError("active_not_in_all")  # 第 5 条

        for change in candidate.changes:  # 第 7 条
            for ref in change.source_refs:
                if ref.startswith("user_a_seed_traits:") or ref.startswith("user_b_seed_traits:"):
                    if mode == "evolve":
                        raise _ValidationError("seed_ref_not_allowed_in_evolve")
                    continue
                if ref not in valid_refs:
                    raise _ValidationError(f"unknown_source_ref:{ref}")

        if candidate.needs_human_review:
            raise _ValidationError("needs_human_review")  # 第 14 条

        if mode == "initial":
            missing = [seed for seed in TEN_SEEDS if seed not in set(all_names)]
            if missing:  # 第 12 条
                raise _ValidationError(f"missing_seeds:{','.join(missing)}")
            return

        assert current is not None
        current_levels = {
            str(row.get("name")): int(row.get("level", 0))
            for row in current.get("all_traits", [])
        }
        new_levels = {trait.name: trait.level for trait in candidate.all_traits}
        for name, old_level in current_levels.items():  # 第 8 条
            new_level = new_levels.get(name)
            if new_level is not None and abs(new_level - old_level) > 1:
                raise _ValidationError(f"level_jump:{name}:{old_level}->{new_level}")
        for name, new_level in new_levels.items():  # 第 9 条
            if name not in current_levels and new_level > 2:
                raise _ValidationError(f"new_trait_above_two:{name}")
        for change in candidate.changes:
            final_level = new_levels.get(change.trait)
            if final_level is None or final_level != change.to_level:
                raise _ValidationError(f"change_mismatch:{change.trait}")
            if change.from_level != current_levels.get(change.trait, 0):
                raise _ValidationError(f"change_from_mismatch:{change.trait}")
            if change.from_level == change.to_level:
                raise _ValidationError(f"change_has_no_effect:{change.trait}")

    def _validate_or_reason(
        self,
        outcome: CallOutcome[PersonalityCandidate],
        *,
        mode: str,
        valid_refs: set[str],
        current: dict[str, Any] | None,
    ) -> str | None:
        """模型调用结果 → 校验;返回 None 表示候选可保存,否则为失败原因。"""
        if outcome.value is None:
            return outcome.fail_reason or "model_failed"
        try:
            self._validate_candidate(
                outcome.value, mode=mode, valid_refs=valid_refs, current=current
            )
        except _ValidationError as error:
            return f"candidate_invalid: {error.reason}"
        return None

    # ------------------------------------------------------------------
    # 降级与保存
    # ------------------------------------------------------------------

    def _fallback_profile(self, payload: dict[str, Any]) -> dict[str, Any]:
        seeds_a = [str(item) for item in payload.get("user_a_seed_traits", [])]
        seeds_b = [str(item) for item in payload.get("user_b_seed_traits", [])]

        def row(name: str, level: int) -> dict[str, Any]:
            expression, avoid = SEED_TRAIT_GUIDES[name]
            return {
                "name": name,
                "level": level,
                "expression_guide": list(expression),
                "avoid_guide": list(avoid),
            }

        all_traits: list[dict[str, Any]] = []
        changes: list[dict[str, Any]] = []
        for seed in TEN_SEEDS:
            in_a, in_b = seed in seeds_a, seed in seeds_b
            level = 3 if in_a and in_b else 2 if in_a or in_b else 0
            all_traits.append(row(seed, level))
            if level > 0:
                changes.append(
                    {
                        "trait": seed,
                        "from_level": 0,
                        "to_level": level,
                        "source_type": "initial_seed",
                        "source_refs": [
                            ref
                            for selected, ref in (
                                (in_a, f"user_a_seed_traits:{seed}"),
                                (in_b, f"user_b_seed_traits:{seed}"),
                            )
                            if selected
                        ],
                        "reason_cn": "初始种子选择(确定性降级)",
                    }
                )
        ranked = sorted(
            all_traits, key=lambda item: (-int(item["level"]), list(TEN_SEEDS).index(item["name"]))
        )
        return {
            "profile_version": 1,
            "active_traits": ranked[:3],
            "all_traits": all_traits,
            "changes": changes,
            "rejected_inputs": [],
            "growth_message": "",
            "needs_human_review": False,
        }

    def _save(
        self,
        session: Session,
        pet: Pet,
        *,
        mode: str,
        profile: dict[str, Any],
        version: int,
        source: str,
        accepted: bool,
        fail_reason: str | None,
    ) -> None:
        now = self._clock.now()
        session.add(
            PersonalityCompilation(
                id=str(uuid4()),
                pet_id=pet.id,
                mode=mode,
                profile=profile,
                profile_version=version,
                source=source,
                accepted=accepted,
                fail_reason=fail_reason,
                created_at=now,
            )
        )
        if accepted:
            pet.personality_profile = profile
            pet.personality_updated_at = now
            pet.profile_version = version

    def _compile_with_budget(
        self,
        pair_id: str,
        payload: dict[str, Any],
        request_id: str,
    ) -> CallOutcome[PersonalityCandidate]:
        with self._session_factory() as session:
            allowed = self._model_call_budget.try_reserve(
                session,
                pair_id,
                self._clock.now(),
            )
        if not allowed:
            return CallOutcome(
                value=None,
                first_parse_ok=False,
                latency_ms=0,
                fail_reason="daily_model_call_limit",
            )
        outcome = self._model.compile_personality(payload)
        self._log_call(pair_id, request_id, outcome)
        return outcome

    def _log_call(
        self,
        pair_id: str,
        request_id: str,
        outcome: CallOutcome[PersonalityCandidate],
    ) -> None:
        ok = outcome.value is not None
        try:
            with self._session_factory.begin() as session:
                session.add(
                    ModelCallLog(
                        id=str(uuid4()),
                        pair_id=pair_id,
                        request_id=request_id,
                        module="personality",
                        model_name=self._model.model_name,
                        prompt_version=PERSONALITY_PROMPT_VERSION,
                        first_parse_ok=outcome.first_parse_ok,
                        outcome="candidate" if ok else "degraded",
                        input_tokens=outcome.input_tokens,
                        output_tokens=outcome.output_tokens,
                        latency_ms=outcome.latency_ms,
                        degraded=not ok,
                        fail_reason=outcome.fail_reason,
                        created_at=self._clock.now(),
                    )
                )
        except Exception:  # pragma: no cover - 日志失败不阻断业务
            logger.exception("model_call_log write failed")
