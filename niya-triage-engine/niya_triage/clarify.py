"""Ask a short follow-up when the first intake is too broad to match well.

People often write "relationship issues" or "I am stressed" without saying
which kind. Forcing a category on that text produces a low-confidence default
and a misleading shortlist. Better to offer a few plain options, then re-run
triage with a clearer sentence.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence

from .classifier import LOW_CONFIDENCE_THRESHOLD
from .types import TriageResult

# Match the product rule: under half is not shown as a recommendation.
DISPLAY_MIN_MATCH_SCORE = 0.50


@dataclass(frozen=True)
class ClarifyOption:
    id: str
    label: str
    #: Appended to the original text so the classifier gets a concrete signal.
    append: str


@dataclass(frozen=True)
class ClarifyPrompt:
    id: str
    question: str
    hint: str
    options: Sequence[ClarifyOption]


# Order matters: first matching prompt wins.
_PROMPTS: Sequence[ClarifyPrompt] = (
    ClarifyPrompt(
        id="relationship",
        question="What kind of relationship is this about?",
        hint="That helps us match you with the right kind of support.",
        options=(
            ClarifyOption(
                "partner",
                "My partner, spouse, or romantic relationship",
                " Specifically with my partner or marriage.",
            ),
            ClarifyOption(
                "family",
                "Family or parents",
                " Specifically with my family or parents.",
            ),
            ClarifyOption(
                "friends",
                "Friends or social life",
                " Specifically feeling isolated from friends or my social life.",
            ),
            ClarifyOption(
                "workplace_people",
                "People at work (manager, colleagues)",
                " Specifically workplace conflict with my manager or colleagues.",
            ),
            ClarifyOption(
                "loneliness",
                "Loneliness / wanting connection",
                " Specifically loneliness and wanting more connection.",
            ),
        ),
    ),
    ClarifyPrompt(
        id="work",
        question="What about work feels hardest right now?",
        hint="Work stress and workplace conflict need different kinds of support.",
        options=(
            ClarifyOption(
                "conflict",
                "Conflict with my manager or team",
                " Specifically workplace conflict with my manager or colleagues.",
            ),
            ClarifyOption(
                "performance",
                "Performance pressure, workload, or burnout",
                " Specifically work performance pressure, workload and burnout.",
            ),
            ClarifyOption(
                "career",
                "Career direction or a big work change",
                " Specifically career direction and work-life balance.",
            ),
        ),
    ),
    ClarifyPrompt(
        id="stress",
        question="Where is the stress coming from most?",
        hint="A little more detail helps us find someone who fits.",
        options=(
            ClarifyOption(
                "work_stress",
                "Work or studies",
                " The stress is mainly from work or studies.",
            ),
            ClarifyOption(
                "home_stress",
                "Home, family, or relationships",
                " The stress is mainly from family or relationships.",
            ),
            ClarifyOption(
                "anxiety",
                "Worry, anxiety, or overthinking",
                " Mainly anxiety, worry and overthinking.",
            ),
            ClarifyOption(
                "sleep",
                "Sleep or daily routine falling apart",
                " Mainly sleep and daily routine breaking down.",
            ),
        ),
    ),
    ClarifyPrompt(
        id="general",
        question="Which of these is closest to what you need?",
        hint="We were not sure from the first description. Pick the closest fit.",
        options=(
            ClarifyOption(
                "work_general",
                "Work or career",
                " This is mainly about work and career pressure.",
            ),
            ClarifyOption(
                "relationship_general",
                "A relationship or family",
                " This is mainly about my partner, marriage or family.",
            ),
            ClarifyOption(
                "mood_general",
                "Mood, anxiety, or feeling low",
                " This is mainly about anxiety, low mood or emotional overwhelm.",
            ),
            ClarifyOption(
                "loneliness_general",
                "Loneliness or adjusting to a new place",
                " This is mainly about loneliness and adjusting to a new place.",
            ),
            ClarifyOption(
                "grief_general",
                "Grief or a big life change",
                " This is mainly about grief or a major life transition.",
            ),
        ),
    ),
)


def _normalised(text: str) -> str:
    return " ".join((text or "").lower().split())


def prompt_for(text: str, result: TriageResult) -> Optional[ClarifyPrompt]:
    """Return a clarifying prompt when the intake is too broad, else None."""
    if result.safety and result.safety.block_automated_pathway:
        return None

    normalised = _normalised(text)
    if not normalised:
        return None

    # Specific relationship language is already enough for the classifier.
    relationship_specific = any(
        token in normalised
        for token in (
            "my partner",
            "my boyfriend",
            "my girlfriend",
            "my husband",
            "my wife",
            "marriage",
            "divor",
            "breakup",
            "broke up",
            "we fight",
            "we keep fighting",
        )
    )
    if "relationship" in normalised and not relationship_specific:
        return _PROMPTS[0]

    work_broad = any(
        token in normalised
        for token in ("work", "job", "office", "career", "boss", "manager", "workplace")
    )
    work_specific = any(
        token in normalised
        for token in (
            "workplace conflict",
            "my manager",
            "my boss",
            "burnout",
            "burnt out",
            "performance review",
            "workload",
            "pip",
        )
    )
    if work_broad and not work_specific and result.confidence_score < 0.70:
        return _PROMPTS[1]

    stress_broad = any(
        token in normalised for token in ("stress", "stressed", "overwhelmed", "not okay", "struggling")
    )
    if stress_broad and result.confidence_score < LOW_CONFIDENCE_THRESHOLD:
        return _PROMPTS[2]

    # Low confidence alone is not enough: a clear "my partner" match can sit at
    # 0.50 because of the single-signal cap. Only ask the general question when
    # we fell through to the vague default category.
    if (
        result.confidence_score < LOW_CONFIDENCE_THRESHOLD
        and result.primary_category == "adjustment_loneliness"
    ):
        return _PROMPTS[3]

    return None


def needs_clarification(text: str, result: TriageResult) -> bool:
    return prompt_for(text, result) is not None


def option_by_id(prompt: ClarifyPrompt, option_id: str) -> Optional[ClarifyOption]:
    for option in prompt.options:
        if option.id == option_id:
            return option
    return None


def apply_option(text: str, option: ClarifyOption) -> str:
    base = (text or "").strip()
    addition = option.append.strip()
    if not addition:
        return base
    if addition.lower() in base.lower():
        return base
    if base.endswith((".", "!", "?")):
        return f"{base} {addition}"
    return f"{base}. {addition}"


def filter_display_matches(matches: Sequence) -> List:
    """Keep only matches at or above the display threshold, still ranked."""
    return [match for match in matches if getattr(match, "score", 0) >= DISPLAY_MIN_MATCH_SCORE]
