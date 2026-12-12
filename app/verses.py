"""Memory verses: one shared list, each person on their own review schedule (Settings > Memory verses).

"Shared content, per-person state." The family keeps one list of verses (and, if they like, catechism questions
with their answers) in the order they want to learn them. Each person learns one new item at a time: it's
introduced when they have nothing new in progress, and after that each review they get right pushes the next one
further out (1, 2, 4, 8, 16, 32, then every 60 days). "Not yet" brings it back tomorrow. That's a simple Leitner
schedule: little each day, and the old ones don't fade.

Saved in the settings store as `verses: {"items": [{"id", "kind": "verse"|"qa", "ref", "text", "question"}],
"people": [slug, ...]}` (no `verses` key yet: the starter list in app/bible_data/memory.json, everyone in the
family). Progress lives in the database (`verse_progress`), so editing the list never loses anyone's place.
"""
from __future__ import annotations

import json
import re
import secrets
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .config import read_store, write_store

STARTER = Path(__file__).resolve().parent / "bible_data" / "memory.json"
INTERVALS = [0, 1, 2, 4, 8, 16, 32, 60]     # days until the next review, by box (box 0 = new)
LEARNING = 2                                  # boxes 1-2: still being learned; a new one waits until these move on
KNOWN = 4                                     # box 4 and up: known (shown with a star)
MAX_ITEMS = 200
SCHEMA = """
CREATE TABLE IF NOT EXISTS verse_progress (
    person  TEXT NOT NULL,            -- the person's slug (app/portraits.py)
    item    TEXT NOT NULL,            -- the item's id in the list
    box     INTEGER NOT NULL DEFAULT 0,
    due     TEXT NOT NULL,            -- YYYY-MM-DD
    last    TEXT,                     -- the day it was last practiced
    reps    INTEGER NOT NULL DEFAULT 0,
    misses  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (person, item)
);
"""


def ensure(db) -> None:
    with db.connect() as c:
        c.executescript(SCHEMA)


def _id(ref: str, text: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (ref or text or "item").lower()).strip("-")[:40]
    return base or "item-" + secrets.token_hex(3)


def starter() -> list[dict]:
    try:
        items = json.loads(STARTER.read_text(encoding="utf-8")).get("items", [])
    except (OSError, ValueError):
        items = []
    return [{"id": _id(i["ref"], i["text"]), "kind": "verse", "ref": i["ref"], "text": i["text"], "question": ""} for i in items]


def clean_items(raw: list) -> list[dict]:
    out, seen = [], set()
    for it in raw or []:
        it = it or {}
        kind = "qa" if it.get("kind") == "qa" else "verse"
        ref = re.sub(r"\s+", " ", str(it.get("ref") or "")).strip()[:60]
        text = re.sub(r"\s+", " ", str(it.get("text") or "")).strip()[:600]
        question = re.sub(r"\s+", " ", str(it.get("question") or "")).strip()[:200]
        if not text:
            continue
        if kind == "qa" and not question:
            raise ValueError("A catechism item needs its question.")
        if kind == "verse" and not ref:
            raise ValueError(f"“{text[:30]}…” needs its reference, like John 3:16.")
        iid = str(it.get("id") or "").strip()[:60] or _id(ref or question, text)
        while iid in seen:
            iid = iid + "-" + secrets.token_hex(2)
        seen.add(iid)
        out.append({"id": iid, "kind": kind, "ref": ref, "text": text, "question": question})
    if len(out) > MAX_ITEMS:
        raise ValueError(f"Up to {MAX_ITEMS} items.")
    return out


def people(settings) -> list[dict]:
    from .portraits import people_of
    return people_of(settings)


def config(store: dict, settings) -> dict:
    c = store.get("verses")
    everyone = [p["slug"] for p in people(settings)]
    if not c:
        return {"items": starter(), "people": everyone, "starter": True}
    chosen = [p for p in (c.get("people") or everyone) if p in everyone]
    return {"items": c.get("items") or [], "people": chosen, "starter": False}


# ---------------- the schedule ----------------

def _rows(db, person: Optional[str] = None) -> dict:
    ensure(db)
    with db.connect() as c:
        q = "SELECT * FROM verse_progress" + (" WHERE person = ?" if person else "")
        rows = c.execute(q, (person,) if person else ()).fetchall()
    out: dict = {}
    for r in rows:
        out.setdefault(r["person"], {})[r["item"]] = dict(r)
    return out


