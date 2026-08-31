from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.clock import Clock
from app.config import AppConfig
from app.db import Database
from app.errors import DomainError
from app.main import create_app
from app.modules.incubation import IncubationModule
from app.modules.interaction_cycle import ContributionInput, InteractionCycleModule
from app.modules.pairing import PairingModule

DAY_ONE = datetime(2026, 8, 18, 8, 0, tzinfo=UTC)  # 2026-08-18 16:00 Asia/Shanghai


class StepClock(Clock):
    def __init__(self, start: datetime) -> None:
        self._now = start

    def now(self) -> datetime:
        return self._now

    def advance_days(self, days: int) -> None:
        self._now = self._now + timedelta(days=days)


class Harness:
    def __init__(self, tmp_path, start: datetime = DAY_ONE) -> None:
        self.database = Database(f"sqlite:///{tmp_path / 'incubation.db'}")
        self.database.create_schema()
        self.clock = StepClock(start)
        self.pairing = PairingModule(self.database.session_factory, "test-secret", self.clock)
        self.cycle = InteractionCycleModule(self.database.session_factory, self.pairing, self.clock)
        self.incubation = IncubationModule(
            self.database.session_factory, self.pairing, self.clock
        )
        creator = self.pairing.create_pair("小袁", "female")
        partner = self.pairing.join_pair(creator.invite_code, "阿澄", "male")
        self.creator = self.pairing.restore_session(creator.session_token)
        self.partner = self.pairing.restore_session(partner.session_token)

    def settle_day(self, day_index: int, creator_choice: str, partner_choice: str) -> None:
        self.incubation.ensure_current_event(self.creator.pair_id)
        snapshot = self.pairing.get_app_snapshot(self.creator)
        event = snapshot.current_event
        assert event is not None, f"day {day_index} event should exist"
        assert event.day_index == day_index
        self.cycle.submit_contribution(
            self.creator, event.id, ContributionInput(choice=creator_choice),
            idempotency_key=f"creator-day-{day_index}",
        )
        self.cycle.submit_contribution(
            self.partner, event.id, ContributionInput(choice=partner_choice),
            idempotency_key=f"partner-day-{day_index}",
        )


def test_same_day_settlement_does_not_unlock_day_two(tmp_path) -> None:
    h = Harness(tmp_path)
    h.settle_day(1, "warm", "curious")

    snapshot = h.pairing.get_app_snapshot(h.creator)
    assert snapshot.pet.stage == "egg_day_1"
    assert snapshot.journey is not None
    assert snapshot.journey.days_settled == 1
    assert snapshot.journey.today_settled is True
    assert snapshot.journey.waiting_next_day_unlock is True
    # 同日不创建 Day 2 事件：当前事件仍是 Day 1。
    assert snapshot.current_event is not None
    assert snapshot.current_event.day_index == 1
    assert snapshot.current_event.status == "completed"


def test_next_day_unlocks_day_two_and_progresses_egg(tmp_path) -> None:
    h = Harness(tmp_path)
    h.settle_day(1, "warm", "curious")

    h.clock.advance_days(1)
    h.incubation.ensure_current_event(h.creator.pair_id)
    snapshot = h.pairing.get_app_snapshot(h.creator)
    assert snapshot.current_event is not None
    assert snapshot.current_event.day_index == 2
    assert snapshot.current_event.type == "care_relay"
    assert snapshot.current_event.status == "active"
    assert snapshot.journey is not None
    assert snapshot.journey.waiting_next_day_unlock is False
    # 模板文案由服务端下发。
    assert snapshot.current_event.title == "照顾接力"
    assert len(snapshot.current_event.choices) == 4

    h.settle_day(2, "story", "snack")
    snapshot = h.pairing.get_app_snapshot(h.partner)
    assert snapshot.pet.stage == "egg_day_2"
    assert snapshot.journey is not None
    assert snapshot.journey.days_settled == 2


