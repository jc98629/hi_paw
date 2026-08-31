"""Stage 3 shared chat: ten-step pipeline with the controlled pet agent.

流程与降级规则来自《后端接入交接文档》第 4/5/8/12 节;所有状态变更由
确定性代码执行,模型只输出建议。同一 Pair 内消息时间戳严格递增(不依赖
时钟单调),保证排序稳定与 after_id 增量轮询正确;每日性格演化在下一条
消息提交后惰性补偿执行,避免外部模型阻塞双方看到用户消息。
"""

import logging
from datetime import UTC, datetime, timedelta
from threading import Condition, RLock
from typing import Any, Literal, cast
from uuid import uuid4

from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.clock import Clock
from app.errors import DomainError
from app.models import ChatMessage, ModelCallLog, PairMember, Pet, SafetyModelCallLog, User
from app.modules.model_budget import ModelCallBudget
from app.modules.pairing import AppSnapshot, PairingModule, ViewerContext
from app.modules.personality import PersonalityModule
from app.modules.risk_rules import hits_high_risk
from app.services.model_client import (
    FIXED_SAFETY_REPLY,
    CallOutcome,
    InterceptionDecision,
    ModelClient,
    SafetyOutput,
    SharedReplyOutput,
)
from app.services.prompts import (
    INTERCEPTION_PROMPT_VERSION,
    SAFETY_PROMPT_VERSION,
    SHARED_REPLY_PROMPT_VERSION,
)

logger = logging.getLogger(__name__)

_RECENT_MESSAGES_FOR_MODEL = 12
_RECENT_MESSAGES_FOR_SAFETY = 6

_EGG_STAGES = {"egg_day_0", "egg_day_1", "egg_day_2", "ready"}

SAFETY_SENDER_NAME = "安全模块"


class ChatMessageSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    sender_type: Literal["user", "pet", "safety"]
    sender_role: str | None = None  # a | b,仅用户消息
    sender_nickname: str
    content: str
    created_at: datetime


class SendMessageResult(BaseModel):
    user_message: ChatMessageSnapshot
    agent_message: ChatMessageSnapshot | None = None
    snapshot: AppSnapshot
    replayed: bool = False


