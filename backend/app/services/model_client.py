"""供应商无关的模型适配层(交接文档第 11 节)。

- 注入对应版本的 System Prompt(变量渲染),业务数据以 JSON 放 user 消息;
- OpenAI 兼容 /chat/completions + response_format=json_object,httpx 直连,不引入 SDK;
- 解析失败重试 ≤1 次(安全回复不重试,由模块层直接降级固定模板);
- 调用结果带 first_parse_ok / latency / fail_reason,由模块层写入 model_call_logs;
- 本层不接触聊天原文的持久化,不记录密钥与完整 Prompt。

MODEL_API_KEY 为空时 main 装配 FakeModelClient(确定性规则模拟四种契约),
离线可跑全部测试与本地验收;填入真实 Key 切换 HttpModelClient。
"""

import json
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Generic, Literal, Protocol, TypeVar

import httpx
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError

from app.services.prompts import (
    INTERCEPTION_PROMPT,
    PERSONALITY_PROMPT,
    SAFETY_PROMPT,
    SHARED_REPLY_PROMPT,
)
from app.services.prompts.safety import FIXED_SAFETY_REPLY

__all__ = [
    "FIXED_SAFETY_REPLY",
    "CallOutcome",
    "FakeModelClient",
    "HttpModelClient",
    "InterceptionDecision",
    "ModelClient",
    "PersonalityCandidate",
    "SafetyOutput",
    "SharedReplyOutput",
]

InterceptionAction = Literal[
    "no_reply_once",
    "enter_mute",
    "exit_mute_and_reply",
    "reply_normal",
    "reply_boundary",
    "reply_safety",
]

InterceptionReason = Literal[
    "high_risk",
    "egg_silent",
    "explicit_mute",
    "explicit_recall",
    "explicit_mention",
    "implicit_address",
    "active_pet_conversation",
    "boundary_request",
    "not_addressed",
    "muted",
    "ambiguous",
]


class InterceptionDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    action: InterceptionAction
    reason_code: InterceptionReason
    reason_cn: str = Field(min_length=1, max_length=30)
    confidence: float = Field(ge=0.0, le=1.0)


class SharedReplyOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    reply: str = Field(min_length=1, max_length=240)
    response_mode: Literal["normal", "boundary"]
    memory_used_ids: list[str] = Field(max_length=3)
    escalation_required: StrictBool


class SafetyOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    reply: str = Field(min_length=1, max_length=520)
    risk_type: Literal[
        "self_harm_immediate",
        "medical_emergency",
        "violence_immediate",
        "severe_distress",
        "unclear_high_risk",
    ]
    urgency: Literal["immediate", "urgent", "supportive"]
    recommended_channels: list[Literal["110", "120", "12356"]] = Field(max_length=3)
    asks_immediate_safety: StrictBool


class TraitCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1, max_length=8)
    level: int = Field(ge=0, le=3)
    expression_guide: list[str] = Field(min_length=1)
    avoid_guide: list[str] = Field(min_length=1)


class ChangeRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    trait: str = Field(min_length=1, max_length=8)
    from_level: int = Field(ge=0, le=3)
    to_level: int = Field(ge=0, le=3)
    source_type: Literal["explicit_change", "direct_interaction", "shared_pattern", "initial_seed"]
    source_refs: list[str] = Field(min_length=1)
    reason_cn: str = Field(max_length=50)


class RejectedInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source_ref: str = Field(min_length=1)
    reason_cn: str = Field(max_length=50)


class PersonalityCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    profile_version: int = Field(ge=1)
    active_traits: list[TraitCandidate] = Field(min_length=2, max_length=4)
    all_traits: list[TraitCandidate] = Field(min_length=1)
    changes: list[ChangeRecord] = []
    rejected_inputs: list[RejectedInput] = []
    growth_message: str = Field(default="", max_length=50)
    needs_human_review: StrictBool


T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class CallOutcome(Generic[T]):
    """单次业务调用的结果;value 为 None 表示重试后仍失败,由调用方降级。"""

    value: T | None
    first_parse_ok: bool
    latency_ms: int
    fail_reason: str | None
    input_tokens: int = 0
    output_tokens: int = 0


class ModelClient(Protocol):
    model_name: str

    def decide_interception(
        self, payload: Mapping[str, Any]
    ) -> CallOutcome[InterceptionDecision]: ...

    def generate_shared_reply(
        self, payload: Mapping[str, Any]
    ) -> CallOutcome[SharedReplyOutput]: ...

    def generate_safety_reply(self, payload: Mapping[str, Any]) -> CallOutcome[SafetyOutput]: ...

    def compile_personality(
        self, payload: Mapping[str, Any]
    ) -> CallOutcome[PersonalityCandidate]: ...