def queue(items: list[dict], mine: dict, today: date) -> list[dict]:
    """What one person practices today: reviews that are due (oldest first), then one new item if nothing is still new to them."""
    t = today.isoformat()
    order = {it["id"]: i for i, it in enumerate(items)}
    due = [it for it in items if it["id"] in mine and mine[it["id"]]["due"] <= t]
    due.sort(key=lambda it: (mine[it["id"]]["due"], order[it["id"]]))
    learning = [it for it in items if it["id"] in mine and mine[it["id"]]["box"] <= LEARNING]
    out = [dict(it, box=mine[it["id"]]["box"], new=False) for it in due]
    if not learning:
        nxt = next((it for it in items if it["id"] not in mine), None)
        if nxt:
            out.append(dict(nxt, box=0, new=True))
    return out


def grade(db, person: str, item: str, got: bool, today: date) -> dict:
    ensure(db)
    with db.connect() as c:
        r = c.execute("SELECT box, reps, misses, last FROM verse_progress WHERE person = ? AND item = ?", (person, item)).fetchone()
        box, reps, misses = (r["box"], r["reps"], r["misses"]) if r else (0, 0, 0)
        if got:
            box = min(box + 1, len(INTERVALS) - 1)
            due = today + timedelta(days=INTERVALS[box])
        else:
            box = 0 if box <= 1 else 1
            misses += 1
            due = today + timedelta(days=1)
        c.execute("INSERT INTO verse_progress(person, item, box, due, last, reps, misses) VALUES (?,?,?,?,?,?,?) "
                  "ON CONFLICT(person, item) DO UPDATE SET box=excluded.box, due=excluded.due, last=excluded.last, "
                  "reps=excluded.reps, misses=excluded.misses",
                  (person, item, box, due.isoformat(), today.isoformat(), reps + 1, misses))
    return {"box": box, "due": due.isoformat(), "known": box >= KNOWN}


def forget(db, person: Optional[str] = None) -> None:
    ensure(db)
    with db.connect() as c:
        if person:
            c.execute("DELETE FROM verse_progress WHERE person = ?", (person,))
        else:
            c.execute("DELETE FROM verse_progress")


def frame_view(services, today: date) -> Optional[dict]:
    s = services.settings
    cfg = config(read_store(s.demo), s)
    items = cfg["items"]
    if not items:
        return None
    progress = _rows(services.db)
    ids = {it["id"] for it in items}
    by_slug = {p["slug"]: p for p in people(s)}
    kids = {k.id: k for k in s.kids}
    t = today.isoformat()
    who = []
    family_pick = None
    for slug in cfg["people"]:
        p = by_slug.get(slug)
        if not p:
            continue
        mine = {k: v for k, v in progress.get(slug, {}).items() if k in ids}
        q = queue(items, mine, today)
        k = kids.get(p.get("kid"))
        learning = next((it for it in q if it.get("new")), None) or next(
            (it for it in items if it["id"] in mine and mine[it["id"]]["box"] <= LEARNING), None)
        if learning and (family_pick is None or items.index(_strip(learning, items)) < items.index(family_pick)):
            family_pick = _strip(learning, items)
        who.append({"slug": slug, "name": p["name"], "initial": (k.initial if k else p["name"][:1]).upper(),
                    "color": k.color if k else "#16324F", "photo": services.portrait_url(p),
                    "due": len(q), "done_today": not q and any(v.get("last") == t for v in mine.values()),
                    "practiced_today": sum(1 for v in mine.values() if v.get("last") == t),
                    "known": sum(1 for v in mine.values() if v["box"] >= KNOWN), "started": len(mine)})
    family_pick = family_pick or items[0]
    return {"count": len(items), "verse": _card(family_pick), "people": who}


def _strip(it: dict, items: list[dict]) -> dict:
    return next(x for x in items if x["id"] == it["id"])


def _card(it: dict) -> dict:
    return {"id": it["id"], "kind": it["kind"], "ref": it["ref"], "text": it["text"], "question": it.get("question", "")}


