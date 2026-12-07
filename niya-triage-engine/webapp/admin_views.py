"""The admin portal: onboarding counsellors and setting what they cost.

Kept in its own router so the client-facing routes and the internal ones are
separated in the source as well as by role. Every route here depends on
`require_admin`, which is what makes the separation real.

Money is entered and shown in major units (1,500.00) and stored in minor units
(150000), because storing currency as a float is how rounding errors end up in
someone's invoice.
"""

from __future__ import annotations

import json
import secrets
from typing import List, Optional

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from niya_triage.contact import normalise_phone
from niya_triage.emergency import supported_countries
from niya_triage.taxonomy import CATEGORIES, all_capabilities
from niya_triage.tz import known_zones
from niya_triage.weekly_hours import (
    days_for_template,
    default_weekdays,
    dumps as dumps_weekly,
    envelope,
    from_form as weekly_from_form,
    validate_weekly,
)

from . import db, roster, settings
from .deps import require_admin
from .models import Account, Booking, CounsellorProfile, Payment, join_values, Payout, utcnow
from .security import hash_password, is_valid_email, normalise_email
from .templating import templates

router = APIRouter(prefix="/admin")

CLIENT_TYPES = ["student", "professional", "couple", "family", "parent"]
COMPLEXITIES = ["low", "moderate", "high", "critical"]
LANGUAGES = [
    "english", "hindi", "tamil", "telugu", "malayalam", "punjabi",
    "bengali", "marathi", "gujarati", "urdu", "kannada",
]
#: Experience assigned to a category an admin ticks. The engine wants a 0..1
#: proficiency per category; asking an admin to type 21 numbers during
#: onboarding would guarantee sloppy data, so a tick means "works in this area"
#: and the value is uniform until real outcome data replaces it.
TICKED_EXPERIENCE = 0.8


def _page(request: Request, name: str, account: Account, status_code: int = 200, **extra):
    return templates.TemplateResponse(
        request, name, {"account": account, **extra}, status_code=status_code
    )


def _form_options(schedule=None) -> dict:
    weekly = schedule if schedule is not None else default_weekdays()
    return {
        "zones": known_zones(),
        "countries": supported_countries(),
        "languages": LANGUAGES,
        "client_types": CLIENT_TYPES,
        "complexities": COMPLEXITIES,
        "capabilities": all_capabilities(),
        "categories": sorted(CATEGORIES.values(), key=lambda item: item.label),
        "currency": settings.SESSION_CURRENCY,
        "schedule_days": days_for_template(weekly),
    }


def _multi(data, name: str) -> List[str]:
    return [str(value) for value in data.getlist(name) if str(value).strip()]


def _counsellor_form_from_request(data) -> dict:
    """Pull the onboarding/edit fields, including the weekly schedule grid."""
    weekly = weekly_from_form({key: data.get(key) for key in data.keys()})
    start, end = envelope(weekly) if any(weekly.values()) else (9.0, 18.0)
    return {
        "display_name": str(data.get("display_name") or ""),
        "email": str(data.get("email") or ""),
        "credentials": str(data.get("credentials") or ""),
        "phone": str(data.get("phone") or ""),
        "counsellor_fee": str(data.get("counsellor_fee") or ""),
        "client_price": str(data.get("client_price") or ""),
        "timezone_name": str(data.get("timezone_name") or ""),
        "working_hours_start": f"{start:g}",
        "working_hours_end": f"{end:g}",
        "weekly": weekly,
        "years_experience": str(data.get("years_experience") or "0"),
        "max_cases": str(data.get("max_cases") or "20"),
        "max_complexity": str(data.get("max_complexity") or "high"),
        "languages": _multi(data, "languages"),
        "country_context": _multi(data, "country_context"),
        "client_types": _multi(data, "client_types"),
        "capabilities": _multi(data, "capabilities"),
        "categories": _multi(data, "categories"),
        "notes": str(data.get("notes") or ""),
        "clinically_qualified": bool(data.get("clinically_qualified")),
        "crisis_trained": bool(data.get("crisis_trained")),
        "escalation_capability": bool(data.get("escalation_capability")),
    }


