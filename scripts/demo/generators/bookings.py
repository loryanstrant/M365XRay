"""Demo rows for ``bookings_businesses`` and ``bookings_staff`` (collector ``bookings.businesses``).

Markers: every demo calendar's ``id`` starts with ``demo-`` (a real Bookings
id is the calendar's SMTP address, which never does) and ends in the reserved
``.example`` domain; staff rows are matched on that ``business_id``. Staff are
demo people from :mod:`scripts.demo.tenant`, so their ``user_id`` links to the
same Demo User on every page.

The set is chosen to exercise the page: calendars named after the
organisation and not, published and not, busy, quiet, dormant, one with no
appointments at all, and one whose appointments couldn't be read.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement

from scripts.demo.registry import DemoContext, DemoGenerator, demo_generator
from scripts.demo.tenant import DemoPerson
from shared.bookings_models import BookingBusiness, BookingStaffMember

#: (slug, display name, business type, published, staff, appointments a week,
#:  days since the last appointment, or None for none in the window / -1 for unread)
CALENDARS: list[tuple[str, str, str, bool, int, float, int | None]] = [
    ("it-help-desk", "Contoso IT help desk", "Information technology", True, 6, 22.0, 0),
    ("recruitment", "Contoso recruitment interviews", "Recruitment", True, 5, 9.5, 1),
    ("finance-clinic", "Finance drop-in clinic", "Financial services", True, 3, 4.0, 2),
    ("onboarding", "New starter onboarding", "Training", True, 4, 3.0, 6),
    ("wellbeing", "Wellbeing check-ins", "Health and wellbeing", True, 2, 1.0, 13),
    ("customer-demos", "Contoso product demonstrations", "Sales", True, 7, 0.4, 48),
    ("legal-advice", "Legal advice appointments", "Legal", False, 2, 0.0, 214),
    ("lab-tours", "Research lab tours", "Research", False, 1, 0.0, None),
    ("expo-2025", "Expo 2025 meeting room", "Events", True, 3, 0.0, -1),
]
ROLES = ["administrator", "scheduler", "teamMember", "teamMember", "viewer", "guest"]


def business_id(slug: str, domain: str) -> str:
    return f"demo-bookings-{slug}@{domain}"


def _seen_at(ctx: DemoContext) -> datetime:
    return ctx.now.replace(hour=2, minute=4, second=0, microsecond=0) - timedelta(days=3)


def _staff_for(rng: random.Random, people: list[DemoPerson], n: int) -> list[DemoPerson]:
    return rng.sample(people, k=min(n, len(people)))


def build(ctx: DemoContext) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Both tables' rows, from one random stream so staff counts always agree."""
    rng = random.Random(f"{ctx.seed}:bookings")
    seen = _seen_at(ctx)
    people = [p for p in ctx.tenant.people if p.number > 1]
    businesses: list[dict[str, Any]] = []
    staff_rows: list[dict[str, Any]] = []
    for n, (slug, name, kind, published, staff_n, per_week, last_days) in enumerate(CALENDARS, 1):
        bid = business_id(slug, ctx.tenant.domain)
        created = seen - timedelta(days=90 + rng.randint(30, 900))
        members = _staff_for(rng, people, staff_n)
        roles = [ROLES[0]] + [rng.choice(ROLES[1:]) for _ in members[1:]]
        for i, (person, role) in enumerate(zip(members, roles), 1):
            staff_rows.append({
                "business_id": bid,
                "id": f"demo-staff-{n:02d}-{i:02d}",
                "display_name": person.display_name,
                "email_address": person.mail,
                "user_id": person.object_id,
                "role": role,
                "membership_status": "pendingAcceptance" if i == len(members) and n % 4 == 0
                else "active",
                "availability_is_affected_by_personal_calendar": rng.random() < 0.7,
                "use_business_hours": rng.random() < 0.8,
                "is_email_notification_enabled": True,
                "time_zone": "Australia/Sydney",
                "created_date_time": created + timedelta(days=i),
                "last_updated_date_time": created + timedelta(days=30 + i),
                "raw_json": {"demo": True},
                "updated_at": seen,
            })

        appts: dict[str, Any]
        if last_days == -1:  # calendarView couldn't be read for this one
            appts = {k: None for k in (
                "appointment_window_days", "appointments_past_30_days",
                "appointments_past_90_days", "appointments_in_window", "appointments_upcoming",
                "last_appointment_at", "next_appointment_at", "appointments_counted_at")}
        else:
            past_90 = round(per_week * 90 / 7 * rng.uniform(0.85, 1.15))
            past_30 = round(per_week * 30 / 7 * rng.uniform(0.85, 1.15))
            if last_days is None:
                past_30 = past_90 = 0
                in_window = 0
            elif last_days > 90:
                past_30 = past_90 = 0
                in_window = rng.randint(3, 25)
            else:
                in_window = past_90 + round(per_week * 275 / 7 * rng.uniform(0.6, 1.2)) + 1
            upcoming = round(per_week * 90 / 7 * rng.uniform(0.7, 1.3))
            appts = {
                "appointment_window_days": 365,
                "appointments_past_30_days": min(past_30, past_90),
                "appointments_past_90_days": past_90,
                "appointments_in_window": in_window,
                "appointments_upcoming": upcoming,
                "last_appointment_at": (seen - timedelta(days=last_days, hours=rng.randint(1, 8)))
                if last_days is not None else None,
                "next_appointment_at": (seen + timedelta(days=rng.randint(0, 6), hours=9))
                if upcoming else None,
                "appointments_counted_at": seen,
            }
        businesses.append({
            "id": bid,
            "display_name": name,
            "email": bid.removeprefix("demo-"),
            "mailbox_user_id": None,
            "business_type": kind,
            "phone": f"+61 2 5550 {1000 + n}",
            "web_site_url": f"https://{ctx.tenant.domain}/bookings/{slug}",
            "public_url": f"https://outlook.office.example/book/{slug}@{ctx.tenant.domain}/"
            if published else None,
            "is_published": published,
            "default_currency_iso": "AUD",
            "language_tag": "en-AU",
            "created_date_time": created,
            "last_updated_date_time": created + timedelta(days=rng.randint(10, 80)),
            "staff_count": len(members),
            "administrator_count": sum(1 for r in roles if r == "administrator"),
            **appts,
            "raw_json": {"demo": True, "id": bid, "displayName": name},
            "updated_at": seen,
        })
    return businesses, staff_rows


@demo_generator("bookings_businesses", order=80)
class BookingBusinessesDemo(DemoGenerator):
    model = BookingBusiness

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return build(ctx)[0]

    def demo_rows(self) -> ColumnElement[bool]:
        return BookingBusiness.id.startswith("demo-")


@demo_generator("bookings_staff", order=81)
class BookingStaffDemo(DemoGenerator):
    model = BookingStaffMember

    def generate(self, rng: random.Random, ctx: DemoContext) -> list[dict[str, Any]]:
        return build(ctx)[1]

    def demo_rows(self) -> ColumnElement[bool]:
        return BookingStaffMember.business_id.startswith("demo-")
