"""Tonight's dinner: one line on the Today screen (Settings > Dinner).

Where the answer comes from, first that has one:
  1. typed on the frame (tap the dinner line) or planned in Settings > Dinner, one entry per day;
  2. a calendar event that day titled "Dinner: Tacos" (also "Dinner - Tacos", "Supper: ..."), so a meal
     plan kept on the family calendar shows up by itself.
Anyone at the frame can set tonight's dinner, like adding to the grocery list. Clearing it goes back to the calendar.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

SCHEMA = """
CREATE TABLE IF NOT EXISTS dinner (
    day   TEXT PRIMARY KEY,          -- YYYY-MM-DD, local date
    title TEXT NOT NULL,
    by    TEXT NOT NULL DEFAULT '',  -- 'frame', or the parent who planned it in Settings
    at    TEXT NOT NULL
);
"""
MAX_LEN = 60
PLAN_DAYS = 14
EVENT_RE = re.compile(r"^\s*(?:dinner|supper)\s*[:\-–—]\s*(.+?)\s*$", re.I)


def ensure(db) -> None:
    with db.connect() as c:
        c.executescript(SCHEMA)


def clean(title: str) -> str:
    return re.sub(r"\s+", " ", str(title or "")).strip()[:MAX_LEN]


def planned(db, start: date, days: int) -> dict[str, dict]:
    ensure(db)
    end = start + timedelta(days=days)
    with db.connect() as c:
        rows = c.execute("SELECT day, title, by, at FROM dinner WHERE day >= ? AND day < ?",
                         (start.isoformat(), end.isoformat())).fetchall()
    return {r["day"]: dict(r) for r in rows}


def set_day(db, day: date, title: str, by: str, now: datetime) -> Optional[str]:
    """Save (or, with an empty title, clear) one day's dinner. Returns what's saved."""
    ensure(db)
    title = clean(title)
    with db.connect() as c:
        if title:
            c.execute("INSERT INTO dinner(day, title, by, at) VALUES (?,?,?,?) "
                      "ON CONFLICT(day) DO UPDATE SET title=excluded.title, by=excluded.by, at=excluded.at",
                      (day.isoformat(), title, by, now.replace(tzinfo=None).isoformat(timespec="seconds")))
        else:
            c.execute("DELETE FROM dinner WHERE day = ?", (day.isoformat(),))
    return title or None


def from_events(events: list[dict]) -> Optional[str]:
    for e in events or []:
        m = EVENT_RE.match(e.get("title") or "")
        if m:
            return clean(m.group(1))
    return None


def for_day(services, d: date, events: Optional[list] = None) -> Optional[dict]:
    row = planned(services.db, d, 1).get(d.isoformat())
    if row:
        return {"title": row["title"], "source": "frame" if row["by"] == "frame" else "plan"}
    if events is None:
        events = [e for e in services.calendar.events_between(d, d + timedelta(days=1)) if e["day"] == d.isoformat()]
    t = from_events(events)
    return {"title": t, "source": "calendar"} if t else None


def frame_view(services, today: date, todays_events: list[dict]) -> dict:
    tonight = for_day(services, today, todays_events)
    tomorrow = for_day(services, today + timedelta(days=1))
    return {"tonight": tonight["title"] if tonight else "", "source": tonight["source"] if tonight else "",
            "tomorrow": tomorrow["title"] if tomorrow else "", "recent": recent(services.db, today)}


def recent(db, today: date, n: int = 10) -> list[str]:
    """Meals typed in the last few months, most-used first: one tap on the frame to pick one again."""
    ensure(db)
    since = (today - timedelta(days=120)).isoformat()
    with db.connect() as c:
        rows = c.execute("SELECT title, COUNT(*) AS n, MAX(day) AS last FROM dinner WHERE day >= ? "
                         "GROUP BY lower(title) ORDER BY n DESC, last DESC LIMIT ?", (since, n)).fetchall()
    return [r["title"] for r in rows]


class DinnerBody(BaseModel):
    title: str = ""
    day: Optional[str] = None


def _day(s, day: Optional[str]) -> date:
    today = s.now().date()
    if not day:
        return today
    try:
        d = date.fromisoformat(day)
    except ValueError:
        raise HTTPException(400, "That isn't a date.")
    if not (today - timedelta(days=1) <= d <= today + timedelta(days=PLAN_DAYS)):
        raise HTTPException(400, f"Plan up to {PLAN_DAYS} days ahead.")
    return d


def make_routers(require_admin, svc) -> list[APIRouter]:
    frame = APIRouter(prefix="/api/dinner")

    @frame.post("")
    def set_from_frame(body: DinnerBody, s=Depends(svc)):
        d = _day(s, body.day)
        saved = set_day(s.db, d, body.title, "frame", s.now())
        from .main import _payload_cache
        _payload_cache["at"] = 0.0
        return {"day": d.isoformat(), "title": saved or ""}

    admin = APIRouter(prefix="/api/admin/dinner", dependencies=[Depends(require_admin)])

    def week(s) -> dict:
        today = s.now().date()
        plan = planned(s.db, today, PLAN_DAYS)
        by_day: dict[str, list] = {}
        for e in s.calendar.events_between(today, today + timedelta(days=PLAN_DAYS)):
            by_day.setdefault(e["day"], []).append(e)
        days = []
        for i in range(PLAN_DAYS):
            d = today + timedelta(days=i)
            row = plan.get(d.isoformat())
            days.append({"date": d.isoformat(), "label": ("Tonight" if i == 0 else "Tomorrow" if i == 1 else
                                                          f"{d.strftime('%A')}, {d.strftime('%b')} {d.day}"),
                         "title": row["title"] if row else "", "by": row["by"] if row else "",
                         "calendar": from_events(by_day.get(d.isoformat(), [])) or ""})
        return {"days": days, "recent": recent(s.db, today)}

    @admin.get("")
    def get(s=Depends(svc)):
        return week(s)

    @admin.put("")
    def put(body: dict, who: str = Depends(require_admin), s=Depends(svc)):
        today = s.now().date()
        for row in body.get("days") or []:
            d = _day(s, row.get("date"))
            cur = planned(s.db, d, 1).get(d.isoformat())
            title = clean(row.get("title"))
            if (cur["title"] if cur else "") != title:
                set_day(s.db, d, title, who or "settings", s.now())
        from .main import _payload_cache
        _payload_cache["at"] = 0.0
        return week(s)

    return [frame, admin]
