from datetime import UTC, datetime
from threading import Thread
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Header, Response
from pydantic import BaseModel

from app.api.schemas import (
    BootstrapResponse,
    ChatMessageListResponse,
    ChatSendRequest,
    ChatSendResponse,
    ContributionInput,
    ContributionResponse,
    CreatePairRequest,
    HatchResponse,
    JoinPairRequest,
    NameProposalRequest,
    NameProposalResponse,
)
from app.clock import MutableClock
from app.errors import DomainError
from app.modules.chat import ChatModule
from app.modules.incubation import IncubationModule
from app.modules.interaction_cycle import InteractionCycleModule
from app.modules.pairing import AppSnapshot, PairingModule, ViewerContext
from app.modules.personality import PersonalityModule


def build_router(
    pairing: PairingModule,
    cycle: InteractionCycleModule,
    incubation: IncubationModule,
    chat: ChatModule,
    personality: PersonalityModule,
    *,
    cookie_secure: bool,
    session_ttl_days: int,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    def require_viewer(
        hipaw_session: Annotated[str | None, Cookie()] = None,
    ) -> ViewerContext:
        if not hipaw_session:
            raise DomainError("SESSION_INVALID", "登录状态已失效", status_code=401)
        return pairing.restore_session(hipaw_session)

    def set_session_cookie(response: Response, token: str) -> None:
        response.set_cookie(
            key="hipaw_session",
            value=token,
            max_age=session_ttl_days * 24 * 60 * 60,
            httponly=True,
            secure=cookie_secure,
            samesite="lax",
            path="/",
        )

    def require_new_identity(session_token: str | None) -> None:
        if not session_token:
            return
        try:
            pairing.restore_session(session_token)
        except DomainError as error:
            if error.code == "SESSION_INVALID":
                return
            raise
        raise DomainError(
            "USER_ALREADY_PAIRED",
            "当前身份已经加入了一段关系",
            status_code=409,
        )

    @router.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @router.post("/pairs", response_model=BootstrapResponse, status_code=201)
    def create_pair(
        request: CreatePairRequest,
        response: Response,
        hipaw_session: Annotated[str | None, Cookie()] = None,
    ) -> BootstrapResponse:
        require_new_identity(hipaw_session)
        bootstrap = pairing.create_pair(request.nickname, request.gender)
        set_session_cookie(response, bootstrap.session_token)
        return BootstrapResponse(
            invite_code=bootstrap.invite_code,
            snapshot=bootstrap.snapshot,
        )

    @router.post("/pairs/join", response_model=BootstrapResponse, status_code=201)
    def join_pair(
        request: JoinPairRequest,
        response: Response,
        hipaw_session: Annotated[str | None, Cookie()] = None,
    ) -> BootstrapResponse:
        require_new_identity(hipaw_session)
        bootstrap = pairing.join_pair(request.invite_code, request.nickname, request.gender)
        set_session_cookie(response, bootstrap.session_token)
        return BootstrapResponse(invite_code=None, snapshot=bootstrap.snapshot)

    @router.get("/app-state", response_model=AppSnapshot)
    def app_state(
        viewer: Annotated[ViewerContext, Depends(require_viewer)],
    ) -> AppSnapshot:
        incubation.ensure_current_event(viewer.pair_id)
        return pairing.get_app_snapshot(viewer)

    @router.post(
        "/events/{event_id}/contributions",
        response_model=ContributionResponse,
    )
    def submit_contribution(
        event_id: str,
        request: ContributionInput,
        viewer: Annotated[ViewerContext, Depends(require_viewer)],
        idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
    ) -> ContributionResponse:
        result = cycle.submit_contribution(
            viewer,
            event_id,
            request,
            idempotency_key=idempotency_key,
        )
        return ContributionResponse.model_validate(result.model_dump())

    @router.post("/pets/hatch", response_model=HatchResponse)
    def hatch_pet(
        viewer: Annotated[ViewerContext, Depends(require_viewer)],
    ) -> HatchResponse:
        result = incubation.hatch(viewer)
        # 孵化成功后触发一次初始性格编译(docs/05 §七.4:内部触发)。
        # 真实模型编译约 10-15s,放后台线程执行,揭晓立即返回;
        # 先同步保存确定性基础档案，保证线程丢失或模型超时也不会出现空档案。
        if not result.replayed:
            personality.prepare_initial_fallback(viewer.pair_id)
            Thread(
                target=personality.compile_initial,
                args=(viewer.pair_id,),
                daemon=True,
                name=f"initial-compile-{viewer.pair_id[:8]}",
            ).start()
        return HatchResponse(
            snapshot=pairing.get_app_snapshot(viewer),
            replayed=result.replayed,
        )

    @router.post("/chat/messages", response_model=ChatSendResponse)
    def send_chat_message(
        request: ChatSendRequest,
        viewer: Annotated[ViewerContext, Depends(require_viewer)],
        idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
    ) -> ChatSendResponse:
        result = chat.send_message(
            viewer,
            request.content,
            idempotency_key=idempotency_key,
        )
        return ChatSendResponse.model_validate(result.model_dump())

    @router.get("/chat/messages", response_model=ChatMessageListResponse)
    def list_chat_messages(
        viewer: Annotated[ViewerContext, Depends(require_viewer)],
        after_id: str | None = None,
        limit: int = 50,
    ) -> ChatMessageListResponse:
        messages = chat.list_messages(viewer, after_id=after_id, limit=limit)
        return ChatMessageListResponse(messages=messages)

    @router.post("/pets/name", response_model=NameProposalResponse)
    def propose_pet_name(
        request: NameProposalRequest,
        viewer: Annotated[ViewerContext, Depends(require_viewer)],
    ) -> NameProposalResponse:
        result = incubation.propose_name(viewer, request.name)
        return NameProposalResponse.model_validate(result.model_dump())

    @router.post("/pets/name/reject", response_model=NameProposalResponse)
    def reject_pet_name(
        viewer: Annotated[ViewerContext, Depends(require_viewer)],
    ) -> NameProposalResponse:
        result = incubation.reject_name(viewer)
        return NameProposalResponse.model_validate(result.model_dump())

    @router.post("/pets/name/confirm", response_model=NameProposalResponse)
    def confirm_pet_name(
        viewer: Annotated[ViewerContext, Depends(require_viewer)],
    ) -> NameProposalResponse:
        result = incubation.confirm_name(viewer)
        return NameProposalResponse.model_validate(result.model_dump())

    return router


def build_dev_clock_router(clock: MutableClock) -> APIRouter:
    """Test-only endpoints; never registered unless HIPAW_ENABLE_DEV_CLOCK=1."""

    router = APIRouter(prefix="/api/v1/dev")

    class ClockRequest(BaseModel):
        now: str

    class ClockResponse(BaseModel):
        now: str

    @router.get("/clock", response_model=ClockResponse)
    def read_clock() -> ClockResponse:
        return ClockResponse(now=clock.now().isoformat())

    @router.post("/clock", response_model=ClockResponse)
    def set_clock(request: ClockRequest) -> ClockResponse:
        try:
            parsed = datetime.fromisoformat(request.now)
        except ValueError as error:
            raise DomainError("CLOCK_INVALID", "时间格式不正确") from error
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        clock.set_now(parsed)
        return ClockResponse(now=clock.now().isoformat())

    return router
