"""The drawing board: finger drawings and notes made on the frame (no PIN), pinned to the Today screen.

Each drawing is a PNG in /data/notes/ with a line in notes.json: id, when, and who drew it (a name picked on the
frame, or nobody). The newest drawing is pinned unless someone pins another one. The frame keeps the newest
KEEP drawings; Settings > Drawing board lists them all and lets a parent remove one or download it.
"""
from __future__ import annotations

import base64
import json
import secrets
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import config as _cfg

KEEP = 60                     # the oldest unpinned drawing goes once there are more than this
MAX_BYTES = 1_500_000         # one drawing, as PNG
PNG = b"\x89PNG\r\n\x1a\n"
_lock = threading.Lock()


def folder(demo: bool) -> Path:
    return _cfg.DATA_DIR / ("notes-demo" if demo else "notes")


def _index_file(demo: bool) -> Path:
    return folder(demo) / "notes.json"


def read(demo: bool) -> dict:
    try:
        d = json.loads(_index_file(demo).read_text())
    except (OSError, ValueError):
        d = {}
    d.setdefault("notes", [])
    d.setdefault("pinned", None)
    return d


def _write(demo: bool, d: dict) -> None:
    f = _index_file(demo)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1))
    tmp.replace(f)


def pinned(d: dict) -> Optional[dict]:
    ids = {n["id"]: n for n in d["notes"]}
    if d.get("pinned") in ids:
        return ids[d["pinned"]]
    return d["notes"][0] if d["notes"] else None


def add(demo: bool, png: bytes, who: str, now: datetime) -> dict:
    if not png.startswith(PNG):
        raise ValueError("That isn't a picture.")
    if len(png) > MAX_BYTES:
        raise ValueError("That drawing is too big to keep.")
    with _lock:
        d = read(demo)
        nid = now.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)
        (folder(demo)).mkdir(parents=True, exist_ok=True)
        (folder(demo) / f"{nid}.png").write_bytes(png)
        note = {"id": nid, "at": now.replace(tzinfo=None).isoformat(timespec="seconds"), "who": (who or "").strip()[:30]}
        d["notes"].insert(0, note)
        d["pinned"] = nid   # a new drawing goes up on Today
        while len(d["notes"]) > KEEP:
            old = next((n for n in reversed(d["notes"]) if n["id"] != d["pinned"]), None)
            if old is None:
                break
            d["notes"].remove(old)
            (folder(demo) / f"{old['id']}.png").unlink(missing_ok=True)
        _write(demo, d)
        return note


def pin(demo: bool, nid: str) -> None:
    with _lock:
        d = read(demo)
        if not any(n["id"] == nid for n in d["notes"]):
            raise KeyError(nid)
        d["pinned"] = nid
        _write(demo, d)


def remove(demo: bool, nid: str) -> None:
    with _lock:
        d = read(demo)
        before = len(d["notes"])
        d["notes"] = [n for n in d["notes"] if n["id"] != nid]
        if len(d["notes"]) == before:
            raise KeyError(nid)
        if d.get("pinned") == nid:
            d["pinned"] = None
        (folder(demo) / f"{nid}.png").unlink(missing_ok=True)
        _write(demo, d)


def when_label(at: str, now: datetime) -> str:
    try:
        t = datetime.fromisoformat(at)
    except ValueError:
        return ""
    days = (now.replace(tzinfo=None).date() - t.date()).days
    clock = t.strftime("%I:%M %p").lstrip("0")
    if days == 0:
        return "Today " + clock
    if days == 1:
        return "Yesterday " + clock
    if days < 7:
        return t.strftime("%A")
    return f"{t.strftime('%b')} {t.day}"


def frame_view(demo: bool, now: datetime, n: int = 8) -> dict:
    d = read(demo)
    p = pinned(d)

    def item(x):
        return {"id": x["id"], "url": f"notes/{x['id']}.png", "who": x.get("who") or "", "when": when_label(x["at"], now)}
    return {"pinned": item(p) if p else None, "recent": [item(x) for x in d["notes"][:n]], "count": len(d["notes"])}


class NoteBody(BaseModel):
    png: str          # a data: URL or plain base64
    who: str = ""


def make_routers(require_admin, svc) -> list[APIRouter]:
    frame = APIRouter()

    @frame.post("/api/notes")
    def save(body: NoteBody, s=Depends(svc)):
        raw = body.png.split(",", 1)[1] if body.png.startswith("data:") else body.png
        try:
            png = base64.b64decode(raw, validate=True)
        except ValueError:
            raise HTTPException(400, "That isn't a picture.")
        try:
            note = add(s.settings.demo, png, body.who, s.now())
        except ValueError as e:
            raise HTTPException(400, str(e))
        from .main import _payload_cache
        _payload_cache["at"] = 0.0
        return note

    @frame.post("/api/notes/{nid}/pin")
    def pin_it(nid: str, s=Depends(svc)):
        try:
            pin(s.settings.demo, nid)
        except KeyError:
            raise HTTPException(404, "That drawing is gone.")
        from .main import _payload_cache
        _payload_cache["at"] = 0.0
        return {"pinned": nid}

    @frame.get("/notes/{nid}.png")
    def picture(nid: str, s=Depends(svc)):
        if not all(c.isalnum() or c == "-" for c in nid):
            raise HTTPException(404)
        f = folder(s.settings.demo) / f"{nid}.png"
        if not f.exists():
            raise HTTPException(404)
        return FileResponse(f, media_type="image/png", headers={"Cache-Control": "max-age=31536000, immutable"})

    admin = APIRouter(prefix="/api/admin/notes", dependencies=[Depends(require_admin)])

    @admin.get("")
    def listing(s=Depends(svc)):
        d = read(s.settings.demo)
        now = s.now()
        p = pinned(d)
        return {"pinned": p["id"] if p else None, "keep": KEEP,
                "notes": [dict(x, url=f"notes/{x['id']}.png", when=when_label(x["at"], now)) for x in d["notes"]]}

    @admin.delete("/{nid}")
    def delete(nid: str, s=Depends(svc)):
        try:
            remove(s.settings.demo, nid)
        except KeyError:
            raise HTTPException(404, "That drawing is gone.")
        from .main import _payload_cache
        _payload_cache["at"] = 0.0
        return listing(s)

    @admin.post("/{nid}/pin")
    def admin_pin(nid: str, s=Depends(svc)):
        return pin_it(nid, s)

    return [frame, admin]
