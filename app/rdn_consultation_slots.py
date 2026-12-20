"""RDN consultation calendar: 3 windows/day from next week; paid slots are busy."""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, time, timedelta
from typing import Any, Iterable, Optional
from zoneinfo import ZoneInfo

KYIV = ZoneInfo("Europe/Kyiv")
SLOT_DAYS = 14
BUSY_RATIO = 0.20
# Three consultation windows per Kyiv calendar day.
WINDOWS: tuple[time, ...] = (time(10, 0), time(14, 0), time(18, 0))
_SLOT_LABEL = re.compile(
    r"^(\d{1,2})\.(\d{1,2})\.(\d{4})(?:[,\s]+(\d{1,2}):(\d{2}))?"
)
_SLOT_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[T\s](\d{2}):(\d{2}))?")


def _kyiv_now(now: Optional[datetime] = None) -> datetime:
    if now is None:
        return datetime.now(KYIV)
    if now.tzinfo is None:
        return now.replace(tzinfo=KYIV)
    return now.astimezone(KYIV)


def next_week_monday(today: date) -> date:
    """First Monday strictly after the current ISO week (book from next week only)."""
    # weekday(): Mon=0 … Sun=6 → days until next Monday is always 7 - weekday.
    return today + timedelta(days=7 - today.weekday())


def slot_id_for(day: date, window: time) -> str:
    return f"{day.isoformat()}T{window.strftime('%H:%M')}"


def normalize_slot_id(value: Optional[str]) -> Optional[str]:
    """Turn ``2026-12-21T18:00`` or ``21.12.2026, 18:00`` into a slot id."""
    text = (value or "").strip()
    if not text:
        return None
    match = _SLOT_ISO.match(text)
    if match and match.group(4) is not None:
        try:
            day = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
            window = time(int(match.group(4)), int(match.group(5)))
        except ValueError:
            return None
        return slot_id_for(day, window)
    match = _SLOT_LABEL.match(text)
    if match and match.group(4) is not None:
        try:
            day = date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
            window = time(int(match.group(4)), int(match.group(5)))
        except ValueError:
            return None
        return slot_id_for(day, window)
    return None


def occupied_slot_ids(
    bookings: Iterable[tuple[Optional[str], Optional[str], Optional[str]]],
) -> set[str]:
    """Slot ids taken by SUCCESS consultations. Each row is (status, slot_id, slot_label)."""
    occupied: set[str] = set()
    for status, slot_id, slot_label in bookings:
        if str(status or "").strip().upper() != "SUCCESS":
            continue
        sid = normalize_slot_id(slot_id) or normalize_slot_id(slot_label)
        if sid:
            occupied.add(sid)
    return occupied


def slot_label_uk(slot_id: str) -> str:
    """Human label in Ukrainian-style ``21.09.2026, 14:00``."""
    try:
        day_s, hm = slot_id.split("T", 1)
        y, m, d = day_s.split("-")
        return f"{d}.{m}.{y}, {hm}"
    except ValueError:
        return slot_id


def _schedule_closed(day: date, book_from: date) -> bool:
    """No bookings before next week, or on Saturday and Sunday."""
    if day.weekday() >= 5:
        return True
    return day < book_from


def _busy_ids(candidate_ids: list[str]) -> set[str]:
    """Stable ~20% busy set (hash order, not random per request)."""
    if not candidate_ids:
        return set()
    n_busy = int(round(len(candidate_ids) * BUSY_RATIO))
    ranked = sorted(
        candidate_ids,
        key=lambda sid: hashlib.sha256(sid.encode("utf-8")).hexdigest(),
    )
    return set(ranked[:n_busy])


def list_consultation_days(
    now: Optional[datetime] = None,
    occupied_ids: Optional[Iterable[str]] = None,
) -> list[dict[str, Any]]:
    """``SLOT_DAYS`` starting next Monday only (current week omitted); weekends closed."""
    now_k = _kyiv_now(now)
    today = now_k.date()
    book_from = next_week_monday(today)
    occupied = {sid for sid in (occupied_ids or ()) if sid}
    future_ids: list[str] = []
    skeleton: list[dict[str, Any]] = []
    for offset in range(SLOT_DAYS):
        day = book_from + timedelta(days=offset)
        closed = _schedule_closed(day, book_from)
        windows: list[dict[str, Any]] = []
        for window in WINDOWS:
            start = datetime.combine(day, window, tzinfo=KYIV)
            sid = slot_id_for(day, window)
            past = start <= now_k
            windows.append(
                {
                    "id": sid,
                    "start": start.isoformat(),
                    "label": window.strftime("%H:%M"),
                    "past": past,
                    "closed": closed,
                }
            )
            if not past and not closed:
                future_ids.append(sid)
        skeleton.append({"date": day.isoformat(), "windows": windows})

    busy = _busy_ids(future_ids)
    days: list[dict[str, Any]] = []
    for row in skeleton:
        windows_out: list[dict[str, Any]] = []
        for w in row["windows"]:
            is_busy = (not w["past"]) and (not w["closed"]) and (
                w["id"] in busy or w["id"] in occupied
            )
            available = (not w["past"]) and (not w["closed"]) and (not is_busy)
            windows_out.append(
                {
                    "id": w["id"],
                    "start": w["start"],
                    "label": w["label"],
                    "busy": is_busy,
                    "past": w["past"],
                    "available": available,
                }
            )
        days.append(
            {
                "date": row["date"],
                "windows": windows_out,
                "hasAvailable": any(w["available"] for w in windows_out),
            }
        )
    return days


def find_slot(
    slot_id: str,
    now: Optional[datetime] = None,
    occupied_ids: Optional[Iterable[str]] = None,
) -> Optional[dict[str, Any]]:
    sid = (slot_id or "").strip()
    if not sid:
        return None
    for day in list_consultation_days(now, occupied_ids=occupied_ids):
        for window in day["windows"]:
            if window["id"] == sid:
                return window
    return None


def require_available_slot(
    slot_id: Optional[str],
    now: Optional[datetime] = None,
    occupied_ids: Optional[Iterable[str]] = None,
) -> dict[str, Any]:
    """Return the window dict or raise ValueError."""
    found = find_slot(slot_id or "", now, occupied_ids=occupied_ids)
    if found is None:
        raise ValueError("Unknown or expired consultation slot")
    if not found.get("available"):
        raise ValueError("Consultation slot is not available")
    return found
