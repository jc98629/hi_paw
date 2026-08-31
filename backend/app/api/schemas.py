from typing import Literal

from pydantic import BaseModel, Field

from app.modules.chat import ChatMessageSnapshot, SendMessageResult
from app.modules.incubation import HatchResult, NamingResult
from app.modules.interaction_cycle import ContributionInput, InteractionResult
from app.modules.pairing import AppSnapshot


class CreatePairRequest(BaseModel):
    nickname: str = Field(min_length=1, max_length=12)
    gender: Literal["female", "male"] | None = None


class JoinPairRequest(BaseModel):
    nickname: str = Field(min_length=1, max_length=12)
    invite_code: str = Field(min_length=8, max_length=8)
    gender: Literal["female", "male"] | None = None


class BootstrapResponse(BaseModel):
    invite_code: str | None
    snapshot: AppSnapshot


class ContributionResponse(InteractionResult):
    pass


class HatchResponse(HatchResult):
    pass


class NameProposalRequest(BaseModel):
    name: str = Field(min_length=1, max_length=12)


class NameProposalResponse(NamingResult):
    pass


class ChatSendRequest(BaseModel):
    content: str = Field(min_length=1, max_length=1000)


class ChatSendResponse(SendMessageResult):
    pass


class ChatMessageListResponse(BaseModel):
    messages: list[ChatMessageSnapshot]


__all__ = [
    "BootstrapResponse",
    "ChatMessageListResponse",
    "ChatSendRequest",
    "ChatSendResponse",
    "ContributionInput",
    "ContributionResponse",
    "CreatePairRequest",
    "HatchResponse",
    "JoinPairRequest",
    "NameProposalRequest",
    "NameProposalResponse",
]