def test_three_days_reach_ready_then_hatch_once(tmp_path) -> None:
    h = Harness(tmp_path)
    h.settle_day(1, "warm", "playful")
    h.clock.advance_days(1)
    h.settle_day(2, "sunshine", "sunshine")
    h.clock.advance_days(1)
    h.settle_day(3, "home", "picnic")

    snapshot = h.pairing.get_app_snapshot(h.creator)
    assert snapshot.pet.stage == "ready"
    assert snapshot.journey is not None
    assert snapshot.journey.days_settled == 3

    hatched = h.incubation.hatch(h.creator)
    assert hatched.replayed is False
    assert hatched.snapshot.pet.stage == "hatched"
    # Day1 warm/playful 平票，按固定优先级 warm 胜出 → 奶油配色。
    assert hatched.snapshot.pet.appearance == {"palette": "cream", "ears": "pointy"}
    trait_keys = sorted(t.trait for t in hatched.snapshot.pet.traits)
    # Day1 top2（warm/playful）+ Day3 偏好（home→quiet / picnic→playful 去重）。
    assert trait_keys == ["playful", "quiet", "warm"]

    # 重复孵化幂等。
    again = h.incubation.hatch(h.partner)
    assert again.replayed is True
    assert again.snapshot.pet.appearance == hatched.snapshot.pet.appearance

    # 第四天不再解锁新孵化事件。
    h.clock.advance_days(1)
    h.incubation.ensure_current_event(h.creator.pair_id)
    snapshot = h.pairing.get_app_snapshot(h.creator)
    assert snapshot.current_event is not None
    assert snapshot.current_event.day_index == 3


def test_hatch_rejected_before_ready(tmp_path) -> None:
    h = Harness(tmp_path)
    h.settle_day(1, "warm", "warm")

    with pytest.raises(DomainError) as error:
        h.incubation.hatch(h.creator)
    assert error.value.code == "PET_NOT_READY"


def test_invalid_choice_for_event_template_rejected(tmp_path) -> None:
    h = Harness(tmp_path)
    h.settle_day(1, "warm", "curious")
    h.clock.advance_days(1)
    h.incubation.ensure_current_event(h.creator.pair_id)
    event = h.pairing.get_app_snapshot(h.creator).current_event
    assert event is not None

    with pytest.raises(DomainError) as error:
        h.cycle.submit_contribution(
            h.creator, event.id, ContributionInput(choice="warm"),
            idempotency_key="bad-choice",
        )
    assert error.value.code == "CHOICE_INVALID"


def test_hatch_rules_are_deterministic(tmp_path) -> None:
    from app.modules.event_templates import compute_hatch

    contributions = {1: ["warm", "curious"], 2: ["snack", "snack"], 3: ["picnic", "picnic"]}
    events = {1: "e1", 2: "e2", 3: "e3"}
    first = compute_hatch(contributions, events)
    second = compute_hatch(contributions, events)
    assert first.traits == second.traits
    assert first.appearance == second.appearance == {"palette": "cream", "ears": "round"}
    # Day1 平票（warm/curious 各 1 票）时按固定优先级 warm 在前。
    assert [t[0] for t in first.traits] == ["warm", "curious", "playful"]
    # 每条特质都引用了来源事件。
    assert all(t[2] for t in first.traits)


def test_naming_flow_propose_confirm_and_lock(tmp_path) -> None:
    h = Harness(tmp_path)
    h.settle_day(1, "warm", "curious")
    h.clock.advance_days(1)
    h.settle_day(2, "story", "story")
    h.clock.advance_days(1)
    h.settle_day(3, "home", "home")
    h.incubation.hatch(h.creator)

    with pytest.raises(DomainError) as error:
        h.incubation.propose_name(h.creator, "MochiMochiMochi!")
    assert error.value.code == "NAME_INVALID"

    proposed = h.incubation.propose_name(h.creator, "Mochi")
    assert proposed.snapshot.pet.name_proposal is not None
    assert proposed.snapshot.pet.name_proposal.by_me is True
    assert proposed.snapshot.pet.name_proposal.by_nickname == "小袁"
    assert proposed.snapshot.pet.name is None

    # 提案人不能自己确认。
    with pytest.raises(DomainError) as error:
        h.incubation.confirm_name(h.creator)
    assert error.value.code == "CANNOT_CONFIRM_OWN_NAME"

    # 对方在途提案期间不能另提一个。
    with pytest.raises(DomainError) as error:
        h.incubation.propose_name(h.partner, "Nagi")
    assert error.value.code == "NAME_PROPOSAL_EXISTS"

    # 同一提案人可以改提。
    improved = h.incubation.propose_name(h.creator, "团子")
    assert improved.snapshot.pet.name_proposal is not None
    assert improved.snapshot.pet.name_proposal.value == "团子"

    confirmed = h.incubation.confirm_name(h.partner)
    assert confirmed.snapshot.pet.name == "团子"
    assert confirmed.snapshot.pet.name_proposal is None

    # 确认后锁定。
    with pytest.raises(DomainError) as error:
        h.incubation.propose_name(h.creator, "再改一次")
    assert error.value.code == "NAME_LOCKED"


