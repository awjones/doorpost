"""Countdowns, tonight's dinner, the drawing board and memory verses (timers live only on the frame page).
Demo mode, clock pinned to Saturday, December 12, 2026 at 4:12 PM."""
import base64
import io
from datetime import date

import pytest
from fastapi.testclient import TestClient
from PIL import Image

TODAY = date(2026, 12, 12)


def png(color=(22, 50, 79)) -> str:
    buf = io.BytesIO()
    Image.new("RGB", (40, 24), color).save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


@pytest.fixture
def client(demo_env, monkeypatch):
    monkeypatch.setenv("FRAME_NOW", "2026-12-12T16:12:00")
    import importlib
    import sys
    for m in ("app.admin", "app.admin_providers"):
        sys.modules.pop(m, None)
    import app.main
    importlib.reload(app.main)
    from app import countdowns
    countdowns.forget()
    with TestClient(app.main.app) as c:
        yield c


@pytest.fixture
def admin(client):
    assert client.post("/api/parent/unlock?remember=1", json={"pin": "1234"}).status_code == 200
    return client


def frame(c):
    return c.get("/api/frame").json()


# ---------------- modules ----------------

def test_all_on_by_default_and_off_means_gone(admin):
    d = frame(admin)
    for key in ("countdowns", "dinner", "notes", "verses"):
        assert d[key] is not None, key
    assert {"countdowns", "dinner", "timers", "drawing", "verses"} <= set(d["modules"])
    r = admin.put("/api/admin/modules", json={"dinner": False, "drawing": False, "verses": False, "countdowns": False})
    assert r.status_code == 200, r.text
    d = frame(admin)
    assert d["dinner"] is None and d["notes"] is None and d["verses"] is None and d["countdowns"] is None
    assert admin.post("/api/dinner", json={"title": "Soup"}).status_code == 404
    assert admin.post("/api/notes", json={"png": png()}).status_code == 404
    assert admin.get("/api/verses/dad").status_code == 404
    assert admin.get("/api/admin/countdowns").status_code == 404


# ---------------- countdowns ----------------

def test_countdowns_mix_holidays_and_our_own(admin):
    d = frame(admin)["countdowns"]
    titles = [c["title"] for c in d]
    assert "Christmas Day" in titles
    xmas = next(c for c in d if c["title"] == "Christmas Day")
    assert xmas["days"] == 13 and xmas["label"] == "13 days" and xmas["when"] == "Fri, Dec 25"
    assert [c["days"] for c in d] == sorted(c["days"] for c in d)        # nearest first
    r = admin.put("/api/admin/countdowns", json={"days_ahead": 30, "items": [
        {"title": "Grandma visits", "date": "2026-12-13"}, {"title": "Last year", "date": "2025-12-01"}, {"title": "", "date": ""}]})
    assert r.status_code == 200
    v = r.json()
    assert v["days_ahead"] == 30 and len(v["items"]) == 2               # the empty row is dropped; the past one is kept, just not shown
    first = frame(admin)["countdowns"][0]
    assert first["title"] == "Grandma visits" and first["label"] == "Tomorrow" and first["kind"] == "custom"
    assert all(c["title"] != "Last year" for c in frame(admin)["countdowns"])
    assert admin.put("/api/admin/countdowns", json={"items": [{"title": "No date", "date": ""}]}).status_code == 400


def test_countdown_phrase():
    from app.countdowns import phrase
    assert (phrase(0), phrase(1), phrase(14)) == ("Today!", "Tomorrow", "14 days")


# ---------------- dinner ----------------