def _to_minor(raw: str) -> Optional[int]:
    """'1500' or '1,500.50' -> 150000. None if it is not a usable amount."""
    cleaned = (raw or "").strip().replace(",", "").replace("₹", "")
    if not cleaned:
        return None
    try:
        value = round(float(cleaned) * 100)
    except ValueError:
        return None
    return int(value) if value >= 0 else None


def _to_hour(raw: str, fallback: float) -> float:
    try:
        return max(0.0, min(24.0, float(str(raw).strip())))
    except (TypeError, ValueError):
        return fallback


def _to_number(raw: str, fallback: float) -> float:
    try:
        return float(str(raw).strip())
    except (TypeError, ValueError):
        return fallback


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------


@router.get("", response_class=HTMLResponse)
def dashboard(
    request: Request,
    account: Account = Depends(require_admin),
    session: Session = Depends(db.get_session),
):
    profiles = roster.profiles(session, include_inactive=True)

    # Margin actually taken, from the snapshots on paid bookings, rather than
    # what the current prices imply. The two differ as soon as anyone reprices,
    # and only the first one is money.
    earned = session.execute(
        select(
            func.count(Payment.id),
            func.coalesce(func.sum(Payment.amount_minor), 0),
            func.coalesce(func.sum(Payment.platform_fee_minor), 0),
            func.coalesce(func.sum(Payment.counsellor_fee_minor), 0),
        ).where(Payment.status == "paid")
    ).one()

    return _page(
        request, "admin/dashboard.html", account,
        profiles=profiles,
        active_count=sum(1 for item in profiles if item.active),
        without_login=[item for item in profiles if item.account_id is None],
        paid_sessions=earned[0],
        gross_minor=int(earned[1]),
        margin_minor=int(earned[2]),
        payout_minor=int(earned[3]),
        currency=settings.SESSION_CURRENCY,
        notice=request.query_params.get("notice", ""),
        error=request.query_params.get("error", ""),
    )


@router.get("/bookings", response_class=HTMLResponse)
def bookings(
    request: Request,
    account: Account = Depends(require_admin),
    session: Session = Depends(db.get_session),
):
    rows = session.execute(
        select(Booking, Payment)
        .join(Payment, Payment.booking_id == Booking.id)
        .order_by(Booking.start_utc.desc())
        .limit(100)
    ).all()
    return _page(
        request, "admin/bookings.html", account,
        rows=[{"booking": booking, "payment": payment} for booking, payment in rows],
    )


# ---------------------------------------------------------------------------
# Counsellor report: sessions, earnings, payouts
# ---------------------------------------------------------------------------


