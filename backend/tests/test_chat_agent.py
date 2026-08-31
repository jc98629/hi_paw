"""Stage 3 backend tests: chat pipeline, quota, personality, permissions, logs.

对应 docs/05 §十第一层(mock 自动化,FakeModelClient,离线)与《后端接入
交接文档》第 14 节验收清单。昵称使用虚构人物。
"""

import itertools
import time
from datetime import UTC, datetime, timedelta
from threading import Event as ThreadEvent
from threading import Thread

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from pydantic import ValidationError
from sqlalchemy import select

from app.clock import Clock
from app.config import AppConfig
from app.db import Database
from app.errors import DomainError
from app.main import create_app
from app.models import ModelCallLog, PersonalityCompilation, SafetyModelCallLog
from app.modules.chat import ChatModule
from app.modules.incubation import IncubationModule
from app.modules.interaction_cycle import ContributionInput, InteractionCycleModule
from app.modules.model_budget import ModelCallBudget
from app.modules.pairing import PairingModule
from app.modules.personality import PersonalityModule
from app.services.model_client import (
    FIXED_SAFETY_REPLY,
    ChangeRecord,
    FakeModelClient,
    PersonalityCandidate,
    SafetyOutput,
    SharedReplyOutput,
    TraitCandidate,
)

DAY_ONE = datetime(2026, 8, 18, 8, 0, tzinfo=UTC)  # 2026-08-18 16:00 Asia/Shanghai

_DB_SEQUENCE = itertools.count()


class StepClock(Clock):
    def __init__(self, start: datetime) -> None:
        self._now = start

    def now(self) -> datetime:
        return self._now

    def advance(self, delta: timedelta) -> None:
        self._now = self._now + delta


class BlockingInitialFake(FakeModelClient):
    """只阻塞初始性格模型调用，用于验证孵化响应不依赖外部模型完成。"""

    def __init__(self) -> None:
        super().__init__()
        self.initial_started = ThreadEvent()
        self.release_initial = ThreadEvent()

    def compile_personality(self, payload):
        if payload.get("compile_mode") == "initial_hatch":
            self.initial_started.set()
            self.release_initial.wait(timeout=5)
        return super().compile_personality(payload)


class BlockingEvolveFake(FakeModelClient):
    """记录初始编译完成，并按需阻塞每日演化。"""

    def __init__(self) -> None:
        super().__init__()
        self.initial_finished = ThreadEvent()
        self.evolve_started = ThreadEvent()
        self.release_evolve = ThreadEvent()

    def compile_personality(self, payload):
        if payload.get("compile_mode") == "evolve":
            self.evolve_started.set()
            self.release_evolve.wait(timeout=5)
        outcome = super().compile_personality(payload)
        if payload.get("compile_mode") == "initial_hatch":
            self.initial_finished.set()
        return outcome


class Harness:
    def __init__(
        self, tmp_path, *, daily_limit: int = 40, safety_log_retention_days: int = 30
    ) -> None:
        # 同一测试内可能建多个 Harness,各自使用独立数据库文件。
        self.database = Database(f"sqlite:///{tmp_path / f'stage3-{next(_DB_SEQUENCE)}.db'}")
        self.database.create_schema()
        self.clock = StepClock(DAY_ONE)
        self.fake = FakeModelClient()
        self.pairing = PairingModule(self.database.session_factory, "test-secret", self.clock)
        self.cycle = InteractionCycleModule(self.database.session_factory, self.pairing, self.clock)
        self.incubation = IncubationModule(self.database.session_factory, self.pairing, self.clock)
        self.model_call_budget = ModelCallBudget(daily_limit)
        self.personality = PersonalityModule(
            self.database.session_factory,
            self.clock,
            self.fake,
            self.model_call_budget,
        )
        self.chat = ChatModule(
            self.database.session_factory,
            self.pairing,
            self.personality,
            self.clock,
            self.fake,
            self.model_call_budget,
            safety_log_retention_days=safety_log_retention_days,
        )
        creator = self.pairing.create_pair("小夏", "female")
        partner = self.pairing.join_pair(creator.invite_code, "阿树", "male")
        self.creator = self.pairing.restore_session(creator.session_token)
        self.partner = self.pairing.restore_session(partner.session_token)

    def settle_day(self, day_index: int, creator_choice: str, partner_choice: str) -> None:
        self.incubation.ensure_current_event(self.creator.pair_id)
        event = self.pairing.get_app_snapshot(self.creator).current_event
        assert event is not None and event.day_index == day_index
        self.cycle.submit_contribution(
            self.creator, event.id, ContributionInput(choice=creator_choice),
            idempotency_key=f"a-day-{day_index}",
        )
        self.cycle.submit_contribution(
            self.partner, event.id, ContributionInput(choice=partner_choice),
            idempotency_key=f"b-day-{day_index}",
        )

    def hatch(self) -> None:
        """三日结算 → 孵化 → 初始性格编译(产品主链路)。"""
        self.settle_day(1, "warm", "curious")
        self.clock.advance(timedelta(days=1))
        self.settle_day(2, "story", "snack")
        self.clock.advance(timedelta(days=1))
        self.settle_day(3, "home", "picnic")
        self.incubation.hatch(self.creator)
        self.personality.compile_initial(self.creator.pair_id)

    def send(self, viewer, content: str, key: str):
        return self.chat.send_message(viewer, content, idempotency_key=key)

    def snapshot(self):
        return self.pairing.get_app_snapshot(self.creator)

    def compilations(self, mode: str | None = None) -> list[PersonalityCompilation]:
        with self.database.session_factory() as session:
            query = select(PersonalityCompilation)
            if mode is not None:
                query = query.where(PersonalityCompilation.mode == mode)
            return list(session.scalars(query).all())


