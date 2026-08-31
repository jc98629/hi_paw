from datetime import UTC, datetime

from fastapi.testclient import TestClient

from app.clock import Clock
from app.config import AppConfig
from app.db import Database
from app.main import create_app


class FrozenClock(Clock):
    def now(self) -> datetime:
        return datetime(2026, 8, 18, 8, 0, tzinfo=UTC)


def build_test_app(tmp_path):
    database_url = f"sqlite:///{tmp_path / 'api.db'}"
    Database(database_url).create_schema()
    return create_app(
        AppConfig(
            database_url=database_url,
            session_secret="test-secret",
            frontend_origin="http://localhost:3000",
            cookie_secure=False,
        ),
        clock=FrozenClock(),
    )


def test_two_cookie_sessions_complete_the_stage_one_api_flow(tmp_path) -> None:
    app = build_test_app(tmp_path)

    with TestClient(app) as creator_client, TestClient(app) as partner_client:
        created = creator_client.post("/api/v1/pairs", json={"nickname": "小袁"})
        assert created.status_code == 201
        invite_code = created.json()["invite_code"]
        assert "hipaw_session" in creator_client.cookies

        joined = partner_client.post(
            "/api/v1/pairs/join",
            json={"nickname": "阿澄", "invite_code": invite_code},
        )
        assert joined.status_code == 201
        assert "hipaw_session" in partner_client.cookies

        creator_state = creator_client.get("/api/v1/app-state").json()
        partner_state = partner_client.get("/api/v1/app-state").json()
        assert creator_state["viewer"] == {"nickname": "小袁", "role": "a", "gender": None}
        assert partner_state["viewer"] == {"nickname": "阿澄", "role": "b", "gender": None}
        assert creator_state["pair"]["id"] == partner_state["pair"]["id"]
        event_id = creator_state["current_event"]["id"]

        first = creator_client.post(
            f"/api/v1/events/{event_id}/contributions",
            headers={"Idempotency-Key": "creator-api-day-1"},
            json={"choice": "warm"},
        )
        assert first.status_code == 200
        assert first.json()["snapshot"]["current_event"]["status"] == "one_side_done"
        assert first.json()["snapshot"]["pet"]["stage"] == "egg_day_0"

        completed = partner_client.post(
            f"/api/v1/events/{event_id}/contributions",
            headers={"Idempotency-Key": "partner-api-day-1"},
            json={"choice": "curious"},
        )
        assert completed.status_code == 200
        assert completed.json()["snapshot"]["current_event"]["status"] == "completed"
        assert completed.json()["snapshot"]["pet"]["stage"] == "egg_day_1"
        assert completed.json()["snapshot"]["active_days"] == 1

        refreshed = creator_client.get("/api/v1/app-state")
        assert refreshed.status_code == 200
        assert refreshed.json()["pet"]["stage"] == "egg_day_1"


def test_api_errors_use_the_public_error_contract(tmp_path) -> None:
    app = build_test_app(tmp_path)

    with TestClient(app) as client:
        unauthenticated = client.get("/api/v1/app-state")
        invalid_payload = client.post("/api/v1/pairs", json={"nickname": ""})
        missing_route = client.get("/api/v1/not-real")
        wrong_method = client.delete("/api/v1/pairs")

    assert unauthenticated.status_code == 401
    assert unauthenticated.json() == {
        "error": {"code": "SESSION_INVALID", "message": "登录状态已失效"}
    }
    assert invalid_payload.status_code == 422
    assert invalid_payload.json()["error"]["code"] == "VALIDATION_ERROR"
    assert missing_route.status_code == 404
    assert missing_route.json()["error"]["code"] == "NOT_FOUND"
    assert wrong_method.status_code == 405
    assert wrong_method.json()["error"]["code"] == "METHOD_NOT_ALLOWED"


def test_existing_session_cannot_create_or_join_another_pair(tmp_path) -> None:
    app = build_test_app(tmp_path)

    with TestClient(app) as first_client, TestClient(app) as second_client:
        first = first_client.post("/api/v1/pairs", json={"nickname": "小袁"})
        second = second_client.post("/api/v1/pairs", json={"nickname": "阿澄"})
        assert first.status_code == 201
        assert second.status_code == 201

        create_again = first_client.post("/api/v1/pairs", json={"nickname": "又一个我"})
        join_another = first_client.post(
            "/api/v1/pairs/join",
            json={"nickname": "又一个我", "invite_code": second.json()["invite_code"]},
        )

    assert create_again.status_code == 409
    assert create_again.json()["error"]["code"] == "USER_ALREADY_PAIRED"
    assert join_another.status_code == 409
    assert join_another.json()["error"]["code"] == "USER_ALREADY_PAIRED"


def test_user_cannot_contribute_to_another_pairs_event(tmp_path) -> None:
    app = build_test_app(tmp_path)

    with (
        TestClient(app) as stranger,
        TestClient(app) as creator,
        TestClient(app) as partner,
    ):
        stranger.post("/api/v1/pairs", json={"nickname": "路人"})
        target = creator.post("/api/v1/pairs", json={"nickname": "小袁"})
        partner.post(
            "/api/v1/pairs/join",
            json={"nickname": "阿澄", "invite_code": target.json()["invite_code"]},
        )
        event_id = creator.get("/api/v1/app-state").json()["current_event"]["id"]

        response = stranger.post(
            f"/api/v1/events/{event_id}/contributions",
            headers={"Idempotency-Key": "cross-pair-attempt"},
            json={"choice": "warm"},
        )

    assert response.status_code == 404
    assert response.json() == {"error": {"code": "EVENT_NOT_FOUND", "message": "事件不存在"}}
