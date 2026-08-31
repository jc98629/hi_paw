"""Stage 3 model prompts (docs/01-04-功能Prompt合集 v0.2, 逐字同步).

每份 Prompt 带 `{{variable}}` 占位符,由模型适配层注入变量后整体作为
system 消息;结构化业务数据以 JSON 放 user 消息(交接文档第 11 节)。
修改任何 Prompt 必须同步提升版本常量并更新回归用例。
"""

from app.services.prompts.interception import INTERCEPTION_PROMPT, INTERCEPTION_PROMPT_VERSION
from app.services.prompts.personality import PERSONALITY_PROMPT, PERSONALITY_PROMPT_VERSION
from app.services.prompts.safety import SAFETY_PROMPT, SAFETY_PROMPT_VERSION
from app.services.prompts.shared_reply import SHARED_REPLY_PROMPT, SHARED_REPLY_PROMPT_VERSION

__all__ = [
    "INTERCEPTION_PROMPT",
    "INTERCEPTION_PROMPT_VERSION",
    "PERSONALITY_PROMPT",
    "PERSONALITY_PROMPT_VERSION",
    "SAFETY_PROMPT",
    "SAFETY_PROMPT_VERSION",
    "SHARED_REPLY_PROMPT",
    "SHARED_REPLY_PROMPT_VERSION",
]