def cards_for(services, slug: str, today: date) -> list[dict]:
    s = services.settings
    cfg = config(read_store(s.demo), s)
    if slug not in cfg["people"]:
        raise KeyError(slug)
    items = cfg["items"]
    ids = {it["id"] for it in items}
    mine = {k: v for k, v in _rows(services.db, slug).get(slug, {}).items() if k in ids}
    return [dict(_card(it), box=it["box"], new=it["new"]) for it in queue(items, mine, today)]


# ---------------- routes ----------------

class GradeBody(BaseModel):
    got: bool


def make_routers(require_admin, svc) -> list[APIRouter]:
    frame = APIRouter(prefix="/api/verses")

    @frame.get("/{slug}")
    def today_cards(slug: str, s=Depends(svc)):
        try:
            return {"cards": cards_for(s, slug, s.now().date())}
        except KeyError:
            raise HTTPException(404, "Not on the memory verse list.")

    @frame.post("/{slug}/{item}")
    def mark(slug: str, item: str, body: GradeBody, s=Depends(svc)):
        today = s.now().date()
        try:
            cards = cards_for(s, slug, today)
        except KeyError:
            raise HTTPException(404, "Not on the memory verse list.")
        if not any(c["id"] == item for c in cards):
            raise HTTPException(409, "That one isn't up today.")
        out = grade(s.db, slug, item, body.got, today)
        from .main import _payload_cache
        _payload_cache["at"] = 0.0
        return dict(out, cards=cards_for(s, slug, today))

    admin = APIRouter(prefix="/api/admin/verses", dependencies=[Depends(require_admin)])

    def view(s) -> dict:
        st = s.settings
        cfg = config(read_store(st.demo), st)
        progress = _rows(s.db)
        today = s.now().date()
        ids = [it["id"] for it in cfg["items"]]
        everyone = []
        for p in people(st):
            mine = {k: v for k, v in progress.get(p["slug"], {}).items() if k in ids}
            everyone.append({"slug": p["slug"], "name": p["name"], "on": p["slug"] in cfg["people"],
                             "known": sum(1 for v in mine.values() if v["box"] >= KNOWN), "started": len(mine),
                             "due": len(queue(cfg["items"], mine, today)) if p["slug"] in cfg["people"] else 0,
                             "items": {k: {"box": v["box"], "due": v["due"]} for k, v in mine.items()}})
        bsb = _bsb_on_hand()
        return {**cfg, "everyone": everyone, "known_box": KNOWN, "bsb_refs": sorted(bsb)}

    @admin.get("")
    def get(s=Depends(svc)):
        return view(s)

    @admin.put("")
    def put(body: dict, s=Depends(svc)):
        demo = s.settings.demo
        store = read_store(demo)
        cur = config(store, s.settings)
        try:
            items = clean_items(body["items"]) if "items" in body else cur["items"]
        except ValueError as e:
            raise HTTPException(400, str(e))
        everyone = {p["slug"] for p in people(s.settings)}
        chosen = [p for p in body.get("people", cur["people"]) if p in everyone]
        store["verses"] = {"items": items, "people": chosen}
        write_store(store, demo)
        from .main import _payload_cache
        _payload_cache["at"] = 0.0
        return view(s)

    @admin.post("/start-over/{slug}")
    def start_over(slug: str, s=Depends(svc)):
        forget(s.db, slug)
        from .main import _payload_cache
        _payload_cache["at"] = 0.0
        return view(s)

    @admin.get("/lookup")
    def lookup(ref: str, s=Depends(svc)):
        """The BSB text for a reference, when Doorpost has it on hand (the built-in verses and the starter list)."""
        text = _bsb_on_hand().get(_norm_ref(ref))
        if not text:
            raise HTTPException(404, "Doorpost doesn’t have that verse built in. Paste the words yourself.")
        return {"ref": ref, "text": text}

    return [frame, admin]


def _norm_ref(ref: str) -> str:
    return re.sub(r"\s+", " ", (ref or "").replace("–", "-").replace("—", "-")).strip().lower()


def _bsb_on_hand() -> dict:
    """Single verses from app/bible_data/bsb.json plus the starter list's passages, by lowercase reference."""
    out = {}
    try:
        from .bible import BSB_FILE
        for k, v in (json.loads(Path(BSB_FILE).read_text(encoding="utf-8")).get("verses") or {}).items():
            out[_norm_ref(k)] = v
    except (OSError, ValueError, ImportError):
        pass
    for it in starter():
        out[_norm_ref(it["ref"])] = it["text"]
    return out
