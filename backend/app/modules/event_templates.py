"""Day 1-3 incubation event templates and the deterministic hatch rules.

All copy, options and scoring values here are temporary v1 rules
(template_version `dayN-v1`, hatch rules `hatch-rules-v1`): business rules are
not frozen yet, so tuning happens in this file only, never at call sites.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict

TraitKey = Literal["warm", "playful", "quiet", "curious"]

TRAIT_LABELS: dict[str, str] = {
    "warm": "温暖",
    "playful": "活泼",
    "quiet": "安静",
    "curious": "好奇",
}

# Day 1 trait vote -> pet palette (appearance key `palette`).
PALETTES: dict[str, str] = {
    "warm": "cream",  # 奶油
    "playful": "honey",  # 蜜橙
    "quiet": "mist",  # 雾蓝
    "curious": "sprout",  # 芽绿
}

# Day 2 care choice -> pet ears (appearance key `ears`).
CARE_EARS: dict[str, str] = {
    "story": "droopy",  # 垂耳
    "snack": "round",  # 圆耳
    "sunshine": "pointy",  # 立耳
    "tidy": "curly",  # 卷耳
}

# Day 3 weekend preference -> trait it feeds.
PREFERENCE_TRAITS: dict[str, str] = {
    "home": "quiet",
    "picnic": "playful",
    "citywalk": "curious",
    "exhibition": "warm",
}


class EventChoice(BaseModel):
    model_config = ConfigDict(frozen=True)

    value: str
    label: str
    detail: str


class DayTemplate(BaseModel):
    model_config = ConfigDict(frozen=True)

    day_index: int
    type: str
    template_version: str
    title: str
    prompt: str
    reward: str
    choices: list[EventChoice]


DAY_TEMPLATES: dict[int, DayTemplate] = {
    1: DayTemplate(
        day_index=1,
        type="get_to_know",
        template_version="day1-v1",
        title="初次认识",
        prompt="希望这颗蛋的性格更像哪一种？你们各选一次，答案不会替对方做决定。",
        reward="蛋壳出现第一道裂纹",
        choices=[
            EventChoice(value="warm", label="温暖", detail="会注意彼此的小情绪"),
            EventChoice(value="playful", label="活泼", detail="喜欢把小事变成游戏"),
            EventChoice(value="quiet", label="安静", detail="待在一起也不用一直说话"),
            EventChoice(value="curious", label="好奇", detail="总想和你们探索一点新东西"),
        ],
    ),
    2: DayTemplate(
        day_index=2,
        type="care_relay",
        template_version="day2-v1",
        title="照顾接力",
        prompt="选择一种方式，替对方照顾今天的蛋。",
        reward="蛋壳出现第二道裂纹",
        choices=[
            EventChoice(value="story", label="讲个睡前故事", detail="让它做个好梦"),
            EventChoice(value="snack", label="准备小零食", detail="补充一点能量"),
            EventChoice(value="sunshine", label="陪它晒太阳", detail="暖洋洋地待一会儿"),
            EventChoice(value="tidy", label="打扫它的小窝", detail="给成长留出干净空间"),
        ],
    ),
    3: DayTemplate(
        day_index=3,
        type="date_preference",
        template_version="day3-v1",
        title="约会偏好",
        prompt="选出你更想一起度过的周末。",
        reward="吸收共同偏好，准备孵化",
        choices=[
            EventChoice(value="home", label="安静宅家", detail="沙发、毯子和一部老电影"),
            EventChoice(value="picnic", label="户外野餐", detail="阳光、草地和小食盒"),
            EventChoice(value="citywalk", label="城市漫步", detail="没有目的地的路线"),
            EventChoice(value="exhibition", label="一起看展", detail="从画作聊到彼此"),
        ],
    ),
}

HATCH_RULES_VERSION = "hatch-rules-v1"

# 有效互动日结算数 -> 蛋阶段（docs/04 §六）。
STAGE_BY_SETTLED_DAYS: dict[int, str] = {1: "egg_day_1", 2: "egg_day_2", 3: "ready"}

# Deterministic tie-break priority for trait scores (docs/04 §八).
_TRAIT_PRIORITY: list[str] = ["warm", "playful", "quiet", "curious"]

_DAY1_VOTE_SCORE = 2
_DAY2_WARM_BONUS = 1
_DAY3_TRAIT_SCORE = 1
_MAX_LEVEL = 3


class HatchOutcome:
    """Deterministic hatch result computed from the six Day 1-3 contributions."""

    def __init__(
        self,
        traits: list[tuple[str, int, str]],
        appearance: dict[str, str],
    ) -> None:
        # traits: (trait_key, level, source_event_id)
        self.traits = traits
        self.appearance = appearance


def compute_hatch(
    contributions_by_day: dict[int, list[str]],
    event_ids_by_day: dict[int, str],
) -> HatchOutcome:
    """Compute traits and appearance from both members' choices per day.

    `contributions_by_day[day]` holds each member's raw choice value for that
    day's event; `event_ids_by_day[day]` the event that produced them. The
    result depends only on the inputs, so equal inputs always hatch equally.
    """
    day1_choices = contributions_by_day.get(1, [])
    day2_choices = contributions_by_day.get(2, [])
    day3_choices = contributions_by_day.get(3, [])

    scores: dict[str, int] = {key: 0 for key in _TRAIT_PRIORITY}
    for choice in day1_choices:
        if choice in scores:
            scores[choice] += _DAY1_VOTE_SCORE
    for _choice in day2_choices:
        # 照顾行为本身温暖：Day 2 统一给 warm 加分。
        scores["warm"] += _DAY2_WARM_BONUS
    for choice in day3_choices:
        mapped = PREFERENCE_TRAITS.get(choice)
        if mapped:
            scores[mapped] += _DAY3_TRAIT_SCORE

    def majority(choices: list[str], order: list[str], fallback: str) -> str:
        counts: dict[str, int] = {}
        for choice in choices:
            counts[choice] = counts.get(choice, 0) + 1

        def rank(choice: str) -> tuple[int, int]:
            return (-counts[choice], order.index(choice) if choice in order else len(order))

        ranked = sorted(counts, key=rank)
        return ranked[0] if ranked else fallback

    # Day 3 的偏好标签由多数偏好决定，平分时按选项固定顺序决胜，与输入顺序无关。
    day3_trait = PREFERENCE_TRAITS.get(
        majority(day3_choices, list(PREFERENCE_TRAITS), ""), ""
    )

    def sort_key(trait: str) -> tuple[int, int]:
        return (-scores[trait], _TRAIT_PRIORITY.index(trait))

    day1_top = sorted((key for key in _TRAIT_PRIORITY if key in day1_choices), key=sort_key)
    if len(day1_top) < 2:
        # 任一天只有单侧贡献（防御：正常路径不会发生），补齐优先级最高的项。
        day1_top = sorted(_TRAIT_PRIORITY, key=sort_key)
    label_keys = list(dict.fromkeys([*day1_top[:2], day3_trait]))
    label_keys = [key for key in label_keys if key]

    traits: list[tuple[str, int, str]] = []
    for key in label_keys[:3]:
        source_day = 3 if key == day3_trait and key not in day1_top[:2] else 1
        source_event_id = event_ids_by_day.get(source_day, "")
        traits.append((key, min(_MAX_LEVEL, scores[key]), source_event_id))

    day1_major = majority(day1_choices, _TRAIT_PRIORITY, "warm")
    palette = PALETTES.get(day1_major, "cream")
    ears = CARE_EARS.get(majority(day2_choices, list(CARE_EARS), "story"), "droopy")

    return HatchOutcome(traits=traits, appearance={"palette": palette, "ears": ears})