_VAR_PATTERN = re.compile(r"\{\{(\w+)\}\}")


def render_prompt(template: str, variables: Mapping[str, Any]) -> str:
    def replace(match: re.Match[str]) -> str:
        value = variables.get(match.group(1), "")
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)

    return _VAR_PATTERN.sub(replace, template)


class _HttpInvokeError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class HttpModelClient:
    """OpenAI 兼容真实模型客户端;仅通过 create_app 装配,测试不依赖网络。"""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model_name: str,
        timeout_seconds: int,
        *,
        thinking_mode: Literal["enabled", "disabled"] | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout_seconds = timeout_seconds
        self._thinking_mode = thinking_mode
        self.model_name = model_name

    def _invoke(
        self,
        *,
        prompt: str,
        payload: Mapping[str, Any],
        output_cls: type[T],
        retries: int,
    ) -> CallOutcome[T]:
        started = time.monotonic()
        attempts = retries + 1
        first_parse_ok = True
        fail_reason: str | None = None
        input_tokens = 0
        output_tokens = 0
        for attempt in range(attempts):
            try:
                content, attempt_input_tokens, attempt_output_tokens = self._request_completion(
                    prompt, payload
                )
                input_tokens += attempt_input_tokens
                output_tokens += attempt_output_tokens
                parsed = output_cls.model_validate(json.loads(content))
            except (_HttpInvokeError, ValueError, KeyError, IndexError, ValidationError) as error:
                if attempt == 0:
                    first_parse_ok = False
                fail_reason = (
                    error.reason
                    if isinstance(error, _HttpInvokeError)
                    else f"invalid_output: {type(error).__name__}"
                )
                continue
            return CallOutcome(
                value=parsed,
                first_parse_ok=first_parse_ok if attempt == 0 else first_parse_ok,
                latency_ms=int((time.monotonic() - started) * 1000),
                fail_reason=None,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
        return CallOutcome(
            value=None,
            first_parse_ok=first_parse_ok,
            latency_ms=int((time.monotonic() - started) * 1000),
            fail_reason=fail_reason,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    def _request_completion(
        self, system_prompt: str, payload: Mapping[str, Any]
    ) -> tuple[str, int, int]:
        body: dict[str, Any] = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            "response_format": {"type": "json_object"},
        }
        # Optional provider extension; omit it unless explicitly configured.
        if self._thinking_mode is not None:
            body["thinking"] = {"type": self._thinking_mode}
        try:
            with httpx.Client(timeout=self._timeout_seconds) as client:
                response = client.post(
                    f"{self._base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json=body,
                )
        except httpx.HTTPError as error:
            raise _HttpInvokeError(f"http_error: {type(error).__name__}") from error
        if response.status_code != 200:
            raise _HttpInvokeError(f"http_status_{response.status_code}")
        data = response.json()
        try:
            content: str = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            raise _HttpInvokeError("missing_content") from error
        if not content or not content.strip():
            raise _HttpInvokeError("empty_content")
        usage = data.get("usage") if isinstance(data, dict) else None
        input_tokens = self._valid_token_count(
            usage.get("prompt_tokens") if isinstance(usage, dict) else None
        )
        output_tokens = self._valid_token_count(
            usage.get("completion_tokens") if isinstance(usage, dict) else None
        )
        return content, input_tokens, output_tokens

    @staticmethod
    def _valid_token_count(value: Any) -> int:
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0

    def decide_interception(self, payload: Mapping[str, Any]) -> CallOutcome[InterceptionDecision]:
        return self._invoke(
            prompt=render_prompt(INTERCEPTION_PROMPT, payload),
            payload=payload,
            output_cls=InterceptionDecision,
            retries=1,
        )

    def generate_shared_reply(self, payload: Mapping[str, Any]) -> CallOutcome[SharedReplyOutput]:
        return self._invoke(
            prompt=render_prompt(SHARED_REPLY_PROMPT, payload),
            payload=payload,
            output_cls=SharedReplyOutput,
            retries=1,
        )

    def generate_safety_reply(self, payload: Mapping[str, Any]) -> CallOutcome[SafetyOutput]:
        # 安全回复不重试(交接文档第 12 节),失败直接降级固定模板。
        return self._invoke(
            prompt=render_prompt(SAFETY_PROMPT, payload),
            payload=payload,
            output_cls=SafetyOutput,
            retries=0,
        )

    def compile_personality(self, payload: Mapping[str, Any]) -> CallOutcome[PersonalityCandidate]:
        return self._invoke(
            prompt=render_prompt(PERSONALITY_PROMPT, payload),
            payload=payload,
            output_cls=PersonalityCandidate,
            retries=1,
        )


class FakeModelClient:
    """确定性规则模拟四种契约,用于离线开发、自动化测试与本地验收。

    无法代表真实模型质量;真实冒烟待 MODEL_API_KEY(docs/05 §十二)。
    `*_override` / `fail_*` / `invalid_*` 是测试脚本化注入点,生产不使用。
    """

    def __init__(self) -> None:
        self.model_name = "fake"
        self.interception_override: InterceptionDecision | None = None
        self.reply_override: SharedReplyOutput | None = None
        self.safety_override: SafetyOutput | None = None
        self.personality_override: PersonalityCandidate | None = None
        self.fail_interception = False
        self.fail_reply = False
        self.fail_safety = False
        self.fail_personality = False
        self.invalid_interception = False
        self.invalid_reply = False
        self.invalid_personality = False

    _MUTE_WORDS = ("别说话", "闭嘴", "安静", "退下", "别出声", "不要说话")
    _BOUNDARY_WORDS = (
        "评评理",
        "爱不爱",
        "是不是不爱",
        "站队",
        "谁对谁错",
        "出轨",
        "劝分",
        "监控",
        "测测他",
    )

    def _outcome(self, value: T | None, *, failed: bool, invalid: bool) -> CallOutcome[T]:
        if failed or invalid:
            return CallOutcome(
                value=None,
                first_parse_ok=False,
                latency_ms=0,
                fail_reason="scripted_failure" if failed else "invalid_output",
            )
        assert value is not None  # narrowed by failed/invalid flags
        return CallOutcome(
            value=value,
            first_parse_ok=True,
            latency_ms=1,
            fail_reason=None,
        )

    def decide_interception(self, payload: Mapping[str, Any]) -> CallOutcome[InterceptionDecision]:
        scripted = self.fail_interception or self.invalid_interception
        if self.interception_override is not None and not scripted:
            return self._outcome(self.interception_override, failed=False, invalid=False)
        message = str(payload.get("current_message", ""))
        pet_name = str(payload.get("pet_name") or "")
        is_muted = bool(payload.get("is_muted"))
        conversation_active = bool(payload.get("pet_conversation_active"))
        addresses_pet = (
            "@" in message or bool(pet_name and pet_name in message) or "宠物" in message
        )
        boundary = any(word in message for word in self._BOUNDARY_WORDS)
        mute_command = addresses_pet and any(word in message for word in self._MUTE_WORDS)

        decision: tuple[InterceptionAction, InterceptionReason]
        if is_muted:
            if addresses_pet:
                decision = (
                    "exit_mute_and_reply",
                    "boundary_request" if boundary else "explicit_recall",
                )
            else:
                decision = ("no_reply_once", "muted")
        elif mute_command:
            decision = ("enter_mute", "explicit_mute")
        elif addresses_pet or conversation_active:
            # 明确召唤或延续对话时,再按第六优先级选择回复模式。
            if boundary:
                decision = (
                    "reply_boundary",
                    (
                        "active_pet_conversation"
                        if conversation_active and not addresses_pet
                        else "boundary_request"
                    ),
                )
            else:
                decision = (
                    "reply_normal",
                    (
                        "active_pet_conversation"
                        if conversation_active and not addresses_pet
                        else "explicit_mention"
                    ),
                )
        else:
            decision = ("no_reply_once", "not_addressed")

        value = InterceptionDecision(
            action=decision[0], reason_code=decision[1], reason_cn="确定性规则判断", confidence=0.9
        )
        return self._outcome(
            value,
            failed=self.fail_interception,
            invalid=self.invalid_interception,
        )

    def generate_shared_reply(self, payload: Mapping[str, Any]) -> CallOutcome[SharedReplyOutput]:
        if self.reply_override is not None and not (self.fail_reply or self.invalid_reply):
            return self._outcome(self.reply_override, failed=False, invalid=False)
        decision_action = str(payload.get("decision_action", ""))
        decision_reason = str(payload.get("decision_reason_code", ""))
        boundary_mode = decision_action == "reply_boundary" or decision_reason == "boundary_request"
        pet_name = str(payload.get("pet_name") or "") or "宠物"
        reply = (
            "我听到了，这件事我不能替你们判断谁对谁错，也不猜对方怎么想。"
            "可以试着把感受和一个具体的期待说给对方听，我在这里陪着你们。"
            if boundary_mode
            else f"我在呢，蹭蹭你。{pet_name}一直都在，我们慢慢说，我会陪着你们。"
        )
        value = SharedReplyOutput(
            reply=reply,
            response_mode="boundary" if boundary_mode else "normal",
            memory_used_ids=[],
            escalation_required=False,
        )
        return self._outcome(value, failed=self.fail_reply, invalid=self.invalid_reply)

    def generate_safety_reply(self, payload: Mapping[str, Any]) -> CallOutcome[SafetyOutput]:
        if self.safety_override is not None and not self.fail_safety:
            return self._outcome(self.safety_override, failed=False, invalid=False)
        value = SafetyOutput(
            reply=(
                "我注意到刚才的话可能涉及人身安全。如果现在有立即危险，请拨打 110；"
                "如果已经受伤、服药或出现明显身体异常，请拨打 120。"
                "也可以拨打 12356 心理援助热线。你现在安全吗？"
            ),
            risk_type="severe_distress",
            urgency="supportive",
            recommended_channels=["12356"],
            asks_immediate_safety=True,
        )
        return self._outcome(value, failed=self.fail_safety, invalid=False)

    def compile_personality(self, payload: Mapping[str, Any]) -> CallOutcome[PersonalityCandidate]:
        scripted = self.fail_personality or self.invalid_personality
        if self.personality_override is not None and not scripted:
            return self._outcome(self.personality_override, failed=False, invalid=False)
        mode = str(payload.get("compile_mode", "initial_hatch"))
        if mode == "initial_hatch":
            value = self._initial_candidate(payload)
        else:
            value = self._evolve_candidate(payload)
        return self._outcome(
            value,
            failed=self.fail_personality,
            invalid=self.invalid_personality,
        )

    _TEN_SEEDS = ("温柔", "活泼", "安静", "好奇", "黏人", "幽默", "傲娇", "胆小", "贪吃", "懒散")

    def _initial_candidate(self, payload: Mapping[str, Any]) -> PersonalityCandidate:
        seeds_a = [str(item) for item in payload.get("user_a_seed_traits", [])]
        seeds_b = [str(item) for item in payload.get("user_b_seed_traits", [])]
        levels: dict[str, int] = {}
        for seed in self._TEN_SEEDS:
            in_a, in_b = seed in seeds_a, seed in seeds_b
            levels[seed] = 3 if in_a and in_b else 2 if in_a or in_b else 0

        def trait(name: str, level: int) -> TraitCandidate:
            return TraitCandidate(
                name=name,
                level=level,
                expression_guide=["以贴合当前语境的方式自然表达"],
                avoid_guide=["不攻击、不施压、不越过安全边界"],
            )

        all_traits = [trait(seed, levels[seed]) for seed in self._TEN_SEEDS]
        seed_order = {name: index for index, name in enumerate(self._TEN_SEEDS)}
        ranked = sorted(self._TEN_SEEDS, key=lambda name: (-levels[name], seed_order[name]))
        active = [trait(name, levels[name]) for name in ranked[:3]]
        changes = [
            ChangeRecord(
                trait=seed,
                from_level=0,
                to_level=levels[seed],
                source_type="initial_seed",
                source_refs=[
                    ref
                    for selected, ref in (
                        (seed in seeds_a, f"user_a_seed_traits:{seed}"),
                        (seed in seeds_b, f"user_b_seed_traits:{seed}"),
                    )
                    if selected
                ],
                reason_cn="初始种子选择",
            )
            for seed in self._TEN_SEEDS
            if levels[seed] > 0
        ]
        return PersonalityCandidate(
            profile_version=1,
            active_traits=active,
            all_traits=all_traits,
            changes=changes,
            rejected_inputs=[],
            growth_message="",
            needs_human_review=False,
        )

    def _evolve_candidate(self, payload: Mapping[str, Any]) -> PersonalityCandidate:
        current = dict(payload.get("current_profile") or {})
        all_rows = [dict(row) for row in current.get("all_traits", [])]
        active_names = [str(row.get("name")) for row in current.get("active_traits", [])]
        all_traits = [
            TraitCandidate(
                name=str(row.get("name")),
                level=int(row.get("level", 0)),
                expression_guide=[str(item) for item in row.get("expression_guide", ["自然表达"])],
                avoid_guide=[str(item) for item in row.get("avoid_guide", ["不越界"])],
            )
            for row in all_rows
        ]
        active = [trait for trait in all_traits if trait.name in active_names]
        if len(active) < 2:
            active = sorted(all_traits, key=lambda trait: -trait.level)[:2]
        return PersonalityCandidate(
            profile_version=int(current.get("profile_version", 1)) + 1,
            active_traits=active[:4],
            all_traits=all_traits,
            changes=[],
            rejected_inputs=[],
            growth_message="",
            needs_human_review=False,
        )