def test_naming_rejected_then_counter_propose(tmp_path) -> None:
    h = Harness(tmp_path)
    h.settle_day(1, "warm", "curious")
    h.clock.advance_days(1)
    h.settle_day(2, "story", "story")
    h.clock.advance_days(1)
    h.settle_day(3, "home", "home")
    h.incubation.hatch(h.creator)

    h.incubation.propose_name(h.creator, "团子")

    # 提案人不能否决自己的提议（可以改提）。
    with pytest.raises(DomainError) as error:
        h.incubation.reject_name(h.creator)
    assert error.value.code == "CANNOT_REJECT_OWN_NAME"

    # 对方否决后：双方都能看到被否决的提议，不能确认。
    rejected = h.incubation.reject_name(h.partner)
    assert rejected.snapshot.pet.name is None
    assert rejected.snapshot.pet.name_proposal is None
    assert rejected.snapshot.pet.rejected_proposal is not None
    assert rejected.snapshot.pet.rejected_proposal.value == "团子"
    assert rejected.snapshot.pet.rejected_proposal.by_me is False

    with pytest.raises(DomainError) as error:
        h.incubation.confirm_name(h.partner)
    assert error.value.code == "PROPOSAL_REJECTED"

    # 否决后双方都可以（重新）提案：这里由否决方反提。
    countered = h.incubation.propose_name(h.partner, "年糕")
    assert countered.snapshot.pet.rejected_proposal is None
    assert countered.snapshot.pet.name_proposal is not None
    assert countered.snapshot.pet.name_proposal.value == "年糕"
    assert countered.snapshot.pet.name_proposal.by_me is True

    confirmed = h.incubation.confirm_name(h.creator)
    assert confirmed.snapshot.pet.name == "年糕"


def test_naming_rejected_when_no_pending_proposal(tmp_path) -> None:
    h = Harness(tmp_path)
    h.settle_day(1, "warm", "warm")
    h.clock.advance_days(1)
    h.settle_day(2, "story", "story")
    h.clock.advance_days(1)
    h.settle_day(3, "home", "home")
    h.incubation.hatch(h.creator)

    with pytest.raises(DomainError) as error:
        h.incubation.reject_name(h.partner)
    assert error.value.code == "NO_NAME_PROPOSAL"


def test_naming_rejected_before_hatch(tmp_path) -> None:
    h = Harness(tmp_path)
    h.settle_day(1, "warm", "warm")
    with pytest.raises(DomainError) as error:
        h.incubation.propose_name(h.creator, "Mochi")
    assert error.value.code == "PET_NOT_HATCHED"


def test_state_survives_module_rebuild(tmp_path) -> None:
    h = Harness(tmp_path)
    h.settle_day(1, "warm", "curious")
    h.clock.advance_days(1)
    h.settle_day(2, "story", "snack")
    h.clock.advance_days(1)
    h.settle_day(3, "home", "home")
    h.incubation.hatch(h.creator)
    h.incubation.propose_name(h.creator, "团子")
    h.incubation.confirm_name(h.partner)

    # 模拟进程重启：同一数据库上重建模块。
    rebuilt_pairing = PairingModule(h.database.session_factory, "test-secret", h.clock)
    snapshot = rebuilt_pairing.get_app_snapshot(h.partner)
    assert snapshot.pet.stage == "hatched"
    assert snapshot.pet.name == "团子"
    # Day2 story/snack 平票，按选项顺序 story 胜出 → 垂耳。
    assert snapshot.pet.appearance == {"palette": "cream", "ears": "droopy"}
    assert len(snapshot.pet.traits) == 3
    assert snapshot.journey is not None
    assert snapshot.journey.days_settled == 3


def test_dev_clock_router_absent_by_default(tmp_path) -> None:
    database_url = f"sqlite:///{tmp_path / 'devclock.db'}"
    Database(database_url).create_schema()
    app = create_app(
        AppConfig(
            database_url=database_url,
            session_secret="test-secret",
            frontend_origin="http://localhost:3000",
        ),
        clock=StepClock(DAY_ONE),
    )
    with TestClient(app) as client:
        assert client.get("/api/v1/dev/clock").status_code == 404

    enabled_app = create_app(
        AppConfig(
            database_url=database_url,
            session_secret="test-secret",
            frontend_origin="http://localhost:3000",
            enable_dev_clock=True,
        ),
    )
    with TestClient(enabled_app) as client:
        read = client.get("/api/v1/dev/clock")
        assert read.status_code == 200
        moved = client.post("/api/v1/dev/clock", json={"now": "2026-08-19T08:00:00+00:00"})
        assert moved.status_code == 200
        assert moved.json()["now"].startswith("2026-08-19")
        invalid = client.post("/api/v1/dev/clock", json={"now": "not-a-date"})
        assert invalid.status_code == 400
        assert invalid.json()["error"]["code"] == "CLOCK_INVALID"