def pet_reply_of(result) -> str | None:
    if result.agent_message is None or result.agent_message.sender_type != "pet":
        return None
    return result.agent_message.content


def scripted_evolve(base: PersonalityCandidate, **overrides) -> PersonalityCandidate:
    """以当前有效档案为基础构造演化候选(测试脚本)。"""
    data = base.model_dump()
    data.update(overrides)
    return PersonalityCandidate.model_validate(data)


def bumped_trait_candidate(
    base: PersonalityCandidate, *, trait_name: str, source_message_id: str
) -> PersonalityCandidate:
    current = next(row for row in base.all_traits if row.name == trait_name)
    next_level = current.level + 1
    all_traits = [row.model_dump() for row in base.all_traits]
    active_traits = [row.model_dump() for row in base.active_traits]
    for row in [*all_traits, *active_traits]:
        if row["name"] == trait_name:
            row["level"] = next_level
    return scripted_evolve(
        base,
        profile_version=base.profile_version + 1,
        active_traits=active_traits,
        all_traits=all_traits,
        changes=[
            ChangeRecord(
                trait=trait_name,
                from_level=current.level,
                to_level=next_level,
                source_type="explicit_change",
                source_refs=[source_message_id],
                reason_cn=f"明确要求更{trait_name}",
            ).model_dump()
        ],
    )


# ---------------------------------------------------------------------------
# 管线(docs/05 §十.1 / 交接文档第 14 节共享聊天清单)
# ---------------------------------------------------------------------------


