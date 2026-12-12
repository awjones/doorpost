"""Countdowns: "14 days to Christmas" on the Today screen (Settings > Countdowns).

What counts: the days Special days already knows (family birthdays, chosen holidays, starred events, the church
year's big days) plus the family's own countdowns from Settings, each with a title and a date. The list looks
`days_ahead` days out (default 60) and shows the nearest few. The weekly Sunday picture and church seasons never count.

Saved in the settings store as `countdowns: {"days_ahead": 60, "items": [{"title", "date"}]}`.
A countdown whose date has passed simply stops showing; Settings lists it as past.
"""
from __future__ import annotations

import threading
import time
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from .config import read_store, write_store

DEFAULT_DAYS = 60
MAX_ITEMS = 40
SHOW = 6
SKIP_KINDS = ("sunday", "season")

_cache: dict = {"key": None, "at": 0.0, "data": None}
_lock = threading.Lock()


def config(store: dict) -> dict:
    c = store.get("countdowns") or {}
    try:
        days = max(7, min(366, int(c.get("days_ahead", DEFAULT_DAYS))))
    except (TypeError, ValueError):
        days = DEFAULT_DAYS
    items = []
    for it in c.get("items") or []:
        title = str((it or {}).get("title") or "").strip()[:60]
        try:
            d = date.fromisoformat(str(it.get("date") or ""))
        except ValueError:
            continue
        if title:
            items.append({"title": title, "date": d.isoformat()})
    return {"days_ahead": days, "items": items}


def phrase(n: int) -> str:
    return "Today!" if n == 0 else "Tomorrow" if n == 1 else f"{n} days"


def _row(title: str, d: date, today: date, kind: str, icon: str = "") -> dict:
    n = (d - today).days
    return {"title": title, "date": d.isoformat(), "days": n, "label": phrase(n), "kind": kind, "icon": icon,
            "when": f"{d.strftime('%a')}, {d.strftime('%b')} {d.day}"}


def build(services, today: date) -> list[dict]:
    """Every countdown from today through `days_ahead`, nearest first (custom ones and special days, once each)."""
    cfg = config(read_store(services.settings.demo))
    end = today + timedelta(days=cfg["days_ahead"])
    out: list[dict] = []
    seen: set = set()
    for it in cfg["items"]:
        d = date.fromisoformat(it["date"])
        if today <= d <= end:
            out.append(_row(it["title"], d, today, "custom", "star"))
            seen.add((it["title"].lower(), d))
    sp = services.special
    if getattr(sp, "countdown_days", -1) >= 0:
        by_day: dict[str, list] = {}
        for e in services.calendar.events_between(today, end + timedelta(days=1)):
            by_day.setdefault(e["day"], []).append(e)
        d = today
        while d <= end:
            special, _ = sp.for_day(d, by_day.get(d.isoformat(), []), today)
            if special and special.get("span", [0])[0] == 0 and special.get("kind") not in SKIP_KINDS \
                    and not special.get("solemn") and (special["title"].lower(), d) not in seen:
                kind = "birthday" if special.get("kind") == "birthday" else special.get("kind") or "special"
                out.append(_row(special["title"], d, today, kind, special.get("icon") or ("cake" if kind == "birthday" else "star")))
                seen.add((special["title"].lower(), d))
            d += timedelta(days=1)
    out.sort(key=lambda r: (r["days"], r["title"]))
    return out


def frame_view(services, today: date, max_age: float = 600.0) -> list[dict]:
    """The nearest few, for the Today panel. Looking 60 days ahead is real work on a Pi, so it's kept 10 minutes."""
    key = (id(services), today.isoformat(), getattr(services.calendar, "version", None))
    with _lock:
        if _cache["key"] == key and time.time() - _cache["at"] < max_age:
            return _cache["data"]
    data = build(services, today)[:SHOW]
    with _lock:
        _cache.update(key=key, at=time.time(), data=data)
    return data


def forget() -> None:
    with _lock:
        _cache["key"] = None


def make_router(require_admin, svc) -> APIRouter:
    r = APIRouter(prefix="/api/admin/countdowns", dependencies=[Depends(require_admin)])

    def view(s) -> dict:
        cfg = config(read_store(s.settings.demo))
        today = s.now().date()
        return {**cfg, "preview": build(s, today)[:12], "today": today.isoformat()}

    @r.get("")
    def get(s=Depends(svc)):
        return view(s)

    @r.put("")
    def put(body: dict, s=Depends(svc)):
        demo = s.settings.demo
        store = read_store(demo)
        cur = config(store)
        if "days_ahead" in body:
            try:
                cur["days_ahead"] = max(7, min(366, int(body["days_ahead"])))
            except (TypeError, ValueError):
                raise HTTPException(400, "How far ahead: enter a number of days.")
        if "items" in body:
            items = []
            for it in body["items"] or []:
                title = str((it or {}).get("title") or "").strip()[:60]
                when = str((it or {}).get("date") or "").strip()
                if not title and not when:
                    continue
                if not title:
                    raise HTTPException(400, "Each countdown needs a name.")
                try:
                    date.fromisoformat(when)
                except ValueError:
                    raise HTTPException(400, f"“{title}” needs a date.")
                items.append({"title": title, "date": when})
            if len(items) > MAX_ITEMS:
                raise HTTPException(400, f"Up to {MAX_ITEMS} countdowns.")
            cur["items"] = sorted(items, key=lambda x: x["date"])
        store["countdowns"] = cur
        write_store(store, demo)
        forget()
        from .main import _payload_cache
        _payload_cache["at"] = 0.0
        return view(s)

    return r