def _counsellor_report(session: Session, only_ref: Optional[str] = None) -> dict:
    """Per-counsellor session counts and money.

    * completed - a paid session whose end time has passed (or is marked completed)
    * open      - a paid, confirmed session that has not finished yet
    * earned    - the counsellor's fee on completed sessions, from the snapshot
                  taken at booking time
    * paid out  - payouts the admin has recorded (see Payout)
    * pending   - earned minus paid out
    * upcoming  - fee on open sessions, not yet owed
    """
    now = utcnow().replace(tzinfo=None)
    profiles = {p.ref: p for p in roster.profiles(session, include_inactive=True)}

    query = (
        select(Booking, Payment)
        .join(Payment, Payment.booking_id == Booking.id)
        .order_by(Booking.start_utc.desc())
    )
    if only_ref:
        query = query.where(Booking.counsellor_id == only_ref)
    rows = session.execute(query).all()

    payout_query = select(Payout).order_by(Payout.paid_on.desc(), Payout.id.desc())
    if only_ref:
        payout_query = payout_query.where(Payout.counsellor_ref == only_ref)
    payouts = session.scalars(payout_query).all()

    summary: dict = {}

    def bucket(ref: str, name: str) -> dict:
        if ref not in summary:
            profile = profiles.get(ref)
            summary[ref] = {
                "ref": ref,
                "name": profile.display_name if profile else name,
                "removed": profile is None,
                "completed": 0, "open": 0, "cancelled": 0,
                "earned": 0, "upcoming": 0, "paid_out": 0, "pending": 0,
            }
        return summary[ref]

    sessions = []
    for booking, payment in rows:
        entry = bucket(booking.counsellor_id, booking.counsellor_name)
        paid = payment.status == "paid"
        if booking.status in {"cancelled", "expired"}:
            if booking.status == "cancelled":
                entry["cancelled"] += 1
            state = booking.status
        elif paid and (booking.status == "completed" or booking.end_utc <= now):
            entry["completed"] += 1
            entry["earned"] += payment.counsellor_fee_minor
            state = "completed"
        elif paid and booking.status == "confirmed":
            entry["open"] += 1
            entry["upcoming"] += payment.counsellor_fee_minor
            state = "open"
        else:
            state = booking.status  # held, unpaid
        sessions.append({"booking": booking, "payment": payment, "state": state})

    for payout in payouts:
        bucket(payout.counsellor_ref, payout.counsellor_ref)["paid_out"] += payout.amount_minor

    # Counsellors with no activity still appear, so the picker and table are complete.
    for ref, profile in profiles.items():
        if not only_ref or ref == only_ref:
            bucket(ref, profile.display_name)

    for entry in summary.values():
        entry["pending"] = entry["earned"] - entry["paid_out"]

    ordered = sorted(summary.values(), key=lambda item: item["name"].lower())
    totals = {
        key: sum(item[key] for item in ordered)
        for key in ("completed", "open", "earned", "upcoming", "paid_out", "pending")
    }
    return {
        "rows": ordered, "totals": totals, "sessions": sessions,
        "payouts": payouts, "profiles": list(profiles.values()),
    }


@router.get("/reports", response_class=HTMLResponse)
def counsellor_report(
    request: Request,
    counsellor: str = "",
    account: Account = Depends(require_admin),
    session: Session = Depends(db.get_session),
):
    ref = counsellor.strip() or None
    report = _counsellor_report(session, ref)
    return _page(
        request, "admin/reports.html", account,
        selected=ref or "", currency=settings.SESSION_CURRENCY,
        notice=request.query_params.get("notice", ""),
        error=request.query_params.get("error", ""),
        **report,
    )


@router.post("/reports/payout")
def record_payout(
    counsellor_ref: str = Form(...),
    amount: str = Form(...),
    paid_on: str = Form(""),
    reference: str = Form(""),
    account: Account = Depends(require_admin),
    session: Session = Depends(db.get_session),
):
    """Record money actually sent to a counsellor. NIYA moves it by hand; this
    is the ledger that says how much has gone."""
    from datetime import date

    back = f"/admin/reports?counsellor={counsellor_ref}"
    profile = roster.profile_for(session, counsellor_ref)
    minor = _to_minor(amount)
    if profile is None or minor is None or minor <= 0:
        return RedirectResponse(f"{back}&error=Enter+a+valid+amount.", status_code=303)
    try:
        when = date.fromisoformat(paid_on) if paid_on else utcnow().date()
    except ValueError:
        return RedirectResponse(f"{back}&error=Enter+a+valid+date.", status_code=303)

    session.add(
        Payout(
            counsellor_ref=profile.ref,
            amount_minor=minor,
            currency=settings.SESSION_CURRENCY,
            paid_on=when,
            reference=reference.strip()[:120],
            recorded_by=account.email[:255],
        )
    )
    session.commit()
    return RedirectResponse(f"{back}&notice=Payout+recorded.", status_code=303)


# ---------------------------------------------------------------------------
# Onboarding
# ---------------------------------------------------------------------------


@router.get("/counsellors/new", response_class=HTMLResponse)
def new_counsellor_form(
    request: Request,
    account: Account = Depends(require_admin),
    session: Session = Depends(db.get_session),
):
    return _page(
        request, "admin/counsellor_form.html", account,
        profile=None, form={"ref": roster.next_ref(session)}, errors={},
        created=None, **_form_options(default_weekdays()),
    )