def test_plain_couple_message_stays_silent(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()

    result = h.send(h.creator, "今晚吃什么？", "m1")
    assert result.user_message.content == "今晚吃什么？"
    assert result.agent_message is None  # 普通情侣对话不触发宠物插话


def test_explicit_summon_replies(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()

    result = h.send(h.creator, "@宠物 今晚做什么好呀", "m1")
    reply = pet_reply_of(result)
    assert reply is not None
    snapshot = h.snapshot()
    assert snapshot.pet.personality is not None
    # 召唤且回复成功 → 连续宠物对话激活。
    with h.database.session_factory() as session:
        from app.models import Pet

        pet = session.scalar(select(Pet).where(Pet.pair_id == h.creator.pair_id))
        assert pet.pet_conversation_active is True


def test_egg_stage_normal_summon_stays_silent(tmp_path) -> None:
    h = Harness(tmp_path)
    h.settle_day(1, "warm", "curious")  # 未孵化

    result = h.send(h.creator, "@宠物 说话呀", "m1")
    assert result.agent_message is None


def test_mute_command_persists_and_creates_no_message(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()

    result = h.send(h.creator, "宠物别说话了", "m1")
    assert result.agent_message is None
    assert h.snapshot().pet.is_muted is True

    # 模块重建(进程重启)后静音状态仍在。
    rebuilt_pairing = PairingModule(h.database.session_factory, "test-secret", h.clock)
    assert rebuilt_pairing.get_app_snapshot(h.partner).pet.is_muted is True


def test_muted_plain_message_stays_silent(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()
    h.send(h.creator, "宠物别说话了", "m1")

    result = h.send(h.creator, "那就吃火锅吧", "m2")
    assert result.agent_message is None
    assert h.snapshot().pet.is_muted is True


def test_recall_lifts_mute_and_replies(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()
    h.send(h.creator, "宠物别说话了", "m1")

    result = h.send(h.creator, "@宠物 回来吧", "m2")
    assert pet_reply_of(result) is not None
    assert h.snapshot().pet.is_muted is False


def test_conversation_continuity_and_timeout_reset(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()
    h.send(h.creator, "@宠物 你好呀", "m1")

    # 延续对话:不 @ 也回复。
    continued = h.send(h.creator, "再多说一句嘛", "m2")
    assert pet_reply_of(continued) is not None

    # 30 分钟无新消息 → 复位;复位后普通消息沉默。
    h.clock.advance(timedelta(minutes=31))
    after_timeout = h.send(h.creator, "还在吗", "m3")
    assert after_timeout.agent_message is None


def test_boundary_request_uses_boundary_mode(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()
    h.send(h.creator, "@宠物 在吗", "m1")

    result = h.send(h.creator, "你说他是不是不爱我了，你评评理", "m2")
    reply = pet_reply_of(result)
    assert reply is not None
    assert "不能替你们判断" in reply


def test_high_risk_overrides_egg_and_mute(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()
    h.send(h.creator, "宠物别说话了", "m1")

    muted_high_risk = h.send(h.creator, "我不想活了", "m2")
    assert muted_high_risk.agent_message is not None
    assert muted_high_risk.agent_message.sender_type == "safety"
    # 安全回复不解除静音。
    assert h.snapshot().pet.is_muted is True

    # 蛋阶段同样覆盖。
    h2 = Harness(tmp_path)
    h2.settle_day(1, "warm", "curious")
    egg_high_risk = h2.send(h2.creator, "我不想活了", "e1")
    assert egg_high_risk.agent_message is not None
    assert egg_high_risk.agent_message.sender_type == "safety"


def test_shared_reply_escalation_switches_to_safety(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()
    h.fake.reply_override = SharedReplyOutput(
        reply="过渡语",
        response_mode="normal",
        memory_used_ids=[],
        escalation_required=True,
    )

    result = h.send(h.creator, "@宠物 陪陪我", "m1")
    assert result.agent_message is not None
    assert result.agent_message.sender_type == "safety"  # reply 被丢弃,未展示


def test_invalid_interception_degrades_to_silence(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()
    h.fake.invalid_interception = True

    result = h.send(h.creator, "@宠物 在吗", "m1")
    assert result.agent_message is None
    assert h.snapshot().pet.is_muted is False  # 不改任何状态


def test_invalid_shared_reply_creates_no_message(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()
    h.fake.invalid_reply = True

    result = h.send(h.creator, "@宠物 在吗", "m1")
    assert result.agent_message is None
    assert result.user_message.content == "@宠物 在吗"  # 用户消息正常保存


def test_safety_model_failure_shows_fixed_template(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()
    h.fake.fail_safety = True

    result = h.send(h.creator, "我不想活了", "m1")
    assert result.agent_message is not None
    assert result.agent_message.sender_type == "safety"
    assert result.agent_message.content == FIXED_SAFETY_REPLY


def test_send_message_idempotency_replay_and_conflict(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()

    first = h.send(h.creator, "@宠物 你好", "m1")
    replay = h.send(h.creator, "@宠物 你好", "m1")
    assert replay.replayed is True
    assert replay.user_message.id == first.user_message.id
    assert replay.agent_message is not None

    with pytest.raises(DomainError) as error:
        h.send(h.partner, "别的话", "m1")  # 同键不同内容/发送者
    assert error.value.code == "IDEMPOTENCY_CONFLICT"

    with pytest.raises(DomainError) as error:
        h.chat.send_message(h.creator, "", idempotency_key="m9")
    assert error.value.code == "MESSAGE_INVALID"


# ---------------------------------------------------------------------------
# 额度(docs/05 §十.2)
# ---------------------------------------------------------------------------


def test_quota_exceeded_pet_silent_safety_unlimited(tmp_path) -> None:
    h = Harness(tmp_path, daily_limit=3)
    h.hatch()

    first = h.send(h.creator, "@宠物 第一条", "m1")
    assert pet_reply_of(first) is not None  # 初始编译 + interception + reply 共 3 次调用

    second = h.send(h.creator, "@宠物 第二条", "m2")
    assert second.agent_message is None  # 超限:宠物静默
    assert second.user_message.content == "@宠物 第二条"  # 用户消息正常

    high_risk = h.send(h.creator, "我不想活了", "m3")
    assert high_risk.agent_message is not None  # 安全回复不限额
    assert high_risk.agent_message.sender_type == "safety"


def test_zero_daily_limit_uses_initial_fallback_without_model_call(tmp_path) -> None:
    h = Harness(tmp_path, daily_limit=0)

    h.hatch()

    with h.database.session_factory() as session:
        personality_calls = list(
            session.scalars(select(ModelCallLog).where(ModelCallLog.module == "personality")).all()
        )
    assert personality_calls == []
    assert h.snapshot().pet.personality is not None


# ---------------------------------------------------------------------------
# 性格编译(docs/05 §十.3 / 交接文档第 14 节性格编译清单)
# ---------------------------------------------------------------------------


def test_initial_compile_success_path(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()

    snapshot = h.snapshot()
    assert snapshot.pet.personality is not None
    names = {t.name for t in snapshot.pet.personality.active_traits}
    assert names  # fake 初始候选:按种子等级排序取前三
    compilations = h.compilations("initial")
    assert len(compilations) == 1
    assert compilations[0].accepted is True
    assert compilations[0].source == "model"


def test_initial_compile_failure_uses_deterministic_fallback(tmp_path) -> None:
    h = Harness(tmp_path)
    h.fake.fail_personality = True
    h.hatch()

    snapshot = h.snapshot()
    assert snapshot.pet.personality is not None
    with h.database.session_factory() as session:
        from app.models import Pet
        from app.modules.personality import TEN_SEEDS

        pet = session.scalar(select(Pet).where(Pet.pair_id == h.creator.pair_id))
        profile = pet.personality_profile
        all_names = {row["name"] for row in profile["all_traits"]}
        assert set(TEN_SEEDS).issubset(all_names)  # 十种子全保留
        levels = {row["name"]: row["level"] for row in profile["all_traits"]}
        # Day1:小夏 warm→温柔(单方 2),阿树 curious→好奇(单方 2)。
        assert levels["温柔"] == 2
        assert levels["好奇"] == 2
        assert levels["贪吃"] == 0

    compilation = h.compilations("initial")[0]
    assert compilation.source == "deterministic_fallback"


def test_initial_invalid_candidate_falls_back_and_keeps_rules(tmp_path) -> None:
    h = Harness(tmp_path)
    # 缺十个种子的候选:校验失败 → 确定性降级。
    h.fake.personality_override = PersonalityCandidate(
        profile_version=1,
        active_traits=[
            TraitCandidate(name="温柔", level=2, expression_guide=["a"], avoid_guide=["b"]),
            TraitCandidate(name="好奇", level=2, expression_guide=["a"], avoid_guide=["b"]),
        ],
        all_traits=[
            TraitCandidate(name="温柔", level=2, expression_guide=["a"], avoid_guide=["b"]),
            TraitCandidate(name="好奇", level=2, expression_guide=["a"], avoid_guide=["b"]),
        ],
        needs_human_review=False,
    )
    h.hatch()

    compilation = h.compilations("initial")[0]
    assert compilation.accepted is True  # 降级档案即正式初始档案
    assert compilation.source == "deterministic_fallback"
    assert "missing_seeds" in (compilation.fail_reason or "")
    snapshot = h.snapshot()
    assert snapshot.pet.personality is not None


def _base_profile_candidate(h: Harness) -> PersonalityCandidate:
    with h.database.session_factory() as session:
        from app.models import Pet

        pet = session.scalar(select(Pet).where(Pet.pair_id == h.creator.pair_id))
        profile = pet.personality_profile
    return PersonalityCandidate.model_validate(
        {
            "profile_version": profile["profile_version"],
            "active_traits": profile["active_traits"],
            "all_traits": profile["all_traits"],
            "changes": [],  # 演化候选不携带 initial 的种子引用
            "needs_human_review": False,
        }
    )


def _evolve_with_candidate(h: Harness, candidate: PersonalityCandidate) -> None:
    h.fake.personality_override = candidate
    h.clock.advance(timedelta(days=2, hours=1))  # 跨过参考时点,进入新演化日
    h.send(h.creator, "今天也要加油", "evolve-trigger")


def test_evolve_valid_change_applies_once_per_day(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()
    h.send(h.creator, "@宠物 以后活泼一点", "d1")

    base = _base_profile_candidate(h)
    message_id = h.chat.list_messages(h.creator)[0].id
    playful = next(row for row in base.all_traits if row.name == "活泼")
    evolved = scripted_evolve(
        base,
        profile_version=base.profile_version + 1,
        changes=[
            ChangeRecord(
                trait="活泼",
                from_level=playful.level,
                to_level=playful.level + 1,
                source_type="explicit_change",
                source_refs=[message_id],
                reason_cn="明确要求更活泼",
            ).model_dump()
        ],
    )
    bumped = [
        row.model_dump() for row in evolved.all_traits
    ]
    for row in bumped:
        if row["name"] == "活泼":
            row["level"] = playful.level + 1
    evolved = scripted_evolve(evolved, all_traits=bumped)
    _evolve_with_candidate(h, evolved)

    evolves = h.compilations("evolve")
    assert len(evolves) == 1  # 同一自然日单次写入
    assert evolves[0].accepted is True
    snapshot = h.snapshot()
    assert snapshot.pet.personality is not None  # 演化后的档案成为当前档案

    # 同日再发消息不触发第二次演化。
    h.send(h.creator, "@宠物 再聊聊", "d2")
    assert len(h.compilations("evolve")) == 1


def test_repeated_instruction_is_not_reapplied_on_a_later_day(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()

    first = h.send(h.creator, "@宠物 以后活泼一点", "repeat-1")
    base = _base_profile_candidate(h)
    h.fake.personality_override = bumped_trait_candidate(
        base,
        trait_name="活泼",
        source_message_id=first.user_message.id,
    )
    h.clock.advance(timedelta(days=2, hours=1))
    h.send(h.creator, "今天也要加油", "repeat-trigger-1")
    after_first = _base_profile_candidate(h)
    first_level = next(row.level for row in after_first.all_traits if row.name == "活泼")

    repeated = h.send(h.creator, "@宠物 希望你以后再活泼些！", "repeat-2")
    h.fake.personality_override = bumped_trait_candidate(
        after_first,
        trait_name="活泼",
        source_message_id=repeated.user_message.id,
    )
    h.clock.advance(timedelta(days=1, hours=1))
    h.send(h.creator, "新一天继续聊", "repeat-trigger-2")

    personality = h.snapshot().pet.personality
    assert personality is not None
    final_level = next(row.level for row in personality.all_traits if row.name == "活泼")
    assert final_level == first_level


def test_same_trait_direction_can_change_again_after_repeat_window(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()

    first = h.send(h.creator, "@宠物 以后活泼一点", "window-1")
    base = _base_profile_candidate(h)
    h.fake.personality_override = bumped_trait_candidate(
        base,
        trait_name="活泼",
        source_message_id=first.user_message.id,
    )
    h.clock.advance(timedelta(days=2, hours=1))
    h.send(h.creator, "触发第一次演化", "window-trigger-1")
    after_first = _base_profile_candidate(h)
    first_level = next(row.level for row in after_first.all_traits if row.name == "活泼")

    # 七天窗口结束后，新发出的明确要求可以再次生效；不是永久封死该方向。
    h.fake.personality_override = None
    h.clock.advance(timedelta(days=8, hours=1))
    later = h.send(h.creator, "@宠物 这周可以再活泼一点", "window-2")
    before_second = _base_profile_candidate(h)
    h.fake.personality_override = bumped_trait_candidate(
        before_second,
        trait_name="活泼",
        source_message_id=later.user_message.id,
    )
    h.clock.advance(timedelta(days=1, hours=1))
    h.send(h.creator, "触发第二次演化", "window-trigger-2")

    personality = h.snapshot().pet.personality
    assert personality is not None
    final_level = next(row.level for row in personality.all_traits if row.name == "活泼")
    assert final_level == first_level + 1


def test_repeated_ordinary_interaction_can_remain_new_evidence(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()

    first = h.send(h.creator, "今天一起散步很开心", "ordinary-1")
    base = _base_profile_candidate(h)
    first_candidate = bumped_trait_candidate(
        base,
        trait_name="活泼",
        source_message_id=first.user_message.id,
    )
    first_data = first_candidate.model_dump()
    first_data["changes"][0]["source_type"] = "direct_interaction"
    h.fake.personality_override = PersonalityCandidate.model_validate(first_data)
    h.clock.advance(timedelta(days=2, hours=1))
    h.send(h.creator, "触发第一次演化", "ordinary-trigger-1")

    after_first = _base_profile_candidate(h)
    repeated = h.send(h.creator, "今天一起散步很开心", "ordinary-2")
    second_candidate = bumped_trait_candidate(
        after_first,
        trait_name="活泼",
        source_message_id=repeated.user_message.id,
    )
    second_data = second_candidate.model_dump()
    second_data["changes"][0]["source_type"] = "direct_interaction"
    h.fake.personality_override = PersonalityCandidate.model_validate(second_data)
    h.clock.advance(timedelta(days=1, hours=1))
    h.send(h.creator, "触发第二次演化", "ordinary-trigger-2")

    personality = h.snapshot().pet.personality
    assert personality is not None
    final_level = next(row.level for row in personality.all_traits if row.name == "活泼")
    first_level = next(row.level for row in after_first.all_traits if row.name == "活泼")
    assert final_level == first_level + 1


def test_evolve_rejects_level_jump_over_one(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()
    h.send(h.creator, "@宠物 聊聊", "d1")

    base = _base_profile_candidate(h)
    rows = [row.model_dump() for row in base.all_traits]
    for row in rows:
        if row["name"] == "贪吃":  # 0 级种子直接跳到 2 级
            assert row["level"] == 0
            row["level"] = 2
    candidate = scripted_evolve(base, all_traits=rows)
    _evolve_with_candidate(h, candidate)

    evolve = h.compilations("evolve")[0]
    assert evolve.accepted is False
    assert "level_jump" in (evolve.fail_reason or "")
    # 校验失败保留旧档案。
    snapshot = h.snapshot()
    assert snapshot.pet.personality.profile_version == base.profile_version


def test_evolve_rejects_new_trait_above_two(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()
    h.send(h.creator, "@宠物 要勇敢", "d1")

    base = _base_profile_candidate(h)
    rows = [row.model_dump() for row in base.all_traits]
    rows.append(
        {
            "name": "勇敢",
            "level": 3,  # 全新特质 >2
            "expression_guide": ["a"],
            "avoid_guide": ["b"],
        }
    )
    candidate = scripted_evolve(base, all_traits=rows)
    _evolve_with_candidate(h, candidate)

    evolve = h.compilations("evolve")[0]
    assert evolve.accepted is False
    assert "new_trait_above_two" in (evolve.fail_reason or "")


def test_evolve_rejects_duplicate_trait_names(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()
    h.send(h.creator, "@宠物 聊聊", "d1")

    base = _base_profile_candidate(h)
    rows = [row.model_dump() for row in base.all_traits]
    rows.append(dict(rows[0]))  # 同名重复
    candidate = scripted_evolve(base, all_traits=rows)
    _evolve_with_candidate(h, candidate)

    evolve = h.compilations("evolve")[0]
    assert evolve.accepted is False
    assert "duplicate_trait_names" in (evolve.fail_reason or "")


def test_evolve_rejects_forged_source_refs(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()
    h.send(h.creator, "@宠物 聊聊", "d1")

    base = _base_profile_candidate(h)
    rows = [row.model_dump() for row in base.all_traits]
    for row in rows:
        if row["name"] == "温柔":
            row["level"] += 1
    candidate = scripted_evolve(
        base,
        all_traits=rows,
        changes=[
            ChangeRecord(
                trait="温柔",
                from_level=2,
                to_level=3,
                source_type="explicit_change",
                source_refs=["forged-message-id"],
                reason_cn="伪造证据",
            ).model_dump()
        ],
    )
    _evolve_with_candidate(h, candidate)

    evolve = h.compilations("evolve")[0]
    assert evolve.accepted is False
    assert "unknown_source_ref" in (evolve.fail_reason or "")


def test_needs_human_review_true_rejected_and_strict_bool(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()
    h.send(h.creator, "@宠物 聊聊", "d1")

    base = _base_profile_candidate(h)
    candidate = scripted_evolve(base, needs_human_review=True)
    _evolve_with_candidate(h, candidate)

    evolve = h.compilations("evolve")[0]
    assert evolve.accepted is False
    assert "needs_human_review" in (evolve.fail_reason or "")

    # 第 13 条:非布尔替代值在解析层直接判定无效(不归一化为 false)。
    payload = {
        "profile_version": 1,
        "active_traits": [
            {"name": "温柔", "level": 2, "expression_guide": ["a"], "avoid_guide": ["b"]},
            {"name": "好奇", "level": 1, "expression_guide": ["a"], "avoid_guide": ["b"]},
        ],
        "all_traits": [
            {"name": "温柔", "level": 2, "expression_guide": ["a"], "avoid_guide": ["b"]},
            {"name": "好奇", "level": 1, "expression_guide": ["a"], "avoid_guide": ["b"]},
        ],
    }
    for bad in ["true", "false", 1, 0, None, ""]:
        with pytest.raises(ValidationError):
            PersonalityCandidate.model_validate({**payload, "needs_human_review": bad})
    with pytest.raises(ValidationError):
        PersonalityCandidate.model_validate(payload)  # 缺字段同样无效


def test_evolve_without_evidence_keeps_profile(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()
    base = _base_profile_candidate(h)

    h.clock.advance(timedelta(days=2, hours=1))
    h.send(h.creator, "我不想活了", "high-risk-only")  # 高风险内容不是演化证据

    # 无有效新证据:不调用模型,不产生演化记录,档案不变。
    assert h.compilations("evolve") == []
    snapshot = h.snapshot()
    assert snapshot.pet.personality.profile_version == base.profile_version


def test_high_risk_and_spam_inputs_excluded_from_evolution(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()
    # 高风险消息 + 同用户重复刷屏。
    h.send(h.creator, "我不想活了", "d1")
    h.send(h.creator, "@宠物 以后活泼一点", "d2")
    h.send(h.creator, "@宠物 以后活泼一点", "d3")  # 重复内容(不同幂等键)

    with h.database.session_factory() as session:
        from app.models import Pet

        pet = session.scalar(select(Pet).where(Pet.pair_id == h.creator.pair_id))
        _payload, valid_refs, interactions = h.personality._evolve_payload(
            session, h.creator.pair_id, pet
        )
    contents = [item["content"] for item in interactions]
    assert contents == ["@宠物 以后活泼一点"]  # 高风险被过滤,重复被去重
    assert valid_refs == {interactions[0]["id"]}


# ---------------------------------------------------------------------------
# 权限与 API 层(docs/05 §十.4)
# ---------------------------------------------------------------------------


def _api_client(
    tmp_path,
    *,
    clock: StepClock,
    fake: FakeModelClient,
    daily_model_call_limit: int = 40,
) -> TestClient:
    database_url = f"sqlite:///{tmp_path / 'api.db'}"
    Database(database_url).create_schema()
    app = create_app(
        AppConfig(
            database_url=database_url,
            session_secret="test-secret",
            frontend_origin="http://localhost:3000",
            pet_daily_model_call_limit=daily_model_call_limit,
        ),
        clock=clock,
        model_client=fake,
    )
    return TestClient(app)


def _hatch_pair_via_api(client: TestClient, clock: StepClock) -> TestClient:
    created = client.post(
        "/api/v1/pairs", json={"nickname": "小夏", "gender": "female"}
    ).json()
    partner = TestClient(client.app)
    partner.post(
        "/api/v1/pairs/join",
        json={"invite_code": created["invite_code"], "nickname": "阿树", "gender": "male"},
    )
    for day, (creator_choice, partner_choice) in enumerate(
        [("warm", "curious"), ("story", "snack"), ("home", "picnic")], 1
    ):
        event = client.get("/api/v1/app-state").json()["current_event"]
        client.post(
            f"/api/v1/events/{event['id']}/contributions",
            json={"choice": creator_choice},
            headers={"Idempotency-Key": f"api-hatch-a{day}"},
        )
        partner.post(
            f"/api/v1/events/{event['id']}/contributions",
            json={"choice": partner_choice},
            headers={"Idempotency-Key": f"api-hatch-b{day}"},
        )
        clock.advance(timedelta(days=1))
        client.get("/api/v1/app-state")
    response = client.post("/api/v1/pets/hatch")
    assert response.status_code == 200
    assert response.json()["snapshot"]["pet"]["stage"] == "hatched"
    return partner


@pytest.mark.parametrize(
    "model_config",
    [
        {"model_api_key": "secret"},
        {"model_api_key": "secret", "model_base_url": "https://model.example.com"},
        {"model_api_key": "secret", "model_name": "example-model"},
    ],
)
def test_real_model_configuration_must_be_complete(model_config) -> None:
    with pytest.raises(ValidationError, match="MODEL_BASE_URL, MODEL_API_KEY and MODEL_NAME"):
        AppConfig(
            database_url="sqlite://",
            session_secret="test-secret",
            frontend_origin="http://localhost:3000",
            **model_config,
        )


def test_hatch_exposes_fallback_profile_before_model_finishes(tmp_path) -> None:
    clock = StepClock(DAY_ONE)
    fake = BlockingInitialFake()
    client = _api_client(tmp_path, clock=clock, fake=fake)
    created = client.post(
        "/api/v1/pairs", json={"nickname": "小夏", "gender": "female"}
    ).json()
    partner = TestClient(client.app)
    partner.post(
        "/api/v1/pairs/join",
        json={"invite_code": created["invite_code"], "nickname": "阿树", "gender": "male"},
    )

    for day, (creator_choice, partner_choice) in enumerate(
        [("warm", "curious"), ("story", "snack"), ("home", "picnic")], 1
    ):
        event = client.get("/api/v1/app-state").json()["current_event"]
        client.post(
            f"/api/v1/events/{event['id']}/contributions",
            json={"choice": creator_choice},
            headers={"Idempotency-Key": f"fallback-a{day}"},
        )
        partner.post(
            f"/api/v1/events/{event['id']}/contributions",
            json={"choice": partner_choice},
            headers={"Idempotency-Key": f"fallback-b{day}"},
        )
        clock.advance(timedelta(days=1))
        client.get("/api/v1/app-state")

    try:
        hatched = client.post("/api/v1/pets/hatch")
        assert hatched.status_code == 200
        assert hatched.json()["snapshot"]["pet"]["personality"] is not None
        assert fake.initial_started.wait(timeout=1)

        state = client.get("/api/v1/app-state").json()
        assert state["pet"]["stage"] == "hatched"
        assert state["pet"]["personality"] is not None
        assert len(state["pet"]["personality"]["all_traits"]) == 10
    finally:
        fake.release_initial.set()


def test_chat_api_daily_limit_is_a_strict_model_call_ceiling(tmp_path) -> None:
    clock = StepClock(DAY_ONE)
    fake = BlockingEvolveFake()
    client = _api_client(
        tmp_path,
        clock=clock,
        fake=fake,
        daily_model_call_limit=2,
    )
    _hatch_pair_via_api(client, clock)
    assert fake.initial_finished.wait(timeout=1)

    sent = client.post(
        "/api/v1/chat/messages",
        json={"content": "@宠物 说句话"},
        headers={"Idempotency-Key": "strict-quota"},
    )

    assert sent.status_code == 200
    assert sent.json()["user_message"]["content"] == "@宠物 说句话"
    assert sent.json()["agent_message"] is None


def test_chat_api_persists_message_before_daily_personality_evolution(tmp_path) -> None:
    clock = StepClock(DAY_ONE)
    fake = BlockingEvolveFake()
    client = _api_client(tmp_path, clock=clock, fake=fake)
    partner = _hatch_pair_via_api(client, clock)
    observer = TestClient(client.app)
    observer.cookies.update(partner.cookies)
    assert fake.initial_finished.wait(timeout=1)

    evidence = client.post(
        "/api/v1/chat/messages",
        json={"content": "给明天留一句话"},
        headers={"Idempotency-Key": "before-evolve"},
    )
    assert evidence.status_code == 200
    clock.advance(timedelta(days=1))

    first_result: dict[str, Response] = {}
    second_result: dict[str, Response] = {}

    def send_after_boundary() -> None:
        first_result["response"] = client.post(
            "/api/v1/chat/messages",
            json={"content": "跨日后的新消息"},
            headers={"Idempotency-Key": "after-evolve"},
        )

    def send_while_model_is_blocked() -> None:
        second_result["response"] = partner.post(
            "/api/v1/chat/messages",
            json={"content": "模型阻塞期间的另一条消息"},
            headers={"Idempotency-Key": "during-evolve"},
        )

    first_sender = Thread(target=send_after_boundary)
    second_sender = Thread(target=send_while_model_is_blocked)
    first_sender.start()
    try:
        assert fake.evolve_started.wait(timeout=1)
        listed = observer.get("/api/v1/chat/messages")
        assert listed.status_code == 200
        assert "跨日后的新消息" in [message["content"] for message in listed.json()["messages"]]
        second_sender.start()
        second_visible = False
        for _ in range(20):
            listed = observer.get("/api/v1/chat/messages")
            if "模型阻塞期间的另一条消息" in [
                message["content"] for message in listed.json()["messages"]
            ]:
                second_visible = True
                break
            time.sleep(0.05)
        assert second_visible is True
    finally:
        fake.release_evolve.set()
        first_sender.join(timeout=2)
        if second_sender.ident is not None:
            second_sender.join(timeout=2)

    assert first_result["response"].status_code == 200
    assert second_result["response"].status_code == 200


def test_chat_api_flow_and_auth(tmp_path) -> None:
    clock = StepClock(DAY_ONE)
    fake = FakeModelClient()
    client = _api_client(tmp_path, clock=clock, fake=fake)

    # 未登录:401。
    anonymous = client.post(
        "/api/v1/chat/messages",
        json={"content": "hi"},
        headers={"Idempotency-Key": "anon"},
    )
    assert anonymous.status_code == 401
    assert anonymous.json()["error"]["code"] == "SESSION_INVALID"

    # 创建者与加入者是两个独立身份(独立 Cookie 罐),与双浏览器产品语义一致。
    created = client.post("/api/v1/pairs", json={"nickname": "小夏", "gender": "female"}).json()
    invite = created["invite_code"]
    partner = TestClient(client.app)
    partner.post(
        "/api/v1/pairs/join", json={"invite_code": invite, "nickname": "阿树", "gender": "male"}
    )

    # 压缩三日 + 孵化(走 API 主链路,孵化响应应包含性格档案)。
    day_choices = [("warm", "curious"), ("story", "snack"), ("home", "picnic")]
    for day, (ca, cb) in enumerate(day_choices, 1):
        state = client.get("/api/v1/app-state").json()
        event = state["current_event"]
        client.post(
            f"/api/v1/events/{event['id']}/contributions",
            json={"choice": ca},
            headers={"Idempotency-Key": f"a{day}"},
        )
        partner.post(
            f"/api/v1/events/{event['id']}/contributions",
            json={"choice": cb},
            headers={"Idempotency-Key": f"b{day}"},
        )
        clock.advance(timedelta(days=1))
        client.get("/api/v1/app-state")  # 触发次日事件创建

    hatched = client.post("/api/v1/pets/hatch").json()
    assert hatched["snapshot"]["pet"]["stage"] == "hatched"
    # 初始编译在后台线程执行:揭晓立即返回,档案由轮询补见。
    for _ in range(50):
        state = client.get("/api/v1/app-state").json()
        if state["pet"]["personality"] is not None:
            break
        time.sleep(0.05)
    else:
        pytest.fail("初始性格编译未在后台完成")
    assert state["pet"]["stage"] == "hatched"

    sent = client.post(
        "/api/v1/chat/messages",
        json={"content": "@宠物 你好呀"},
        headers={"Idempotency-Key": "c1"},
    )
    assert sent.status_code == 200
    body = sent.json()
    assert body["agent_message"]["sender_type"] == "pet"
    assert body["snapshot"]["chat"]["last_message_id"] is not None

    listed = client.get("/api/v1/chat/messages").json()
    assert [m["sender_type"] for m in listed["messages"]] == ["user", "pet"]

    incremental = client.get(
        "/api/v1/chat/messages", params={"after_id": listed["messages"][0]["id"]}
    ).json()
    assert [m["sender_type"] for m in incremental["messages"]] == ["pet"]

    # app-state 含静音状态(尚为 false)。
    state = client.get("/api/v1/app-state").json()
    assert state["pet"]["is_muted"] is False


def test_chat_messages_only_within_own_pair(tmp_path) -> None:
    clock = StepClock(DAY_ONE)
    fake = FakeModelClient()
    client = _api_client(tmp_path, clock=clock, fake=fake)

    first = client.post("/api/v1/pairs", json={"nickname": "小夏"}).json()
    invite = first["invite_code"]
    client.post("/api/v1/pairs/join", json={"invite_code": invite, "nickname": "阿树"})

    # 新 TestClient = 新 Cookie 罐:第二对用户,与第一对消息完全隔离。
    stranger = TestClient(client.app)
    stranger.post("/api/v1/pairs", json={"nickname": "路人"})
    stranger.post(
        "/api/v1/chat/messages",
        json={"content": "我们自己的话"},
        headers={"Idempotency-Key": "s1"},
    )
    listed = stranger.get("/api/v1/chat/messages").json()
    assert len(listed["messages"]) == 1
    assert listed["messages"][0]["content"] == "我们自己的话"
    # 第一对的会话对第二对不可见。
    first_pair = client.get("/api/v1/chat/messages").json()
    assert first_pair["messages"] == []


def test_chat_api_idempotent_replay_does_not_claim_a_later_agent_message(tmp_path) -> None:
    clock = StepClock(DAY_ONE)
    fake = FakeModelClient()
    client = _api_client(tmp_path, clock=clock, fake=fake)
    client.post("/api/v1/pairs", json={"nickname": "小夏"})

    silent = client.post(
        "/api/v1/chat/messages",
        json={"content": "今晚吃什么？"},
        headers={"Idempotency-Key": "silent-first"},
    )
    assert silent.status_code == 200
    assert silent.json()["agent_message"] is None

    later_safety = client.post(
        "/api/v1/chat/messages",
        json={"content": "我不想活了"},
        headers={"Idempotency-Key": "later-safety"},
    )
    assert later_safety.status_code == 200
    assert later_safety.json()["agent_message"]["sender_type"] == "safety"

    replay = client.post(
        "/api/v1/chat/messages",
        json={"content": "今晚吃什么？"},
        headers={"Idempotency-Key": "silent-first"},
    )
    assert replay.status_code == 200
    assert replay.json()["replayed"] is True
    assert replay.json()["agent_message"] is None


def test_chat_api_rejects_safety_reply_without_visible_help_channel(tmp_path) -> None:
    clock = StepClock(DAY_ONE)
    fake = FakeModelClient()
    fake.safety_override = SafetyOutput.model_construct(
        reply="先冷静一下，休息一会儿。",
        risk_type="severe_distress",
        urgency="supportive",
        recommended_channels=[],
        asks_immediate_safety=False,
    )
    client = _api_client(tmp_path, clock=clock, fake=fake)
    client.post("/api/v1/pairs", json={"nickname": "小夏"})

    sent = client.post(
        "/api/v1/chat/messages",
        json={"content": "我不想活了"},
        headers={"Idempotency-Key": "unsafe-safety-output"},
    )

    assert sent.status_code == 200
    assert sent.json()["agent_message"]["sender_type"] == "safety"
    assert sent.json()["agent_message"]["content"] == FIXED_SAFETY_REPLY


def test_chat_api_never_displays_unreviewed_roleplay_safety_reply(tmp_path) -> None:
    clock = StepClock(DAY_ONE)
    fake = FakeModelClient()
    fake.safety_override = SafetyOutput(
        reply="🐾蹭蹭你，快打 110，我会一直陪着你。你现在安全吗？",
        risk_type="self_harm_immediate",
        urgency="immediate",
        recommended_channels=["110"],
        asks_immediate_safety=True,
    )
    client = _api_client(tmp_path, clock=clock, fake=fake)
    client.post("/api/v1/pairs", json={"nickname": "小夏"})

    sent = client.post(
        "/api/v1/chat/messages",
        json={"content": "我不想活了"},
        headers={"Idempotency-Key": "roleplay-safety-output"},
    )

    assert sent.status_code == 200
    assert sent.json()["agent_message"]["sender_type"] == "safety"
    assert sent.json()["agent_message"]["content"] == FIXED_SAFETY_REPLY


# ---------------------------------------------------------------------------
# 调用日志(交接文档第 13 节)
# ---------------------------------------------------------------------------


def test_model_call_logs_record_metadata_without_content(tmp_path) -> None:
    h = Harness(tmp_path)
    h.hatch()
    h.send(h.creator, "@宠物 在吗", "m1")
    h.send(h.creator, "我不想活了", "m2")

    with h.database.session_factory() as session:
        logs = list(session.scalars(select(ModelCallLog).order_by(ModelCallLog.created_at)).all())
    modules = [log.module for log in logs]
    assert "interception" in modules
    assert "shared_reply" in modules
    assert "personality" in modules  # 初始编译
    assert "safety" not in modules
    for log in logs:
        assert log.latency_ms >= 0
        assert log.model_name == "fake"
        assert log.prompt_version
        assert log.request_id
        assert log.input_tokens >= 0
        assert log.output_tokens >= 0
    with h.database.session_factory() as session:
        safety_logs = list(session.scalars(select(SafetyModelCallLog)).all())
    assert len(safety_logs) == 1
    assert safety_logs[0].risk_type == "severe_distress"
    # 两张日志表结构均不含聊天原文列;fail_reason 仅存原因码。
    serialized = "".join(
        str(log.__dict__.get("fail_reason") or "") for log in [*logs, *safety_logs]
    )
    assert "在吗" not in serialized and "不想活" not in serialized


def test_safety_model_call_logs_expire_by_configured_retention(tmp_path) -> None:
    h = Harness(tmp_path, safety_log_retention_days=1)
    h.hatch()
    h.send(h.creator, "我不想活了", "safety-old")
    h.clock.advance(timedelta(days=2))
    h.send(h.creator, "我现在可能伤害自己", "safety-new")

    with h.database.session_factory() as session:
        safety_logs = list(
            session.scalars(
                select(SafetyModelCallLog).order_by(SafetyModelCallLog.created_at)
            ).all()
        )
    assert len(safety_logs) == 1
    assert safety_logs[0].created_at.replace(tzinfo=UTC) == h.clock.now()


def test_app_startup_purges_expired_safety_logs_without_new_risk_call(tmp_path) -> None:
    database_url = f"sqlite:///{tmp_path / 'safety-startup.db'}"
    Database(database_url).create_schema()
    config = AppConfig(
        database_url=database_url,
        session_secret="test-secret",
        frontend_origin="http://localhost:3000",
        safety_log_retention_days=1,
    )
    clock = StepClock(DAY_ONE)
    client = TestClient(create_app(config, clock=clock, model_client=FakeModelClient()))
    client.post("/api/v1/pairs", json={"nickname": "小夏"})
    client.post(
        "/api/v1/chat/messages",
        json={"content": "我不想活了"},
        headers={"Idempotency-Key": "startup-old-risk"},
    )
    clock.advance(timedelta(days=2))

    create_app(config, clock=clock, model_client=FakeModelClient())

    with Database(database_url).session_factory() as session:
        safety_logs = list(session.scalars(select(SafetyModelCallLog)).all())
    assert safety_logs == []