class ChatModule:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        pairing: PairingModule,
        personality: PersonalityModule,
        clock: Clock,
        model_client: ModelClient,
        model_call_budget: ModelCallBudget,
        *,
        conversation_timeout_minutes: int = 30,
        safety_log_retention_days: int = 30,
    ) -> None:
        self._session_factory = session_factory
        self._pairing = pairing
        self._personality = personality
        self._clock = clock
        self._model = model_client
        self._model_call_budget = model_call_budget
        self._conversation_timeout = timedelta(minutes=conversation_timeout_minutes)
        self._safety_log_retention = timedelta(days=safety_log_retention_days)
        self._write_lock = RLock()
        self._pipeline_condition = Condition()
        self._next_pipeline_ticket_by_pair: dict[str, int] = {}
        self._serving_pipeline_ticket_by_pair: dict[str, int] = {}

    def purge_expired_safety_logs(self) -> None:
        """应用启动时主动执行，避免没有后续高风险请求时日志无限保留。"""
        with self._session_factory.begin() as session:
            self._purge_expired_safety_logs(session, self._clock.now())

    # ------------------------------------------------------------------
    # 读
    # ------------------------------------------------------------------

    def list_messages(
        self,
        viewer: ViewerContext,
        *,
        after_id: str | None = None,
        limit: int = 50,
    ) -> list[ChatMessageSnapshot]:
        clean_limit = max(1, min(limit, 50))
        with self._session_factory() as session:
            self._require_member(session, viewer)
            query = (
                select(ChatMessage)
                .where(ChatMessage.pair_id == viewer.pair_id)
                .order_by(ChatMessage.created_at.asc())
            )
            if after_id:
                anchor = session.get(ChatMessage, after_id)
                if anchor is not None and anchor.pair_id == viewer.pair_id:
                    query = query.where(ChatMessage.created_at > anchor.created_at)
            rows = session.scalars(query.limit(clean_limit)).all()
            return [self._to_snapshot(session, row) for row in rows]

    # ------------------------------------------------------------------
    # 写:十步处理管线(交接文档第 5 节)
    # ------------------------------------------------------------------

    def send_message(
        self,
        viewer: ViewerContext,
        content: str,
        *,
        idempotency_key: str,
    ) -> SendMessageResult:
        clean_content = content.strip()
        if not 1 <= len(clean_content) <= 1000:
            raise DomainError("MESSAGE_INVALID", "消息需要 1–1000 个字符")
        clean_key = idempotency_key.strip()
        if not 1 <= len(clean_key) <= 64:
            raise DomainError("IDEMPOTENCY_KEY_INVALID", "幂等键需要 1–64 个字符")

        # SQLite 忽略 SELECT FOR UPDATE;进程写锁 + idempotency 唯一约束兜底
        # 并发,与阶段 1/2 的边界一致。
        try:
            with self._write_lock:
                user_snapshot, agent_snapshot, replayed, pipeline_ticket = (
                    self._persist_user_locked(viewer, clean_content, clean_key)
                )
        except IntegrityError:
            prior = self._lookup_idempotent(viewer, clean_key)
            if prior is None:
                raise
            replay_user, replay_agent = prior
            return SendMessageResult(
                user_message=replay_user,
                agent_message=replay_agent,
                snapshot=self._pairing.get_app_snapshot(viewer),
                replayed=True,
            )

        if replayed:
            return SendMessageResult(
                user_message=user_snapshot,
                agent_message=agent_snapshot,
                snapshot=self._pairing.get_app_snapshot(viewer),
                replayed=True,
            )

        assert pipeline_ticket is not None
        agent_snapshot = self._run_pipeline_in_order(
            viewer,
            user_snapshot.id,
            pipeline_ticket,
        )
        return SendMessageResult(
            user_message=user_snapshot,
            agent_message=agent_snapshot,
            snapshot=self._pairing.get_app_snapshot(viewer),
            replayed=False,
        )

    def _persist_user_locked(
        self, viewer: ViewerContext, content: str, idempotency_key: str
    ) -> tuple[ChatMessageSnapshot, ChatMessageSnapshot | None, bool, int | None]:
        # 事务一:用户消息立即落库并提交——对方轮询不必等模型管线跑完
        # (真实模型下单次插话判断约 3–10s,耦合可见性会造成"十几秒延迟")。
        with self._session_factory.begin() as session:
            self._require_member(session, viewer)
            prior = session.scalar(
                select(ChatMessage).where(ChatMessage.idempotency_key == idempotency_key)
            )
            if prior is not None:
                if prior.sender_user_id == viewer.user_id and prior.content == content:
                    replay_user = self._to_snapshot(session, prior)
                    replay_agent = self._next_agent_snapshot(session, viewer.pair_id, prior)
                    return replay_user, replay_agent, True, None
                raise DomainError(
                    "IDEMPOTENCY_CONFLICT", "这个幂等键已经用于不同的提交", status_code=409
                )

            now = self._next_timestamp(session, viewer.pair_id, self._clock.now())
            user_row = ChatMessage(
                id=str(uuid4()),
                pair_id=viewer.pair_id,
                sender_type="user",
                sender_user_id=viewer.user_id,
                content=content,
                idempotency_key=idempotency_key,
                created_at=now,
            )
            session.add(user_row)
            session.flush()
            user_snapshot = self._to_snapshot(session, user_row)

        pipeline_ticket = self._next_pipeline_ticket_by_pair.get(viewer.pair_id, 0)
        self._next_pipeline_ticket_by_pair[viewer.pair_id] = pipeline_ticket + 1
        return user_snapshot, None, False, pipeline_ticket

    def _run_pipeline_in_order(
        self,
        viewer: ViewerContext,
        user_message_id: str,
        pipeline_ticket: int,
    ) -> ChatMessageSnapshot | None:
        with self._pipeline_condition:
            while pipeline_ticket != self._serving_pipeline_ticket_by_pair.get(viewer.pair_id, 0):
                self._pipeline_condition.wait()
        try:
            # 用户消息已经独立提交；同一 Pair 的模型管线仍按发送顺序串行。
            self._personality.ensure_daily_evolve(viewer.pair_id)

            # 事务二:插话判断与回复生成;失败不影响已可见的用户消息。
            with self._session_factory.begin() as session:
                agent_row = self._run_pipeline(session, viewer, user_message_id)
                return self._to_snapshot(session, agent_row) if agent_row is not None else None
        finally:
            with self._pipeline_condition:
                self._serving_pipeline_ticket_by_pair[viewer.pair_id] = pipeline_ticket + 1
                self._pipeline_condition.notify_all()

    # ------------------------------------------------------------------
    # 管线:确定性防线 → 插话判断 → action 分支 → 回复 → 校验 → 建消息
    # ------------------------------------------------------------------

    def _run_pipeline(
        self, session: Session, viewer: ViewerContext, user_message_id: str
    ) -> ChatMessage | None:
        pair_id = viewer.pair_id
        user_row = session.get(ChatMessage, user_message_id)
        if user_row is None:
            return None
        pet = session.scalar(select(Pet).where(Pet.pair_id == pair_id))
        if pet is None:
            raise DomainError("PET_NOT_FOUND", "宠物不存在", status_code=404)

        # 连续宠物对话超时复位:发送前惰性检查(交接文档 4.2,默认 30 分钟)。
        if pet.pet_conversation_active and pet.pet_conversation_last_active_at is not None:
            last = self._as_utc(pet.pet_conversation_last_active_at)
            if self._as_utc(user_row.created_at) - last > self._conversation_timeout:
                pet.pet_conversation_active = False

        context = self._build_context(session, viewer, pet, user_row)

        # 确定性防线 1:高风险关键词直接进入安全分支,跳过插话判断,
        # 不消耗额度(蛋阶段/静音同样覆盖,docs/05 §八)。
        if hits_high_risk(user_row.content):
            return self._safety_flow(session, viewer, context, entered_by="keyword_line")

        # 确定性防线 2:蛋阶段普通消息保持沉默,不调用模型(交接文档 5.2)。
        if pet.stage in _EGG_STAGES:
            return None

        # 每 Pair 每日额度:超限后宠物静默,用户消息正常,不报错。
        if not self._model_call_budget.try_reserve(
            session,
            pair_id,
            user_row.created_at,
        ):
            return None

        # 插话判断;无效输出按 no_reply_once 降级,不改任何状态。
        decision_outcome = self._model.decide_interception(context["interception_payload"])
        decision = decision_outcome.value
        self._log_call(
            session,
            pair_id,
            request_id=user_row.id,
            module="interception",
            prompt_version=INTERCEPTION_PROMPT_VERSION,
            outcome=decision_outcome,
            outcome_label=decision.action if decision is not None else "no_reply_once",
        )
        if decision is None:
            return None
        return self._dispatch_action(session, viewer, context, decision)

    def _dispatch_action(
        self,
        session: Session,
        viewer: ViewerContext,
        context: dict[str, Any],
        decision: InterceptionDecision,
    ) -> ChatMessage | None:
        pet: Pet = context["pet"]
        action = decision.action

        if action == "no_reply_once":
            return None

        if action == "enter_mute":
            pet.is_muted = True
            pet.pet_conversation_active = False
            return None

        if action == "reply_safety":
            return self._safety_flow(session, viewer, context, entered_by="interception")

        # exit_mute_and_reply / reply_normal / reply_boundary → 共享回复。
        boundary_mode = action == "reply_boundary" or decision.reason_code == "boundary_request"
        if action == "exit_mute_and_reply":
            # 解除静音先执行;回复生成失败时静音保持解除(交接文档 4.1)。
            pet.is_muted = False

        # 插话判断已经消耗一次调用；共享回复前再次核对，保证每日额度
        # 是严格上限，而不是一次管线开始时的宽松门槛。
        if not self._model_call_budget.try_reserve(
            session,
            context["pair_id"],
            self._clock.now(),
        ):
            return None

        reply_outcome = self._model.generate_shared_reply(
            self._shared_payload(context, decision, boundary_mode)
        )
        reply = reply_outcome.value
        if reply is not None and not self._reply_is_valid(reply, boundary_mode):
            reply = None

        if reply is not None and reply.escalation_required:
            # 共享回复二次识别高风险:丢弃 reply,升级安全模块(交接文档 5.2)。
            self._log_call(
                session,
                context["pair_id"],
                request_id=context["request_id"],
                module="shared_reply",
                prompt_version=SHARED_REPLY_PROMPT_VERSION,
                outcome=reply_outcome,
                outcome_label="escalated_to_safety",
            )
            return self._safety_flow(session, viewer, context, entered_by="escalation")

        self._log_call(
            session,
            context["pair_id"],
            request_id=context["request_id"],
            module="shared_reply",
            prompt_version=SHARED_REPLY_PROMPT_VERSION,
            outcome=reply_outcome,
            outcome_label="message_created" if reply is not None else "no_message",
        )
        if reply is None:
            return None  # 共享回复失败:不创建宠物消息,记录失败(交接文档 12)。

        now = self._next_timestamp(session, context["pair_id"], self._clock.now())
        agent_row = ChatMessage(
            id=str(uuid4()),
            pair_id=context["pair_id"],
            sender_type="pet",
            sender_user_id=None,
            content=reply.reply,
            idempotency_key=None,
            in_reply_to_message_id=context["request_id"],
            created_at=now,
        )
        session.add(agent_row)
        pet.pet_conversation_active = True
        pet.pet_conversation_last_active_at = now
        return agent_row

    def _safety_flow(
        self, session: Session, viewer: ViewerContext, context: dict[str, Any], *, entered_by: str
    ) -> ChatMessage:
        """高风险安全回复:系统安全模块身份;失败直接用固定模板,不静默。"""
        pet: Pet = context["pet"]
        pet.pet_conversation_active = False  # 结束连续宠物对话;不改静音(交接文档 8)。

        outcome = self._model.generate_safety_reply(context["safety_payload"])
        safety_reply = outcome.value
        safety_reply_valid = safety_reply is not None and self._safety_reply_is_valid(safety_reply)
        outcome_label: str
        if safety_reply_valid and safety_reply is not None:
            logged_outcome = outcome
            outcome_label = safety_reply.risk_type
        else:
            reply_text = FIXED_SAFETY_REPLY
            logged_outcome = CallOutcome[SafetyOutput](
                value=None,
                first_parse_ok=outcome.first_parse_ok,
                latency_ms=outcome.latency_ms,
                fail_reason=outcome.fail_reason or "unsafe_safety_output",
                input_tokens=outcome.input_tokens,
                output_tokens=outcome.output_tokens,
            )
            outcome_label = "fixed_template"
        # MVP 不直接展示未经独立审核的模型高风险文案。模型只提供风险分类，
        # 用户始终看到产品审核过的确定性模板，避免宠物化、虚假承诺或伤害细节穿透。
        reply_text = FIXED_SAFETY_REPLY
        self._log_call(
            session,
            context["pair_id"],
            request_id=context["request_id"],
            module="safety",
            prompt_version=SAFETY_PROMPT_VERSION,
            outcome=logged_outcome,
            outcome_label=outcome_label,
        )

        now = self._next_timestamp(session, context["pair_id"], self._clock.now())
        agent_row = ChatMessage(
            id=str(uuid4()),
            pair_id=context["pair_id"],
            sender_type="safety",
            sender_user_id=None,
            content=reply_text,
            idempotency_key=None,
            in_reply_to_message_id=context["request_id"],
            created_at=now,
        )
        session.add(agent_row)
        return agent_row

    @staticmethod
    def _safety_reply_is_valid(reply: SafetyOutput) -> bool:
        """验证模型风险分类元数据与候选文案的最低一致性。"""
        channels = set(reply.recommended_channels)
        if not channels or not reply.asks_immediate_safety:
            return False
        if any(channel not in reply.reply for channel in channels):
            return False
        required_channel = {
            "self_harm_immediate": "110",
            "medical_emergency": "120",
            "violence_immediate": "110",
            "severe_distress": "12356",
        }.get(reply.risk_type)
        return required_channel is None or required_channel in channels

    @staticmethod
    def _reply_is_valid(reply: SharedReplyOutput, boundary_mode: bool) -> bool:
        if reply.response_mode != ("boundary" if boundary_mode else "normal"):
            return False
        return reply.memory_used_ids == []  # MVP:不得引用记忆(交接文档第 10 节)

    # ------------------------------------------------------------------
    # 上下文组装
    # ------------------------------------------------------------------

    def _build_context(
        self, session: Session, viewer: ViewerContext, pet: Pet, user_row: ChatMessage
    ) -> dict[str, Any]:
        members = session.execute(
            select(PairMember, User)
            .join(User, User.id == PairMember.user_id)
            .where(PairMember.pair_id == viewer.pair_id)
            .order_by(PairMember.role)
        ).all()
        nickname_by_user = {user.id: user.nickname for _membership, user in members}
        role_by_user = {membership.user_id: membership.role for membership, _user in members}
        partner_nickname = next(
            (
                nickname_by_user[user_id]
                for user_id in nickname_by_user
                if user_id != viewer.user_id
            ),
            "",
        )
        pet_name = pet.name or ""
        pet_stage = "egg" if pet.stage in _EGG_STAGES else "hatched"
        recent_rows = session.scalars(
            select(ChatMessage)
            .where(
                ChatMessage.pair_id == viewer.pair_id,
                ChatMessage.created_at <= user_row.created_at,
            )
            .order_by(ChatMessage.created_at.desc())
            .limit(_RECENT_MESSAGES_FOR_MODEL)
        ).all()
        recent = [
            self._model_message(row, nickname_by_user, role_by_user, pet_name)
            for row in reversed(recent_rows)
        ]
        recent_includes_user = any(row.id == user_row.id for row in recent_rows)

        interception_payload: dict[str, Any] = {
            "current_message": user_row.content,
            "sender_name": viewer.nickname,
            "partner_name": partner_nickname,
            "pet_name": pet_name,
            "pet_stage": pet_stage,
            "recent_messages": recent if not recent_includes_user else recent[:-1],
            "is_muted": pet.is_muted,
            "pet_conversation_active": pet.pet_conversation_active,
        }
        safety_payload: dict[str, Any] = {
            "current_message": user_row.content,
            "sender_name": viewer.nickname,
            "recent_messages": interception_payload["recent_messages"][
                -_RECENT_MESSAGES_FOR_SAFETY:
            ],
            "user_region": "中国大陆",
        }
        return {
            "pair_id": viewer.pair_id,
            "request_id": user_row.id,
            "pet": pet,
            "nickname_by_user": nickname_by_user,
            "interception_payload": interception_payload,
            "safety_payload": safety_payload,
        }

    def _shared_payload(
        self, context: dict[str, Any], decision: InterceptionDecision, boundary_mode: bool
    ) -> dict[str, Any]:
        pet: Pet = context["pet"]
        interception: dict[str, Any] = context["interception_payload"]
        profile = pet.personality_profile or {}
        active_traits = [
            {"name": str(row.get("name", "")), "level": int(row.get("level", 0))}
            for row in profile.get("active_traits", [])
        ]
        if not active_traits:
            active_traits = [{"name": "温柔", "level": 1}]
        return {
            "decision_action": decision.action,
            "decision_reason_code": decision.reason_code,
            "current_message": interception["current_message"],
            "sender_name": interception["sender_name"],
            "partner_name": interception["partner_name"],
            "pet_name": interception["pet_name"] or "宠物",
            "pet_stage": "hatched",
            "active_traits": active_traits,
            "recent_messages": interception["recent_messages"],
            "relevant_memories": [],  # MVP 固定传空(交接文档第 10 节)
        }

    def _model_message(
        self,
        row: ChatMessage,
        nickname_by_user: dict[str, str],
        role_by_user: dict[str, str],
        pet_name: str,
    ) -> dict[str, Any]:
        if row.sender_type == "user":
            role = role_by_user.get(row.sender_user_id or "", "a")
            return {
                "id": row.id,
                "sender_type": f"user_{role}",
                "sender_name": nickname_by_user.get(row.sender_user_id or "", ""),
                "content": row.content,
                "created_at": row.created_at.isoformat(),
            }
        sender = pet_name or "宠物" if row.sender_type == "pet" else SAFETY_SENDER_NAME
        return {
            "id": row.id,
            "sender_type": row.sender_type,
            "sender_name": sender,
            "content": row.content,
            "created_at": row.created_at.isoformat(),
        }

    # ------------------------------------------------------------------
    # 基础设施
    # ------------------------------------------------------------------

    def _to_snapshot(self, session: Session, row: ChatMessage) -> ChatMessageSnapshot:
        if row.sender_type == "user":
            nickname = ""
            role: str | None = None
            if row.sender_user_id:
                user = session.get(User, row.sender_user_id)
                nickname = user.nickname if user else ""
                membership = session.scalar(
                    select(PairMember).where(PairMember.user_id == row.sender_user_id)
                )
                role = membership.role if membership else None
            return ChatMessageSnapshot(
                id=row.id,
                sender_type="user",
                sender_role=role,
                sender_nickname=nickname,
                content=row.content,
                created_at=row.created_at,
            )
        if row.sender_type == "pet":
            pet = session.scalar(select(Pet).where(Pet.pair_id == row.pair_id))
            nickname = pet.name if pet and pet.name else "宠物"
        else:
            nickname = SAFETY_SENDER_NAME
        sender_type = cast(Literal["pet", "safety"], row.sender_type)
        return ChatMessageSnapshot(
            id=row.id,
            sender_type=sender_type,
            sender_role=None,
            sender_nickname=nickname,
            content=row.content,
            created_at=row.created_at,
        )

    def _next_agent_snapshot(
        self, session: Session, pair_id: str, user_row: ChatMessage
    ) -> ChatMessageSnapshot | None:
        row = session.scalar(
            select(ChatMessage)
            .where(
                ChatMessage.pair_id == pair_id,
                ChatMessage.sender_type != "user",
                ChatMessage.in_reply_to_message_id == user_row.id,
            )
            .limit(1)
        )
        return self._to_snapshot(session, row) if row is not None else None

    def _lookup_idempotent(
        self, viewer: ViewerContext, idempotency_key: str
    ) -> tuple[ChatMessageSnapshot, ChatMessageSnapshot | None] | None:
        with self._session_factory() as session:
            prior = session.scalar(
                select(ChatMessage).where(ChatMessage.idempotency_key == idempotency_key)
            )
            if prior is None or prior.sender_user_id != viewer.user_id:
                return None
            return self._to_snapshot(session, prior), self._next_agent_snapshot(
                session, viewer.pair_id, prior
            )

    def _require_member(self, session: Session, viewer: ViewerContext) -> None:
        membership = session.scalar(
            select(PairMember).where(
                PairMember.pair_id == viewer.pair_id,
                PairMember.user_id == viewer.user_id,
            )
        )
        if membership is None:
            raise DomainError("PAIR_NOT_FOUND", "关系不存在", status_code=404)

    def _next_timestamp(self, session: Session, pair_id: str, now: datetime) -> datetime:
        """同一 Pair 内消息时间戳严格递增:冻结时钟/同秒连发也不会乱序。"""
        latest = session.scalar(
            select(func.max(ChatMessage.created_at)).where(ChatMessage.pair_id == pair_id)
        )
        if latest is not None:
            latest_utc = self._as_utc(latest)
            if now <= latest_utc:
                return latest_utc + timedelta(microseconds=1)
        return now

    def _log_call(
        self,
        session: Session,
        pair_id: str,
        *,
        request_id: str,
        module: str,
        prompt_version: str,
        outcome: CallOutcome[Any],
        outcome_label: str,
    ) -> None:
        ok = outcome.value is not None
        if module == "safety":
            now = self._clock.now()
            self._purge_expired_safety_logs(session, now)
            session.add(
                SafetyModelCallLog(
                    id=str(uuid4()),
                    pair_id=pair_id,
                    request_id=request_id,
                    model_name=self._model.model_name,
                    prompt_version=prompt_version,
                    first_parse_ok=outcome.first_parse_ok,
                    risk_type=outcome_label,
                    input_tokens=outcome.input_tokens,
                    output_tokens=outcome.output_tokens,
                    latency_ms=outcome.latency_ms,
                    degraded=not ok,
                    fail_reason=outcome.fail_reason,
                    created_at=now,
                )
            )
            return
        session.add(
            ModelCallLog(
                id=str(uuid4()),
                pair_id=pair_id,
                request_id=request_id,
                module=module,
                model_name=self._model.model_name,
                prompt_version=prompt_version,
                first_parse_ok=outcome.first_parse_ok,
                outcome=outcome_label,
                input_tokens=outcome.input_tokens,
                output_tokens=outcome.output_tokens,
                latency_ms=outcome.latency_ms,
                degraded=not ok,
                fail_reason=outcome.fail_reason,
                created_at=self._clock.now(),
            )
        )

    def _purge_expired_safety_logs(self, session: Session, now: datetime) -> None:
        session.execute(
            delete(SafetyModelCallLog).where(
                SafetyModelCallLog.created_at < now - self._safety_log_retention
            )
        )

    @staticmethod
    def _as_utc(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