@router.post("/counsellors/new", response_class=HTMLResponse)
async def create_counsellor(
    request: Request,
    account: Account = Depends(require_admin),
    session: Session = Depends(db.get_session),
):
    data = await request.form()
    form = _counsellor_form_from_request(data)
    fee_minor = _to_minor(form["counsellor_fee"])
    price_minor = _to_minor(form["client_price"])
    errors = _validate(session, form, fee_minor, price_minor, existing=None)

    if errors:
        return _page(
            request, "admin/counsellor_form.html", account,
            profile=None, form=form, errors=errors, created=None,
            status_code=400, **_form_options(form.get("weekly")),
        )

    clean_email = normalise_email(form["email"])
    login: Optional[Account] = None
    temporary_password: Optional[str] = None
    if clean_email:
        # A readable one-time password, handed to the admin to pass on. Not
        # emailed, because sending credentials by email is worse, and not
        # reusable, because the counsellor is asked to change it on first use.
        temporary_password = f"niya-{secrets.token_hex(4)}"
        login = Account(
            email=clean_email,
            password_hash=hash_password(temporary_password),
            full_name=form["display_name"].strip()[:120],
            phone=normalise_phone(form["phone"]) if form["phone"].strip() else None,
            timezone=form["timezone_name"],
            role="counsellor",
            email_verified=True,
        )
        session.add(login)
        session.flush()

    profile = CounsellorProfile(ref=roster.next_ref(session), account_id=login.id if login else None)
    _apply(profile, form, fee_minor, price_minor)
    session.add(profile)
    session.commit()

    return _page(
        request, "admin/counsellor_form.html", account,
        profile=profile, form=_form_from(profile), errors={},
        created={"ref": profile.ref, "email": clean_email, "password": temporary_password},
        **_form_options(profile.weekly_schedule),
    )


# ---------------------------------------------------------------------------
# Editing
# ---------------------------------------------------------------------------


@router.get("/counsellors/{ref}", response_class=HTMLResponse)
def edit_counsellor_form(
    request: Request,
    ref: str,
    account: Account = Depends(require_admin),
    session: Session = Depends(db.get_session),
):
    profile = roster.profile_for(session, ref)
    if profile is None:
        return RedirectResponse("/admin", status_code=303)
    return _page(
        request, "admin/counsellor_form.html", account,
        profile=profile, form=_form_from(profile), errors={}, created=None,
        **_form_options(profile.weekly_schedule),
    )


@router.post("/counsellors/{ref}", response_class=HTMLResponse)
async def update_counsellor(
    request: Request,
    ref: str,
    account: Account = Depends(require_admin),
    session: Session = Depends(db.get_session),
):
    profile = roster.profile_for(session, ref)
    if profile is None:
        return RedirectResponse("/admin", status_code=303)

    data = await request.form()
    form = _counsellor_form_from_request(data)
    # The login email is handled separately below, so it is kept out of the
    # create-time duplicate check (which would reject the counsellor's own address).
    requested_email = normalise_email(form["email"])
    form["email"] = ""

    fee_minor = _to_minor(form["counsellor_fee"])
    price_minor = _to_minor(form["client_price"])
    errors = _validate(session, form, fee_minor, price_minor, existing=profile)

    login = profile.account
    email_changed = bool(login and requested_email and requested_email != login.email)
    adding_login = login is None and bool(requested_email)
    if email_changed or adding_login:
        if not is_valid_email(requested_email):
            errors["email"] = "That does not look like an email address."
        elif session.scalar(
            select(Account).where(
                Account.email == requested_email,
                Account.id != (login.id if login else 0),
            )
        ):
            errors["email"] = "An account with that email already exists."

    if errors:
        form["email"] = requested_email or (login.email if login else "")
        return _page(
            request, "admin/counsellor_form.html", account,
            profile=profile, form=form, errors=errors, created=None,
            status_code=400, **_form_options(form.get("weekly")),
        )

    _apply(profile, form, fee_minor, price_minor)
    if adding_login:
        # Same one-time-password hand-over as onboarding: shown once, not emailed.
        temporary_password = f"niya-{secrets.token_hex(4)}"
        new_login = Account(
            email=requested_email,
            password_hash=hash_password(temporary_password),
            full_name=profile.display_name[:120],
            timezone=profile.timezone,
            role="counsellor",
            email_verified=True,
        )
        session.add(new_login)
        session.flush()
        profile.account_id = new_login.id
        session.commit()
        return _page(
            request, "admin/counsellor_form.html", account,
            profile=profile, form=_form_from(profile), errors={},
            created={"ref": profile.ref, "email": requested_email, "password": temporary_password},
            **_form_options(profile.weekly_schedule),
        )
    if email_changed:
        old_email = login.email
        login.email = requested_email
        # Reminders already queued for the old address should reach the new one.
        from .models import Notification

        for note in session.scalars(
            select(Notification).where(
                Notification.recipient == old_email,
                Notification.channel == "email",
                Notification.status == "queued",
            )
        ).all():
            note.recipient = requested_email
    session.commit()
    return RedirectResponse(f"/admin/counsellors/{profile.ref}?saved=1", status_code=303)