def test_dinner_from_the_frame_and_the_calendar(admin):
    assert frame(admin)["dinner"]["tonight"] == ""
    r = admin.post("/api/dinner", json={"title": "  Chicken   tacos "})
    assert r.json() == {"day": "2026-12-12", "title": "Chicken tacos"}
    d = frame(admin)["dinner"]
    assert d["tonight"] == "Chicken tacos" and d["source"] == "frame" and d["recent"] == ["Chicken tacos"]
    admin.post("/api/dinner", json={"title": "Soup", "day": "2026-12-13"})
    assert frame(admin)["dinner"]["tomorrow"] == "Soup"
    admin.post("/api/dinner", json={"title": ""})                       # clearing goes back to the calendar (nothing here)
    assert frame(admin)["dinner"]["tonight"] == ""
    assert admin.post("/api/dinner", json={"title": "x", "day": "2027-03-01"}).status_code == 400   # too far ahead


def test_dinner_event_on_the_calendar():
    from app.dinner import from_events
    assert from_events([{"title": "Soccer"}, {"title": "Dinner: Pot roast"}]) == "Pot roast"
    assert from_events([{"title": "supper - Leftovers"}]) == "Leftovers"
    assert from_events([{"title": "Dinner with the Smiths"}]) is None   # an event, not a menu


def test_dinner_plan_in_settings(admin):
    v = admin.get("/api/admin/dinner").json()
    assert len(v["days"]) == 14 and v["days"][0]["label"] == "Tonight" and v["days"][1]["label"] == "Tomorrow"
    days = [{"date": x["date"], "title": ""} for x in v["days"]]
    days[2]["title"] = "Lasagna"
    v = admin.put("/api/admin/dinner", json={"days": days}).json()
    assert v["days"][2]["title"] == "Lasagna" and v["days"][2]["by"] == "pin"


# ---------------- drawing board ----------------

def test_drawings_pin_and_remove(admin):
    a = admin.post("/api/notes", json={"png": png(), "who": "Child 1"}).json()
    b = admin.post("/api/notes", json={"png": png((200, 0, 0))}).json()
    n = frame(admin)["notes"]
    assert n["count"] == 2 and n["pinned"]["id"] == b["id"]             # the newest goes up
    assert admin.get("/" + n["pinned"]["url"]).status_code == 200
    assert admin.post(f"/api/notes/{a['id']}/pin").status_code == 200
    assert frame(admin)["notes"]["pinned"]["who"] == "Child 1"
    v = admin.delete(f"/api/admin/notes/{a['id']}").json()
    assert [x["id"] for x in v["notes"]] == [b["id"]]
    assert frame(admin)["notes"]["pinned"]["id"] == b["id"]             # back to the newest
    assert admin.get(f"/notes/{a['id']}.png").status_code == 404


def test_drawing_must_be_a_png(admin):
    bad = "data:image/png;base64," + base64.b64encode(b"<svg/>").decode()
    assert admin.post("/api/notes", json={"png": bad}).status_code == 400
    assert admin.post("/api/notes", json={"png": "not base64!!"}).status_code == 400
    assert admin.get("/notes/..%2Fsettings.png").status_code == 404


def test_drawing_board_keeps_the_newest(demo_env, monkeypatch):
    from datetime import datetime, timedelta
    from app import notes
    monkeypatch.setattr(notes, "KEEP", 3)
    raw = base64.b64decode(png().split(",", 1)[1])
    t = datetime(2026, 12, 12, 9)
    ids = [notes.add(True, raw, "", t + timedelta(minutes=i))["id"] for i in range(5)]
    d = notes.read(True)
    assert [n["id"] for n in d["notes"]] == ids[::-1][:3]
    assert not (notes.folder(True) / f"{ids[0]}.png").exists()


# ---------------- memory verses ----------------

