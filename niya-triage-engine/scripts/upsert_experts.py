r"""Upsert NIYA's real experts into the counsellors table.

    python scripts\upsert_experts.py
    python scripts\upsert_experts.py --deactivate-synthetic

Reads data/experts_niya.json. Matches existing rows by ref (E001…) or by
display name (case-insensitive). Updates matching fields so expertise stays
aligned with the profile docs; creates a row when nobody matches.

With --deactivate-synthetic, any active counsellor whose ref starts with C
(the fictional seed roster) is marked inactive so only real experts show.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from niya_triage.weekly_hours import dumps, loads  # noqa: E402
from webapp import db, roster, settings  # noqa: E402
from webapp.models import CounsellorProfile, join_values  # noqa: E402

EXPERTS_FILE = settings.PROJECT_ROOT / "data" / "experts_niya.json"


def _apply(profile: CounsellorProfile, record: dict) -> None:
    hours = record.get("working_hours_local") or [9.0, 18.0]
    years = float(record.get("years_experience", 0) or 0)
    # Keep existing prices if already set by admin; seed only when blank.
    current_price = profile.client_price_minor or 0
    if current_price <= 0:
        price = roster._seed_price(years)
        profile.counsellor_fee_minor = int(round(price * roster.SEED_COUNSELLOR_SHARE / 10000.0)) * 10000
        profile.client_price_minor = price
        profile.currency = settings.SESSION_CURRENCY

    profile.ref = str(record["id"]).strip()
    profile.display_name = record.get("display_name", profile.ref)
    profile.credentials = record.get("credentials", "")
    profile.active = bool(record.get("active", True))
    profile.capabilities = join_values(record.get("capabilities"))
    profile.category_experience = json.dumps(record.get("category_experience") or {})
    profile.years_experience = years
    profile.languages = join_values(record.get("languages")) or "english"
    profile.country_context = join_values(record.get("country_context"))
    profile.diaspora_background = bool(record.get("diaspora_background", False))
    profile.client_types = join_values(record.get("client_types")) or "student,professional"
    profile.timezone = record.get("timezone", "Asia/Kolkata")
    profile.working_hours_start = float(hours[0])
    profile.working_hours_end = float(hours[1])
    profile.weekly_hours = dumps(
        loads(record.get("weekly_hours"), float(hours[0]), float(hours[1]))
    )
    profile.next_available_hours = float(record.get("next_available_hours", 24.0))
    profile.slots_next_7_days = int(record.get("slots_next_7_days", 0))
    profile.active_cases = int(record.get("active_cases", profile.active_cases or 0))
    profile.max_cases = int(record.get("max_cases", 20))
    profile.preferred_complexity = record.get("preferred_complexity", "moderate")
    profile.max_complexity = record.get("max_complexity", "high")
    profile.satisfaction = float(record.get("satisfaction", 0.0))
    profile.completion_rate = float(record.get("completion_rate", 0.0))
    profile.return_rate = float(record.get("return_rate", 0.0))
    profile.referral_rate = float(record.get("referral_rate", 0.0))
    profile.rematch_rate = float(record.get("rematch_rate", 0.0))
    profile.sessions_delivered = int(record.get("sessions_delivered", 0))
    profile.escalation_capability = bool(record.get("escalation_capability", False))
    profile.clinically_qualified = bool(record.get("clinically_qualified", False))
    profile.crisis_trained = bool(record.get("crisis_trained", False))
    profile.notes = record.get("notes", "")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--deactivate-synthetic",
        action="store_true",
        help="Mark fictional C### seed counsellors inactive",
    )
    args = parser.parse_args()

    with open(EXPERTS_FILE, encoding="utf-8") as handle:
        payload = json.load(handle)
    records = payload["counsellors"]

    print(f"Database: {settings.describe()['database_target']}")
    print(f"Upserting {len(records)} experts from {EXPERTS_FILE.name}")
    print()

    db.init_db()

    with db.session_scope() as session:
        by_ref = {
            profile.ref: profile
            for profile in session.scalars(select(CounsellorProfile)).all()
        }
        by_name = {
            profile.display_name.strip().lower(): profile for profile in by_ref.values()
        }

        for record in records:
            ref = str(record["id"]).strip()
            name = str(record.get("display_name", "")).strip().lower()
            profile = by_ref.get(ref) or by_name.get(name)
            action = "updated" if profile is not None else "created"
            if profile is None:
                profile = CounsellorProfile(ref=ref)
                session.add(profile)
            _apply(profile, record)
            print(f"  {action:7}  {profile.ref}  {profile.display_name}")

        deactivated = 0
        if args.deactivate_synthetic:
            for profile in session.scalars(select(CounsellorProfile)).all():
                if profile.ref.startswith("C") and profile.active:
                    profile.active = False
                    deactivated += 1
            print(f"\nDeactivated {deactivated} synthetic C### roster entries.")

        session.commit()

    print("\nDone. Matching will use these capabilities on the next triage.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