@router.post("/counsellors/{ref}/delete")
def delete_counsellor(
    ref: str,
    account: Account = Depends(require_admin),
    session: Session = Depends(db.get_session),
):
    """Permanently remove a counsellor who is already off the roster.

    Two guards: they must have been taken off the roster first (so a stray
    click on a live counsellor cannot remove them), and they must have no
    upcoming booked session (deleting would strand a client who has paid).
    Past bookings and payments are kept; they carry the counsellor's name and
    fee as snapshots, so history and the money reports stay intact.
    """
    profile = roster.profile_for(session, ref)
    if profile is None:
        return RedirectResponse("/admin", status_code=303)
    if profile.active:
        return RedirectResponse(
            "/admin?error=Take+them+off+the+roster+before+deleting.", status_code=303
        )

    upcoming = session.scalar(
        select(func.count(Booking.id)).where(
            Booking.counsellor_id == profile.ref,
            Booking.status.in_(("held", "confirmed")),
            Booking.end_utc > utcnow().replace(tzinfo=None),
        )
    )
    if upcoming:
        return RedirectResponse(
            f"/admin?error={profile.display_name.replace(' ', '+')}+has+{upcoming}+upcoming"
            "+session(s).+Cancel+or+complete+them+first.",
            status_code=303,
        )

    login = profile.account
    name = profile.display_name
    session.delete(profile)
    # Remove the counsellor's own login too, but never an admin or client account.
    if login is not None and login.role == "counsellor":
        session.delete(login)
    session.commit()
    return RedirectResponse(
        f"/admin?notice={name.replace(' ', '+')}+was+deleted.", status_code=303
    )


@router.post("/counsellors/{ref}/toggle")
def toggle_counsellor(
    ref: str,
    account: Account = Depends(require_admin),
    session: Session = Depends(db.get_session),
):
    """Take a counsellor off the roster, or put them back.

    Deactivating removes them from matching immediately but leaves their
    existing bookings alone. Cancelling those is a decision for a person, not a
    side effect of a checkbox.
    """
    profile = roster.profile_for(session, ref)
    if profile is not None:
        profile.active = not profile.active
        session.commit()
    return RedirectResponse("/admin", status_code=303)


# ---------------------------------------------------------------------------
# Shared form handling
# ---------------------------------------------------------------------------


