import logging
from datetime import UTC, datetime

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.router import build_dev_clock_router, build_router
from app.clock import Clock, MutableClock
from app.config import AppConfig, EnvironmentSettings
from app.db import Database
from app.errors import DomainError
from app.modules.chat import ChatModule
from app.modules.incubation import IncubationModule
from app.modules.interaction_cycle import InteractionCycleModule
from app.modules.model_budget import ModelCallBudget
from app.modules.pairing import PairingModule
from app.modules.personality import PersonalityModule
from app.services.model_client import FakeModelClient, HttpModelClient, ModelClient

logger = logging.getLogger(__name__)


def _parse_fake_now(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def create_app(
    config: AppConfig | None = None,
    *,
    clock: Clock | None = None,
    model_client: ModelClient | None = None,
) -> FastAPI:
    settings = EnvironmentSettings() if config is None else None
    app_config = config or settings.to_app_config()  # type: ignore[union-attr]
    fake_now = settings.fake_now if settings is not None else None
    app_clock = clock or MutableClock(initial=_parse_fake_now(fake_now))
    database = Database(app_config.database_url)
    pairing = PairingModule(
        database.session_factory,
        app_config.session_secret,
        app_clock,
        session_ttl_days=app_config.session_ttl_days,
    )
    cycle = InteractionCycleModule(database.session_factory, pairing, app_clock)
    incubation = IncubationModule(database.session_factory, pairing, app_clock)
    # MODEL_API_KEY 为空 → FakeModelClient(离线可跑全部测试与本地验收);
    # 填入真实 Key → HttpModelClient(OpenAI 兼容,docs/05 §二)。
    resolved_client: ModelClient = model_client or (
        HttpModelClient(
            base_url=app_config.model_base_url,
            api_key=app_config.model_api_key,
            model_name=app_config.model_name,
            timeout_seconds=app_config.model_timeout_seconds,
            thinking_mode=app_config.model_thinking_mode,
        )
        if app_config.model_api_key
        else FakeModelClient()
    )
    model_call_budget = ModelCallBudget(app_config.pet_daily_model_call_limit)
    personality = PersonalityModule(
        database.session_factory,
        app_clock,
        resolved_client,
        model_call_budget,
        evolve_hour=app_config.personality_evolve_hour,
    )
    chat = ChatModule(
        database.session_factory,
        pairing,
        personality,
        app_clock,
        resolved_client,
        model_call_budget,
        conversation_timeout_minutes=app_config.pet_conversation_timeout_minutes,
        safety_log_retention_days=app_config.safety_log_retention_days,
    )
    chat.purge_expired_safety_logs()

    app = FastAPI(title="Hipaw API", version="0.2.0")
    app.state.database = database
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[app_config.frontend_origin],
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "Idempotency-Key"],
    )

    @app.exception_handler(DomainError)
    async def domain_error_handler(_request: Request, error: DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=error.status_code,
            content={"error": {"code": error.code, "message": error.message}},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, _error: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": "提交内容不符合要求",
                }
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(_request: Request, error: StarletteHTTPException) -> JSONResponse:
        codes = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}
        messages = {404: "请求的资源不存在", 405: "请求方法不受支持"}
        return JSONResponse(
            status_code=error.status_code,
            content={
                "error": {
                    "code": codes.get(error.status_code, "HTTP_ERROR"),
                    "message": messages.get(error.status_code, "请求无法完成"),
                }
            },
        )

    @app.exception_handler(Exception)
    async def unexpected_error_handler(_request: Request, error: Exception) -> JSONResponse:
        logger.exception("Unhandled API error", exc_info=error)
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "INTERNAL_ERROR",
                    "message": "服务暂时不可用，请稍后再试",
                }
            },
        )

    app.include_router(
        build_router(
            pairing,
            cycle,
            incubation,
            chat,
            personality,
            cookie_secure=app_config.cookie_secure,
            session_ttl_days=app_config.session_ttl_days,
        )
    )
    if app_config.enable_dev_clock and isinstance(app_clock, MutableClock):
        app.include_router(build_dev_clock_router(app_clock))
    return app
