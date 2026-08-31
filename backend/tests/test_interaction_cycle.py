from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier

import pytest

from app.clock import Clock
from app.db import Database
from app.errors import DomainError
from app.modules.interaction_cycle import ContributionInput, InteractionCycleModule
from app.modules.pairing import PairingModule


class FrozenClock(Clock):
    def now(self) -> datetime:
        return datetime(2026, 8, 18, 8, 0, tzinfo=UTC)


def test_two_contributions_complete_once_and_crack_the_egg(tmp_path) -> None:
    database = Database(f"sqlite:///{tmp_path / 'cycle.db'}")
    database.create_schema()
    pairing = PairingModule(database.session_factory, "test-secret", FrozenClock())
    cycle = InteractionCycleModule(database.session_factory, pairing, FrozenClock())
    creator = pairing.create_pair("小袁")
    partner = pairing.join_pair(creator.invite_code, "阿澄")
    creator_viewer = pairing.restore_session(creator.session_token)
    partner_viewer = pairing.restore_session(partner.session_token)
    event = pairing.get_app_snapshot(creator_viewer).current_event
    assert event is not None

    first = cycle.submit_contribution(
        creator_viewer,
        event.id,
        ContributionInput(choice="warm"),
        idempotency_key="creator-day-1",
    )

    assert first.replayed is False
    assert first.snapshot.current_event is not None
    assert first.snapshot.current_event.status == "one_side_done"
    assert first.snapshot.current_event.viewer_contributed is True
    assert first.snapshot.current_event.partner_contributed is False
    assert first.snapshot.pet.stage == "egg_day_0"
    assert first.snapshot.active_days == 0

    replay = cycle.submit_contribution(
        creator_viewer,
        event.id,
        ContributionInput(choice="warm"),
        idempotency_key="creator-day-1",
    )
    assert replay.replayed is True
    assert replay.snapshot.pet.stage == "egg_day_0"

    completed = cycle.submit_contribution(
        partner_viewer,
        event.id,
        ContributionInput(choice="curious"),
        idempotency_key="partner-day-1",
    )

    assert completed.replayed is False
    assert completed.snapshot.current_event is not None
    assert completed.snapshot.current_event.status == "completed"
    assert completed.snapshot.pet.stage == "egg_day_1"
    assert completed.snapshot.active_days == 1

    replay_after_completion = cycle.submit_contribution(
        partner_viewer,
        event.id,
        ContributionInput(choice="curious"),
        idempotency_key="partner-day-1",
    )
    assert replay_after_completion.replayed is True
    assert replay_after_completion.snapshot.active_days == 1


def test_reusing_an_idempotency_key_with_different_input_is_rejected(tmp_path) -> None:
    database = Database(f"sqlite:///{tmp_path / 'cycle.db'}")
    database.create_schema()
    pairing = PairingModule(database.session_factory, "test-secret", FrozenClock())
    cycle = InteractionCycleModule(database.session_factory, pairing, FrozenClock())
    creator = pairing.create_pair("小袁")
    pairing.join_pair(creator.invite_code, "阿澄")
    viewer = pairing.restore_session(creator.session_token)
    event = pairing.get_app_snapshot(viewer).current_event
    assert event is not None
    cycle.submit_contribution(
        viewer,
        event.id,
        ContributionInput(choice="warm"),
        idempotency_key="same-key",
    )

    with pytest.raises(DomainError, match="幂等键") as error:
        cycle.submit_contribution(
            viewer,
            event.id,
            ContributionInput(choice="quiet"),
            idempotency_key="same-key",
        )

    assert error.value.code == "IDEMPOTENCY_CONFLICT"


def test_partner_can_contribute_before_creator(tmp_path) -> None:
    database = Database(f"sqlite:///{tmp_path / 'cycle.db'}")
    database.create_schema()
    pairing = PairingModule(database.session_factory, "test-secret", FrozenClock())
    cycle = InteractionCycleModule(database.session_factory, pairing, FrozenClock())
    creator = pairing.create_pair("小袁")
    partner = pairing.join_pair(creator.invite_code, "阿澄")
    creator_viewer = pairing.restore_session(creator.session_token)
    partner_viewer = pairing.restore_session(partner.session_token)
    event = pairing.get_app_snapshot(partner_viewer).current_event
    assert event is not None

    first = cycle.submit_contribution(
        partner_viewer,
        event.id,
        ContributionInput(choice="curious"),
        idempotency_key="partner-first",
    )
    completed = cycle.submit_contribution(
        creator_viewer,
        event.id,
        ContributionInput(choice="warm"),
        idempotency_key="creator-second",
    )

    assert first.snapshot.current_event is not None
    assert first.snapshot.current_event.status == "one_side_done"
    assert completed.snapshot.current_event is not None
    assert completed.snapshot.current_event.status == "completed"
    assert completed.snapshot.active_days == 1


def test_simultaneous_partner_contributions_still_settle_once(tmp_path) -> None:
    database = Database(f"sqlite:///{tmp_path / 'cycle.db'}")
    database.create_schema()
    pairing = PairingModule(database.session_factory, "test-secret", FrozenClock())
    cycle = InteractionCycleModule(database.session_factory, pairing, FrozenClock())
    creator = pairing.create_pair("小袁")
    partner = pairing.join_pair(creator.invite_code, "阿澄")
    creator_viewer = pairing.restore_session(creator.session_token)
    partner_viewer = pairing.restore_session(partner.session_token)
    event = pairing.get_app_snapshot(creator_viewer).current_event
    assert event is not None
    barrier = Barrier(2)

    def submit(viewer, choice: str, key: str):
        barrier.wait()
        return cycle.submit_contribution(
            viewer,
            event.id,
            ContributionInput(choice=choice),
            idempotency_key=key,
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        creator_result = executor.submit(submit, creator_viewer, "warm", "creator")
        partner_result = executor.submit(submit, partner_viewer, "curious", "partner")
        creator_result.result()
        partner_result.result()

    final_state = pairing.get_app_snapshot(creator_viewer)
    assert final_state.current_event is not None
    assert final_state.current_event.status == "completed"
    assert final_state.active_days == 1
    assert final_state.pet.stage == "egg_day_1"


def test_simultaneous_identical_retries_replay_instead_of_failing(tmp_path) -> None:
    database = Database(f"sqlite:///{tmp_path / 'cycle.db'}")
    database.create_schema()
    pairing = PairingModule(database.session_factory, "test-secret", FrozenClock())
    cycle = InteractionCycleModule(database.session_factory, pairing, FrozenClock())
    creator = pairing.create_pair("小袁")
    pairing.join_pair(creator.invite_code, "阿澄")
    viewer = pairing.restore_session(creator.session_token)
    event = pairing.get_app_snapshot(viewer).current_event
    assert event is not None
    barrier = Barrier(2)

    def submit():
        barrier.wait()
        return cycle.submit_contribution(
            viewer,
            event.id,
            ContributionInput(choice="warm"),
            idempotency_key="same-concurrent-key",
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = [executor.submit(submit), executor.submit(submit)]
        resolved = [result.result() for result in results]

    assert sorted(result.replayed for result in resolved) == [False, True]
    final_state = pairing.get_app_snapshot(viewer)
    assert final_state.current_event is not None
    assert final_state.current_event.status == "one_side_done"