def test_one_new_verse_at_a_time_then_spaced_reviews(admin):
    v = frame(admin)["verses"]
    assert v["count"] == 16 and v["verse"]["ref"] == "Deuteronomy 6:4-5"
    slug = v["people"][0]["slug"]
    cards = admin.get(f"/api/verses/{slug}").json()["cards"]
    assert len(cards) == 1 and cards[0]["new"] is True
    r = admin.post(f"/api/verses/{slug}/{cards[0]['id']}", json={"got": True}).json()
    assert r["box"] == 1 and r["due"] == "2026-12-13" and r["cards"] == []    # learning it: nothing new until it moves on
    me = next(p for p in frame(admin)["verses"]["people"] if p["slug"] == slug)
    assert me["done_today"] is True and me["due"] == 0
    assert admin.post(f"/api/verses/{slug}/{cards[0]['id']}", json={"got": True}).status_code == 409   # not up again today


def test_schedule_moves_out_and_not_yet_comes_back_tomorrow(db):
    from app import verses
    items = [{"id": "a"}, {"id": "b"}, {"id": "c"}]
    day = date(2026, 12, 12)
    assert verses.grade(db, "p", "a", True, day) == {"box": 1, "due": "2026-12-13", "known": False}
    assert verses.grade(db, "p", "a", True, date(2026, 12, 13))["due"] == "2026-12-15"   # 2 days
    mine = verses._rows(db, "p")["p"]
    assert [c["id"] for c in verses.queue(items, mine, date(2026, 12, 13))] == []   # box 2 still learning
    assert verses.grade(db, "p", "a", True, date(2026, 12, 15)) == {"box": 3, "due": "2026-12-19", "known": False}
    mine = verses._rows(db, "p")["p"]
    q = verses.queue(items, mine, date(2026, 12, 16))
    assert [(c["id"], c["new"]) for c in q] == [("b", True)]             # a moved on, so b is introduced
    r = verses.grade(db, "p", "a", False, date(2026, 12, 19))
    assert r["box"] == 1 and r["due"] == "2026-12-20"


def test_settings_list_and_lookup(admin):
    v = admin.get("/api/admin/verses").json()
    assert v["starter"] is True and len(v["items"]) == 16
    look = admin.get("/api/admin/verses/lookup", params={"ref": "John 3:16"}).json()
    assert look["text"].startswith("For God so loved the world")
    assert admin.get("/api/admin/verses/lookup", params={"ref": "Obadiah 1:3"}).status_code == 404
    items = [{"kind": "qa", "question": "Who made you?", "text": "God made me.", "ref": ""}, v["items"][0]]
    slugs = [p["slug"] for p in v["everyone"]][:2]
    v2 = admin.put("/api/admin/verses", json={"items": items, "people": slugs}).json()
    assert v2["starter"] is False and [i["kind"] for i in v2["items"]] == ["qa", "verse"]
    assert v2["items"][1]["id"] == v["items"][0]["id"]                    # ids kept: progress stays with the verse
    assert len(frame(admin)["verses"]["people"]) == 2
    assert admin.put("/api/admin/verses", json={"items": [{"kind": "qa", "text": "An answer"}]}).status_code == 400
    assert admin.put("/api/admin/verses", json={"items": [{"kind": "verse", "text": "Words"}]}).status_code == 400


def test_start_over(admin):
    slug = frame(admin)["verses"]["people"][0]["slug"]
    card = admin.get(f"/api/verses/{slug}").json()["cards"][0]
    admin.post(f"/api/verses/{slug}/{card['id']}", json={"got": True})
    who = lambda v: next(p for p in v["everyone"] if p["slug"] == slug)
    assert who(admin.get("/api/admin/verses").json())["started"] == 1
    assert who(admin.post(f"/api/admin/verses/start-over/{slug}").json())["started"] == 0


def test_starter_verses_are_bsb():
    """The starter list matches the BSB text Doorpost already ships, wherever both have the verse."""
    import json
    from pathlib import Path
    from app import verses
    bsb = json.loads((Path(verses.__file__).parent / "bible_data" / "bsb.json").read_text())["verses"]
    for it in verses.starter():
        if it["ref"] in bsb:
            assert bsb[it["ref"]].rstrip(",;") in it["text"] or it["text"].rstrip(".") in bsb[it["ref"]], it["ref"]
