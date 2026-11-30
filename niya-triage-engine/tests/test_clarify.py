"""Clarifying prompts for broad intakes, and the 50% display cut-off."""

from __future__ import annotations

from niya_triage import IntakeRequest, triage
from niya_triage.clarify import (
    DISPLAY_MIN_MATCH_SCORE,
    apply_option,
    filter_display_matches,
    prompt_for,
)
from niya_triage.counsellors import CounsellorRepository
from niya_triage.types import CounsellorMatch, MatchBreakdown


def _result(text: str):
    return triage(
        IntakeRequest(text=text, country="india", user_type="professional"),
        log=False,
    )


def test_relationship_issues_asks_what_kind():
    result = _result("I want to talk about relationship issues")
    prompt = prompt_for("I want to talk about relationship issues", result)
    assert prompt is not None
    assert prompt.id == "relationship"
    assert any(option.id == "partner" for option in prompt.options)


def test_specific_partner_language_skips_clarify():
    text = "I am having relationship problems with my partner"
    result = _result(text)
    assert prompt_for(text, result) is None


def test_choosing_partner_routes_to_relationship_conflict():
    original = "I want to talk about relationship issues"
    preview = _result(original)
    prompt = prompt_for(original, preview)
    option = next(item for item in prompt.options if item.id == "partner")
    clarified = apply_option(original, option)
    result = _result(clarified)
    assert result.primary_category == "relationship_conflict"


def test_matches_under_half_are_hidden():
    matches = [
        CounsellorMatch(
            counsellor_id="A",
            display_name="A",
            score=0.81,
            breakdown=MatchBreakdown(problem_fit=0.81),
        ),
        CounsellorMatch(
            counsellor_id="B",
            display_name="B",
            score=0.49,
            breakdown=MatchBreakdown(problem_fit=0.49),
        ),
    ]
    kept = filter_display_matches(matches)
    assert [match.counsellor_id for match in kept] == ["A"]
    assert DISPLAY_MIN_MATCH_SCORE == 0.50