def _validate(
    session: Session,
    form: dict,
    fee_minor: Optional[int],
    price_minor: Optional[int],
    existing: Optional[CounsellorProfile],
) -> dict:
    errors = {}

    if not form["display_name"].strip():
        errors["display_name"] = "A name is required."

    email = normalise_email(form.get("email", ""))
    if email:
        if not is_valid_email(email):
            errors["email"] = "That does not look like an email address."
        elif session.scalar(select(Account).where(Account.email == email)):
            errors["email"] = "An account with that email already exists."

    if fee_minor is None or fee_minor <= 0:
        errors["counsellor_fee"] = "Enter what this counsellor is paid per session."
    if price_minor is None or price_minor <= 0:
        errors["client_price"] = "Enter what the client pays per session."

    # A price below the fee is a loss on every booking. Almost always a typo,
    # and expensive to discover from a payout report a month later.
    if fee_minor and price_minor and price_minor < fee_minor:
        errors["client_price"] = (
            "The client price is below what the counsellor is paid, "
            "so NIYA would lose money on every session."
        )

    if form["timezone_name"] not in known_zones():
        errors["timezone_name"] = "Choose a timezone from the list."

    weekly = form.get("weekly")
    if weekly is None:
        weekly = default_weekdays(
            _to_hour(form.get("working_hours_start", "9"), 9.0),
            _to_hour(form.get("working_hours_end", "18"), 18.0),
        )
        form["weekly"] = weekly
    schedule_error = validate_weekly(weekly)
    if schedule_error:
        errors["working_hours"] = schedule_error

    if not form["languages"]:
        errors["languages"] = "Pick at least one language."

    return errors


def _apply(
    profile: CounsellorProfile, form: dict, fee_minor: int, price_minor: int
) -> None:
    profile.display_name = form["display_name"].strip()[:120]
    profile.credentials = form["credentials"].strip()[:255]
    profile.counsellor_fee_minor = fee_minor
    profile.client_price_minor = price_minor
    profile.currency = settings.SESSION_CURRENCY

    profile.capabilities = join_values(form["capabilities"])
    profile.category_experience = json.dumps(
        {category: TICKED_EXPERIENCE for category in form["categories"] if category in CATEGORIES}
    )
    profile.years_experience = max(0.0, _to_number(form["years_experience"], 0.0))
    profile.languages = join_values(form["languages"]) or "english"
    profile.country_context = join_values(form["country_context"])
    profile.client_types = join_values(form["client_types"]) or "student,professional"

    profile.timezone = form["timezone_name"]
    weekly = form.get("weekly") or default_weekdays()
    start, end = envelope(weekly)
    profile.weekly_hours = dumps_weekly(weekly)
    profile.working_hours_start = start
    profile.working_hours_end = end
    profile.max_cases = int(max(1, _to_number(form["max_cases"], 20)))
    profile.max_complexity = (
        form["max_complexity"] if form["max_complexity"] in COMPLEXITIES else "high"
    )

    profile.clinically_qualified = form["clinically_qualified"]
    profile.crisis_trained = form["crisis_trained"]
    # Holding a risk-flagged case needs a qualified person, so this cannot be
    # granted on its own. Saying otherwise here would route a crisis to someone
    # who is not equipped for it.
    profile.escalation_capability = form["escalation_capability"] and form["clinically_qualified"]
    profile.notes = form["notes"].strip()


def _form_from(profile: CounsellorProfile) -> dict:
    weekly = profile.weekly_schedule
    start, end = envelope(weekly)
    return {
        "ref": profile.ref,
        "display_name": profile.display_name,
        "email": profile.account.email if profile.account else "",
        "credentials": profile.credentials,
        "counsellor_fee": f"{profile.counsellor_fee_minor / 100:.2f}",
        "client_price": f"{profile.client_price_minor / 100:.2f}",
        "timezone_name": profile.timezone,
        "working_hours_start": f"{start:g}",
        "working_hours_end": f"{end:g}",
        "weekly": weekly,
        "years_experience": f"{profile.years_experience:g}",
        "max_cases": str(profile.max_cases),
        "max_complexity": profile.max_complexity,
        "languages": profile.language_list,
        "country_context": profile.country_list,
        "client_types": profile.client_type_list,
        "capabilities": profile.capability_list,
        "categories": list(profile.experience_map.keys()),
        "notes": profile.notes,
        "clinically_qualified": profile.clinically_qualified,
        "crisis_trained": profile.crisis_trained,
        "escalation_capability": profile.escalation_capability,
    }
