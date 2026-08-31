from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier

import pytest
from sqlalchemy import select

from app.clock import Clock
from app.db import Database
from app.errors import DomainError
from app.models import Invite, SessionRecord
from app.modules.pairing import PairingModule


class FrozenClock(Clock):
    def now(self) -> datetime:
        return datetime(2026, 8, 18, 8, 0, tzinfo=UTC)


class LaterClock(Clock):
    def now(self) -> datetime:
        return datetime(2026, 8, 26, 8, 0, tzinfo=UTC)


def test_two_people_can_pair_and_restore_their_own_identity(tmp_path) -> None:
    database_url = f"sqlite:///{tmp_path / 'pairing.db'}"
    database = Database(database_url)
    database.create_schema()
    pairing = PairingModule(database.session_factory, "test-secret", FrozenClock())

    creator = pairing.create_pair("小袁")
    partner = pairing.join_pair(creator.invite_code, "阿澄")

    database.engine.dispose()
    restarted_database = Database(database_url)
    restarted_pairing = PairingModule(
        restarted_database.session_factory, "test-secret", FrozenClock()
    )
    creator_viewer = restarted_pairing.restore_session(creator.session_token)
    partner_viewer = restarted_pairing.restore_session(partner.session_token)
    creator_state = restarted_pairing.get_app_snapshot(creator_viewer)
    partner_state = restarted_pairing.get_app_snapshot(partner_viewer)

    assert creator_state.pair.id == partner_state.pair.id
    assert creator_state.pair.status == "active"
    assert [member.nickname for member in creator_state.pair.members] == ["小袁", "阿澄"]
    assert creator_state.viewer.nickname == "小袁"
    assert creator_state.viewer.role == "a"
    assert partner_state.viewer.nickname == "阿澄"
    assert partner_state.viewer.role == "b"
    assert creator_state.pet.stage == "egg_day_0"
    assert creator_state.current_event is not None
    assert creator_state.current_event.status == "active"


def test_session_plaintext_is_never_persisted(tmp_path) -> None:
    database = Database(f"sqlite:///{tmp_path / 'pairing.db'}")
    database.create_schema()
    pairing = PairingModule(database.session_factory, "test-secret", FrozenClock())

    creator = pairing.create_pair("小袁")

    with database.session_factory() as session:
        token_hash = session.scalar(select(SessionRecord.token_hash))
    assert token_hash is not None
    assert token_hash != creator.session_token
    assert creator.session_token not in token_hash


def test_nickname_boundaries_are_enforced(tmp_path) -> None:
    database = Database(f"sqlite:///{tmp_path / 'pairing.db'}")
    database.create_schema()
    pairing = PairingModule(database.session_factory, "test-secret", FrozenClock())

    assert pairing.create_pair("a" * 12).snapshot.viewer.nickname == "a" * 12
    for invalid in ("   ", "a" * 13):
        with pytest.raises(DomainError) as error:
            pairing.create_pair(invalid)
        assert error.value.code == "NICKNAME_INVALID"


def test_a_third_person_cannot_reuse_an_accepted_invite(tmp_path) -> None:
    database = Database(f"sqlite:///{tmp_path / 'pairing.db'}")
    database.create_schema()
    pairing = PairingModule(database.session_factory, "test-secret", FrozenClock())
    creator = pairing.create_pair("小袁")
    pairing.join_pair(creator.invite_code, "阿澄")

    with pytest.raises(DomainError, match="邀请已失效") as error:
        pairing.join_pair(creator.invite_code, "第三个人")

    assert error.value.code == "INVITE_INVALID"


def test_expired_invite_status_is_persisted(tmp_path) -> None:
    database = Database(f"sqlite:///{tmp_path / 'pairing.db'}")
    database.create_schema()
    pairing = PairingModule(database.session_factory, "test-secret", FrozenClock())
    creator = pairing.create_pair("小袁")
    expired_pairing = PairingModule(database.session_factory, "test-secret", LaterClock())

    with pytest.raises(DomainError) as error:
        expired_pairing.join_pair(creator.invite_code, "阿澄")

    with database.session_factory() as session:
        invite_status = session.scalar(select(Invite.status))
    assert error.value.code == "INVITE_EXPIRED"
    assert invite_status == "expired"


def test_simultaneous_join_attempts_allow_only_one_partner(tmp_path) -> None:
    database = Database(f"sqlite:///{tmp_path / 'pairing.db'}")
    database.create_schema()
    pairing = PairingModule(database.session_factory, "test-secret", FrozenClock())
    creator = pairing.create_pair("小袁")
    barrier = Barrier(2)

    def join(nickname: str):
        barrier.wait()
        return pairing.join_pair(creator.invite_code, nickname)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(join, "阿澄"), executor.submit(join, "第三个人")]
        successes = 0
        domain_errors: list[DomainError] = []
        for future in futures:
            try:
                future.result()
                successes += 1
            except DomainError as error:
                domain_errors.append(error)

    assert successes == 1
    assert len(domain_errors) == 1
    assert domain_errors[0].code in {"INVITE_INVALID", "PAIR_FULL"}


def test_an_unknown_session_cannot_restore_identity(tmp_path) -> None:
    database = Database(f"sqlite:///{tmp_path / 'pairing.db'}")
    database.create_schema()
    pairing = PairingModule(database.session_factory, "test-secret", FrozenClock())

    with pytest.raises(DomainError, match="登录状态已失效") as error:
        pairing.restore_session("not-a-real-session")

    assert error.value.code == "SESSION_INVALID"
