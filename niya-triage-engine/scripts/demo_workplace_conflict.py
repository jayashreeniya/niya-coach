"""Rank the real experts for a workplace-conflicts intake."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from niya_triage import IntakeRequest, triage
from niya_triage.counsellors import CounsellorRepository
from niya_triage.taxonomy import CATEGORIES


def main() -> int:
    repo = CounsellorRepository.from_file(
        Path(__file__).resolve().parent.parent / "data" / "experts_niya.json"
    )
    request = IntakeRequest(
        text="I want to talk about workplace conflicts",
        user_type="professional",
        country="india",
        preferred_languages=["english"],
    )
    result = triage(request, repository=repo, log=False)
    category = CATEGORIES.get(result.primary_category)

    print(f"PRIMARY: {result.primary_category} — {category.label if category else ''}")
    print(f"SECONDARIES: {result.secondary_categories}")
    print(f"CONFIDENCE: {result.confidence_score:.3f}")
    print(f"PATHWAY: {result.recommended_pathway}")
    if category:
        print(f"REQUIRED: {category.required_capabilities}")
        print(f"PREFERRED: {category.preferred_capabilities}")
    print()
    print("RANKED SHORTLIST:")
    for index, match in enumerate(result.shortlist, 1):
        b = match.breakdown
        print(f"{index}. {match.display_name}  total={match.score:.3f}")
        print(
            "   "
            f"problem={b.problem_fit:.3f} "
            f"avail={b.availability:.3f} "
            f"lang={b.language_fit:.3f} "
            f"culture={b.cultural_fit:.3f} "
            f"tz={b.timezone_fit:.3f} "
            f"outcome={b.historical_outcome:.3f}"
        )
        missing = ", ".join(match.capabilities_missing) or "none"
        print(f"   missing required caps: {missing}")
        print("   rationale:", "; ".join(match.rationale[:5]))
    if result.rejected:
        print()
        print("REJECTED:")
        for rejection in result.rejected:
            print(f" - {rejection.display_name}: {rejection.reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
