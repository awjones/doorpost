"""Cruise ship tracker: follow a family member's cruise ship on a map for the days of a trip
(Settings > Cruise ship tracker). The map covers the Caribbean, the Gulf of Mexico and the Bahamas.

The module is on only for an occasion: Settings > Modules turns it on, and the trip's own dates
(`show_from`..`show_until`) decide when the frame shows it. Outside those dates nothing shows and
no position is fetched.

Where the ship is comes from AIS, the position radio every big ship sends. The main source is the
ship's public page on CruiseMapper.com (`page_url`), which carries the latest position and how old
it is; robots.txt allows those pages. It's read about once an hour, day and night (the ship sails
overnight and the whole route is kept), at a different minute each time (up to 15 minutes either side of the hour). If that fails and an
AISStream.io key is saved, AISStream is tried as a backup (a WebSocket stream filtered to the
ship's MMSI; its land receivers often miss the ship, even in Miami). When the last real position is
old, the frame shows an estimate from the itinerary and says so.

Saved:
  store["trip"]                       the trip (name, ship, dates, ports)
  store["secrets"]["aisstream_key"]   the AISStream key (never sent back to the browser)
  data/trip-track.json                every position heard, with its time (and `since` when the ship sat in one
                                      spot over several checks), kept for the line and for replaying the week
  data/trip-track-<mmsi>.json         an earlier ship's line, set aside when the ship is changed
"""
from __future__ import annotations

import base64
import json
import logging
import math
import os
import random
import re
import socket
import ssl
import struct
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse
import urllib.error
import urllib.request

from fastapi import APIRouter, Depends, HTTPException, Request, Response

import yaml

from . import flight_live, overlay, searoute
from .config import DATA_DIR, read_store, write_store

log = logging.getLogger("family_frame.trip")

AIS_URL = "wss://stream.aisstream.io/v0/stream"
LIVE_HOURS = 3          # a position newer than this is "live"; older ones get an estimate beside them
IN_PORT_KM = 6          # stopped this close to a known port = in port
TRACK_MAX = 2000
CM_PREFIX = "https://www.cruisemapper.com/ships/"
CM_AGENT = "Doorpost/2.0 (home photo frame; one ship, hourly)"
WINDOW = None           # (6, 21) would check only 6 AM to 9 PM frame time; None = round the clock
JITTER_MIN = 15         # ...at up to 15 minutes either side of the hour

# The map (web/img/caribbean.svg, scripts/make-caribbean-map.py): x=(lon-LON0)*K*S, y=(LAT1-lat)*S
MAP = {"lon0": -98.0, "lon1": -58.0, "lat0": 8.0, "lat1": 33.0, "k": math.cos(math.radians(22)), "s": 30.0}

# Cruise ports in the Caribbean, the Bahamas, the Gulf and Florida: (key, name, place, lat, lon)
PORTS = [
    ("miami", "Miami", "Florida", 25.774, -80.170),
    ("fort-lauderdale", "Fort Lauderdale", "Florida", 26.093, -80.117),
    ("port-canaveral", "Port Canaveral", "Florida", 28.408, -80.623),
    ("tampa", "Tampa", "Florida", 27.940, -82.445),
    ("key-west", "Key West", "Florida", 24.556, -81.808),
    ("galveston", "Galveston", "Texas", 29.310, -94.793),
    ("new-orleans", "New Orleans", "Louisiana", 29.940, -90.060),
    ("cococay", "Perfect Day at CocoCay", "The Bahamas", 25.818, -77.941),
    ("nassau", "Nassau", "The Bahamas", 25.081, -77.344),
    ("freeport", "Freeport", "The Bahamas", 26.517, -78.770),
    ("bimini", "Bimini", "The Bahamas", 25.700, -79.297),
    ("half-moon-cay", "Half Moon Cay", "The Bahamas", 24.578, -75.952),
    ("grand-turk", "Grand Turk", "Turks and Caicos", 21.433, -71.153),
    ("cozumel", "Cozumel", "Mexico", 20.497, -86.965),
    ("costa-maya", "Costa Maya", "Mexico", 18.715, -87.708),
    ("progreso", "Progreso", "Mexico", 21.330, -89.670),
    ("roatan", "Roatán", "Honduras", 16.370, -86.420),
    ("belize-city", "Belize City", "Belize", 17.490, -88.185),
    ("grand-cayman", "George Town", "Grand Cayman", 19.294, -81.385),
    ("montego-bay", "Montego Bay", "Jamaica", 18.475, -77.928),
    ("falmouth", "Falmouth", "Jamaica", 18.494, -77.655),
    ("ocho-rios", "Ocho Rios", "Jamaica", 18.410, -77.105),
    ("labadee", "Labadee", "Haiti", 19.786, -72.244),
    ("amber-cove", "Amber Cove", "Dominican Republic", 19.858, -70.713),
    ("puerto-plata", "Puerto Plata", "Dominican Republic", 19.803, -70.694),
    ("san-juan", "San Juan", "Puerto Rico", 18.461, -66.110),
    ("st-thomas", "St. Thomas", "U.S. Virgin Islands", 18.335, -64.925),
    ("st-maarten", "Philipsburg", "St. Maarten", 18.017, -63.045),
    ("st-kitts", "Basseterre", "St. Kitts", 17.295, -62.720),
    ("antigua", "St. John’s", "Antigua", 17.124, -61.849),
    ("st-lucia", "Castries", "St. Lucia", 14.015, -60.995),
    ("barbados", "Bridgetown", "Barbados", 13.106, -59.630),
    ("aruba", "Oranjestad", "Aruba", 12.519, -70.039),
    ("curacao", "Willemstad", "Curaçao", 12.106, -68.934),
    ("bonaire", "Kralendijk", "Bonaire", 12.150, -68.277),
    ("cartagena", "Cartagena", "Colombia", 10.407, -75.535),
    ("havana", "Havana", "Cuba", 23.141, -82.351),
]
PORT_BY_KEY = {p[0]: p for p in PORTS}

DEFAULTS = {
    "name": "Where’s the ship?",
    "traveler": "Traveler",   # who's on board, as the map labels them
    "ship": "",
    "mmsi": "",         # the ship's 9-digit AIS number (only the AISStream backup needs it)
    "page_url": "",     # the ship's CruiseMapper page, https://www.cruisemapper.com/ships/<Ship-Name>-<id>
    "phone_entity": "",  # a Home Assistant tracker for a phone on board (device_tracker.* or person.*), read every few minutes
    "show_from": "",    # nothing shows until the trip's dates are set
    "show_until": "",
    "check_minutes": 10,
    "ports": [],   # one row per stop: {"day", "port" (a PORTS key), "arrive", "depart", "note"}; days without a row are at sea
    "flight": {},  # the flight home: when "on", the map shows the plane instead of the ship (see FLIGHT_DEFAULTS)
}

# The flight home. Times are scheduled times in the frame's own time zone, typed in Settings;
# nothing is looked up online, so a delay means changing "lands" by hand.
# Major airports inside the map (98 to 58 W, 8 to 49 N: the eastern and central U.S. and the Caribbean).
AIRPORTS = {
    "ATL": ("Atlanta", 33.6407, -84.4277), "AUS": ("Austin", 30.1975, -97.6664), "BNA": ("Nashville", 36.1263, -86.6774),
    "BOS": ("Boston", 42.3656, -71.0096), "BWI": ("Baltimore", 39.1754, -76.6683), "CLE": ("Cleveland", 41.4058, -81.8539),
    "CLT": ("Charlotte", 35.2140, -80.9431), "CMH": ("Columbus", 39.9980, -82.8919), "CVG": ("Cincinnati", 39.0489, -84.6678),
    "DCA": ("Washington National", 38.8512, -77.0402), "DFW": ("Dallas/Fort Worth", 32.8998, -97.0403), "DTW": ("Detroit", 42.2162, -83.3554),
    "EWR": ("Newark", 40.6895, -74.1745), "FLL": ("Fort Lauderdale", 26.0726, -80.1527), "HOU": ("Houston Hobby", 29.6454, -95.2789),
    "IAD": ("Washington Dulles", 38.9531, -77.4565), "IAH": ("Houston", 29.9902, -95.3368),
    "JAX": ("Jacksonville", 30.4941, -81.6879), "JFK": ("New York JFK", 40.6413, -73.7781), "LGA": ("New York LaGuardia", 40.7769, -73.8740),
    "MCI": ("Kansas City", 39.2976, -94.7139), "MCO": ("Orlando", 28.4312, -81.3081), "MDW": ("Chicago Midway", 41.7868, -87.7522),
    "MEM": ("Memphis", 35.0421, -89.9792), "MIA": ("Miami", 25.7959, -80.2870), "MKE": ("Milwaukee", 42.9476, -87.8966),
    "MSP": ("Minneapolis", 44.8848, -93.2223), "MSY": ("New Orleans", 29.9911, -90.2592), "ORD": ("Chicago O’Hare", 41.9742, -87.9073),
    "PBI": ("West Palm Beach", 26.6832, -80.0956), "PHL": ("Philadelphia", 39.8744, -75.2424), "PIT": ("Pittsburgh", 40.4915, -80.2329),
    "RDU": ("Raleigh-Durham", 35.8801, -78.7880), "RSW": ("Fort Myers", 26.5362, -81.7552),
    "STL": ("St. Louis", 38.7499, -90.3748), "TPA": ("Tampa", 27.9755, -82.5332),
    "SJU": ("San Juan", 18.4394, -66.0018), "NAS": ("Nassau", 25.0390, -77.4662), "MBJ": ("Montego Bay", 18.5037, -77.9134),
    "CUN": ("Cancún", 21.0365, -86.8771), "GCM": ("Grand Cayman", 19.2928, -81.3577),
}


def airports() -> dict:
    """The airports above, plus a household's own from the private overlay, local/config/airports.yaml:
        XYZ: [Hometown, 40.0, -85.0]     # code: [name, latitude, longitude]"""
    out = dict(AIRPORTS)
    p = overlay.config_file("airports")
    if p:
        try:
            for code, v in (yaml.safe_load(p.read_text()) or {}).items():
                name, lat, lon = v
                out[str(code).upper()[:4]] = (str(name)[:40], float(lat), float(lon))
        except (OSError, ValueError, TypeError, AttributeError, yaml.YAMLError) as exc:
            log.warning("trip: couldn't read local/config/airports.yaml: %s", exc)
    return out


FLIGHT_DEFAULTS = {"on": False, "number": "", "from": "FLL", "to": "ATL", "departs": "", "lands": "",
                   "drive_min": 40,   # house to the airport
                   "curb_min": 20,    # landing to walking out the door at arrivals
                   "stay_awake": False}  # keep night mode off the whole night (until 6 AM), not just until an hour after landing
NORTH_MAP_H = 480.0   # static/img/north.svg: 33 to 49 N, drawn above the Caribbean map in the same units


# ---------------- settings ----------------

def config(store: dict) -> dict:
    raw = store.get("trip") or {}
    out = {k: raw.get(k, v) for k, v in DEFAULTS.items()}
    out["ports"] = [_clean_row(r) for r in (raw.get("ports") if "ports" in raw else DEFAULTS["ports"]) or []]
    out["ports"].sort(key=lambda r: (r["day"], r["arrive"] or r["depart"] or ""))
    out["flight"] = clean_flight(raw.get("flight"))
    return out


def _local_dt(v: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(v)[:16]) if v else None
    except ValueError:
        return None


def clean_flight(f) -> dict:
    f = f if isinstance(f, dict) else {}
    out = dict(FLIGHT_DEFAULTS)
    out["on"] = bool(f.get("on"))
    out["number"] = str(f.get("number") or "").strip()[:20]
    ports = airports()
    for k in ("from", "to"):
        v = str(f.get(k) or FLIGHT_DEFAULTS[k]).upper()
        out[k] = v if v in ports else FLIGHT_DEFAULTS[k]
    for k in ("departs", "lands"):
        d = _local_dt(f.get(k))
        out[k] = d.strftime("%Y-%m-%dT%H:%M") if d else ""
    out["stay_awake"] = bool(f.get("stay_awake"))
    out["also"] = clean_also(f.get("also"))
    for k, lo, hi in (("drive_min", 0, 240), ("curb_min", 0, 120)):
        try:
            out[k] = max(lo, min(hi, int(f.get(k, FLIGHT_DEFAULTS[k]))))
        except (TypeError, ValueError):
            out[k] = FLIGHT_DEFAULTS[k]
    return out


def _who_number(text: str) -> tuple:
    w = text.replace(":", " ").split()
    num = " ".join(w[-2:]) if len(w) >= 2 and not flight_live.callsign(w[-1]) else (w[-1] if w else "")
    return " ".join(w[:len(w) - len(num.split())]), num


def clean_also(v) -> list:
    """Other flights watched alongside the flight home: [{"who": "Pam", "number": "WN 209", "legs": [...]}].
    legs (optional): [{"from": "FLL", "to": "BWI", "departs": "2026-11-29T16:17", "lands": "2026-11-29T18:29"}, ...],
    one per stop under the same flight number. With no legs it's the flight home's route, shown from the live feeds only.
    Takes that list, or the Settings text "Pam WN 209, Bob DL 12" (the flight number is the last two words); a
    {"text": ..., "legs": [...]} entry is that text with its legs kept (what Settings sends back)."""
    if isinstance(v, str):
        v = [x.strip() for x in v.replace(";", ",").replace("\n", ",").split(",")]
    ports = airports()
    out = []
    for a in (v if isinstance(v, list) else []):
        if isinstance(a, str):
            a = {"text": a}
        if not isinstance(a, dict):
            continue
        if "text" in a:
            who, num = _who_number(str(a.get("text") or ""))
            a = dict(a, who=who, number=num)
        num = str(a.get("number") or "").strip()[:20]
        if not flight_live.callsign(num):
            continue
        legs = []
        for g in (a.get("legs") if isinstance(a.get("legs"), list) else [])[:4]:
            if not isinstance(g, dict):
                continue
            fr, to = str(g.get("from") or "").upper(), str(g.get("to") or "").upper()
            d, l = _local_dt(g.get("departs")), _local_dt(g.get("lands"))
            if fr in ports and to in ports and d and l and l > d:
                legs.append({"from": fr, "to": to, "departs": d.strftime("%Y-%m-%dT%H:%M"), "lands": l.strftime("%Y-%m-%dT%H:%M")})
        out.append({"who": str(a.get("who") or "").strip()[:24] or num, "number": num, "legs": legs})
    return out[:3]


def _leg_now(f: dict, a: dict, now: datetime, demo: bool) -> tuple:
    """The leg of another flight to show now, as a flight dict the live code takes, and (n, of)."""
    cs = flight_live.callsign(a["number"])
    base = dict(f, number=a["number"], who=a["who"], slot=cs, also=[], sched=bool(a.get("legs")))
    legs = a.get("legs") or []
    if not legs:
        return base, (1, 1)
    tz = now.tzinfo
    for i, g in enumerate(legs):
        fx = dict(base, **g, next_leg=legs[i + 1] if i + 1 < len(legs) else None)
        if i == len(legs) - 1:
            return fx, (i + 1, len(legs))
        st = flight_live.state_for(fx, demo)
        lands = _local_dt(g["lands"]).replace(tzinfo=tz)
        nxt = _local_dt(legs[i + 1]["departs"]).replace(tzinfo=tz)
        if st.get("landed_at"):
            if now < datetime.fromisoformat(st["landed_at"]).astimezone(tz) + timedelta(minutes=10):
                return fx, (i + 1, len(legs))
            continue
        lv = flight_live.live(fx, st, now, airports()) if st.get("fixes") else None
        if (lv and lv["phase"] == "flying") or now < max(lands + timedelta(minutes=15), nxt - timedelta(minutes=30)):
            return fx, (i + 1, len(legs))
    return dict(base, **legs[-1], next_leg=None), (len(legs), len(legs))


def _also_flights(f: dict, now: datetime, demo: bool = False) -> list:
    """The other flights, each as the leg to watch now (own callsign and file)."""
    return [_leg_now(f, a, now, demo) for a in f.get("also") or []]


def flight_awake(cfg: dict, now: datetime) -> bool:
    """The flight evening: from 2 hours before take-off to 1 hour after landing, or to 6 AM with stay_awake.
    The frame stays on the flight then, with no night screen."""
    if not flight_ready(cfg):
        return False
    f, tz = cfg["flight"], now.tzinfo
    dep, lands = _local_dt(f["departs"]).replace(tzinfo=tz), _local_dt(f["lands"]).replace(tzinfo=tz)
    end = lands + timedelta(hours=1)
    if f.get("stay_awake"):
        morning = lands.replace(hour=6, minute=0, second=0)
        if morning <= lands:
            morning += timedelta(days=1)
        end = max(end, morning)
    return dep - timedelta(hours=2) <= now <= end


def flight_ready(cfg: dict) -> bool:
    f = cfg.get("flight") or {}
    d, l = _local_dt(f.get("departs")), _local_dt(f.get("lands"))
    return bool(f.get("on") and d and l and l > d)


def _clean_row(r: dict) -> dict:
    return {"day": str(r.get("day") or "")[:10], "port": str(r.get("port") or ""), "arrive": str(r.get("arrive") or "")[:5],
            "depart": str(r.get("depart") or "")[:5], "note": str(r.get("note") or "")[:60]}


def api_key(store: dict) -> str:
    return (store.get("secrets") or {}).get("aisstream_key") or os.environ.get("AISSTREAM_KEY", "")


def showing(cfg: dict, today: date) -> bool:
    if flight_ready(cfg):
        f = cfg["flight"]
        if _local_dt(f["departs"]).date() <= today <= _local_dt(f["lands"]).date():
            return True
    try:
        return date.fromisoformat(cfg["show_from"]) <= today <= date.fromisoformat(cfg["show_until"])
    except (TypeError, ValueError):
        return False


# ---------------- the track (positions heard) ----------------

def _track_path(demo: bool) -> Path:
    return DATA_DIR / ("trip-track.demo.json" if demo else "trip-track.json")


def read_track(demo: bool) -> dict:
    try:
        return json.loads(_track_path(demo).read_text())
    except (OSError, ValueError):
        return {"mmsi": "", "fixes": [], "last_try": None, "last_error": None, "destination": ""}


def _write_track(demo: bool, t: dict) -> None:
    p = _track_path(demo)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(t))
    tmp.replace(p)


# ---------------- AISStream (a tiny WebSocket client, so the Pi needs no new package) ----------------

class AisError(Exception):
    pass


def _ws_open(url: str, timeout: float) -> ssl.SSLSocket:
    u = urlparse(url)
    log.info("trip check: looking up %s", u.hostname)
    addrs = socket.getaddrinfo(u.hostname, u.port or 443, socket.AF_INET, socket.SOCK_STREAM)   # IPv4: the Pi has no IPv6 route
    log.info("trip check: connecting to %s", addrs[0][4][0])
    raw = socket.create_connection(addrs[0][4][:2], timeout=timeout)
    sock = ssl.create_default_context().wrap_socket(raw, server_hostname=u.hostname)
    log.info("trip check: connected")
    key = base64.b64encode(os.urandom(16)).decode()
    sock.sendall((f"GET {u.path or '/'} HTTP/1.1\r\nHost: {u.hostname}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                  f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nUser-Agent: doorpost-frame\r\n\r\n").encode())
    head = b""
    while b"\r\n\r\n" not in head:
        chunk = sock.recv(1024)
        if not chunk:
            raise AisError("AISStream closed the connection")
        head += chunk
        if len(head) > 16384:
            raise AisError("AISStream sent an unexpected answer")
    status = head.split(b"\r\n", 1)[0].decode(errors="replace")
    if " 101 " not in status + " ":
        raise AisError(f"AISStream answered {status}")
    sock._ws_extra = head.split(b"\r\n\r\n", 1)[1]   # type: ignore[attr-defined]
    return sock


def _ws_send(sock, text: str, opcode: int = 1) -> None:
    data = text.encode()
    mask = os.urandom(4)
    n = len(data)
    head = bytes([0x80 | opcode]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n) if n < 65536
                                     else bytes([0x80 | 127]) + struct.pack(">Q", n))
    sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))


class _Reader:
    def __init__(self, sock, deadline: float):
        self.sock, self.buf, self.deadline = sock, getattr(sock, "_ws_extra", b""), deadline

    def _need(self, n: int) -> bytes:
        while len(self.buf) < n:
            left = self.deadline - time.time()   # the server's pings must not keep a check open past its time
            if left <= 0:
                raise TimeoutError("trip check: time is up")
            self.sock.settimeout(max(0.5, left))
            chunk = self.sock.recv(65536)
            if not chunk:
                raise AisError("AISStream closed the stream")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def message(self) -> tuple[int, bytes]:
        parts, first_op = [], None
        while True:
            b1, b2 = self._need(2)
            fin, op, n = b1 & 0x80, b1 & 0x0F, b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._need(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._need(8))[0]
            mask = self._need(4) if b2 & 0x80 else None
            data = self._need(n)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if op == 9:      # ping
                _ws_send(self.sock, data.decode(errors="replace"), opcode=10)
                self.pings = getattr(self, "pings", 0) + 1
                continue
            if op == 10:
                continue
            if op == 8:
                reason = data[2:].decode(errors="replace") if len(data) > 2 else ""
                raise AisError("AISStream closed the stream" + (f": {reason}" if reason else ""))
            if op != 0:
                first_op = op
            parts.append(data)
            if fin:
                return first_op or 1, b"".join(parts)


def _ais_time(meta: dict) -> str:
    t = str(meta.get("time_utc") or "")
    try:   # "2027-03-04 19:20:01.123456789 +0000 UTC"
        d = datetime.strptime(t[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        d = datetime.now(timezone.utc)
    return d.isoformat(timespec="seconds")


def fetch_position(key: str, mmsi: str, wait_seconds: float = 215) -> tuple[Optional[dict], str]:
    """One position (and the ship's AIS destination if heard), or None when nothing came in time."""
    if not key:
        raise AisError("No AISStream key yet. Add one in Settings > Cruise ship tracker.")
    sock = _ws_open(AIS_URL, timeout=45)   # AISStream sometimes takes 20+ s to answer the connection
    dest = ""
    try:
        _ws_send(sock, json.dumps({"APIKey": key, "BoundingBoxes": [[[-90, -180], [90, 180]]],
                                   "FiltersShipMMSI": [str(mmsi)],
                                   "FilterMessageTypes": ["PositionReport", "ShipStaticData"]}))
        log.info("trip check: listening for MMSI %s for up to %d s", mmsi, wait_seconds)
        end = time.time() + wait_seconds
        r = _Reader(sock, end)
        heard = 0
        while time.time() < end:
            try:
                _op, data = r.message()
            except (socket.timeout, TimeoutError):
                break
            except AisError as exc:
                if not heard and "closed" in str(exc):
                    raise AisError("AISStream closed the stream right away. Check the AISStream key in Settings > Cruise ship tracker.")
                raise
            heard += 1
            try:
                m = json.loads(data)
            except ValueError:
                continue
            if m.get("error"):
                raise AisError(f"AISStream: {m['error']}")
            kind, meta, body = m.get("MessageType"), m.get("MetaData") or {}, (m.get("Message") or {})
            log.info("trip check: heard %s", kind)
            if kind == "ShipStaticData":
                dest = str((body.get("ShipStaticData") or {}).get("Destination") or "").strip()
                continue
            if kind == "PositionReport":
                pr = body.get("PositionReport") or {}
                lat, lon = pr.get("Latitude", meta.get("latitude")), pr.get("Longitude", meta.get("longitude"))
                if lat is None or lon is None or abs(lat) > 90 or abs(lon) > 180:
                    continue
                sog = pr.get("Sog")
                return ({"lat": round(float(lat), 5), "lon": round(float(lon), 5),
                         "sog": None if sog is None or sog >= 102.3 else round(float(sog), 1),
                         "cog": pr.get("Cog"), "nav": pr.get("NavigationalStatus"), "at": _ais_time(meta)}, dest)
        log.info("trip check: nothing from the ship in %d s (%d messages, %d pings)", wait_seconds, heard, getattr(r, "pings", 0))
        return None, dest
    finally:
        try:
            _ws_send(sock, "", opcode=8)
            sock.close()
        except OSError:
            pass


def feed_test(key: str, seconds: float = 25, box=((24.0, -81.5), (27.0, -78.5)), mmsi: Optional[list] = None) -> dict:
    """Is the feed working at all? Every ship's position near Miami for a few seconds, no ship filter."""
    if not key:
        raise AisError("No AISStream key yet.")
    sock = _ws_open(AIS_URL, timeout=45)
    out = {"messages": 0, "positions": 0, "ships": {}, "seconds": seconds, "error": None, "first": None}
    try:
        sub = {"APIKey": key, "BoundingBoxes": [[list(box[0]), list(box[1])]], "FilterMessageTypes": ["PositionReport"]}
        if mmsi:
            sub["FiltersShipMMSI"] = [str(x) for x in mmsi]
            sub["BoundingBoxes"] = [[[-90, -180], [90, 180]]]
        _ws_send(sock, json.dumps(sub))
        end = time.time() + seconds
        r = _Reader(sock, end)
        while time.time() < end:
            try:
                _op, data = r.message()
            except (socket.timeout, TimeoutError):
                break
            out["messages"] += 1
            try:
                m = json.loads(data)
            except ValueError:
                continue
            if out["first"] is None:
                out["first"] = m.get("MessageType") or m.get("error")
            if m.get("error"):
                out["error"] = m["error"]
                break
            if m.get("MessageType") == "PositionReport":
                out["positions"] += 1
                meta = m.get("MetaData") or {}
                if len(out["ships"]) < 40:
                    out["ships"][str(meta.get("MMSI"))] = str(meta.get("ShipName") or "").strip()
    except AisError as exc:
        out["error"] = str(exc)
    finally:
        try:
            _ws_send(sock, "", opcode=8)
            sock.close()
        except OSError:
            pass
    log.info("trip feed test: %d messages, %d positions, %d ships, error %s", out["messages"], out["positions"], len(out["ships"]), out["error"])
    return out


# ---------------- CruiseMapper (the ship's public page) ----------------

class PageError(Exception):
    pass


_CM_POS = re.compile(r'"shipCurrentPositionMap"\s*:\s*\{\s*"lat"\s*:\s*(-?\d+(?:\.\d+)?)\s*,\s*"lon"\s*:\s*(-?\d+(?:\.\d+)?)')
_CM_AGE = re.compile(r"last reported\s+(an?|\d+)\s+(minute|hour|day)s?\s+ago", re.I)
_CM_DEST = re.compile(r"en route to\s+([A-Z][A-Z ]{1,24}?)\s*\.")


def parse_cruisemapper(html: str, now_utc: datetime) -> tuple[dict, str]:
    """The position on a CruiseMapper ship page, dated from its 'last reported N minutes ago'."""
    m = _CM_POS.search(html)
    if not m:
        raise PageError("CruiseMapper's page had no position on it (the page may have changed).")
    lat, lon = float(m.group(1)), float(m.group(2))
    if abs(lat) > 90 or abs(lon) > 180 or (lat == 0 and lon == 0):
        raise PageError("CruiseMapper's page had a position that doesn't make sense.")
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    a = _CM_AGE.search(text)
    mins = 0
    if a:
        n = 1 if a.group(1).lower() in ("a", "an") else int(a.group(1))
        mins = n * {"minute": 1, "hour": 60, "day": 1440}[a.group(2).lower()]
    when = (now_utc - timedelta(minutes=mins)).replace(second=0, microsecond=0)
    d = _CM_DEST.search(text)
    fix = {"lat": round(lat, 5), "lon": round(lon, 5), "sog": None, "cog": None, "nav": None,
           "at": when.isoformat(timespec="seconds"), "src": "cruisemapper"}
    if mins >= 60:
        fix["rough"] = True   # "3 hours ago": the time is only good to the hour (see _keep)
    return fix, d.group(1).strip() if d else ""


def fetch_cruisemapper(url: str) -> tuple[dict, str]:
    if not url.startswith(CM_PREFIX):
        raise PageError("The ship's page has to be a CruiseMapper ship page.")
    log.info("trip check: reading %s", url)
    req = urllib.request.Request(url, headers={"User-Agent": CM_AGENT, "Accept": "text/html"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            html = r.read(1_500_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        raise PageError(f"CruiseMapper answered {exc.code}.")
    except (urllib.error.URLError, OSError) as exc:
        raise PageError(f"Couldn't reach CruiseMapper ({getattr(exc, 'reason', exc)}).")
    return parse_cruisemapper(html, datetime.now(timezone.utc))


_TRACK_LOCK = threading.Lock()   # the hourly check and positions sent from a phone both write the line


def _same_report(fixes: list, fix: dict) -> bool:
    """CruiseMapper showing an old report again while the ship is out of range. Its time, worked out from
    "3 hours ago", drifts from check to check, so it's matched by the exact spot. Only for those rough
    times: a docked ship heard minutes ago can sit at the very same spot, and that should move its time on."""
    return bool(fix.get("rough")) and any(f["lat"] == fix["lat"] and f["lon"] == fix["lon"] and f.get("src") == fix.get("src") for f in fixes[-30:])


def _keep(t: dict, fix: dict) -> None:
    """Add a position to the line. Same spot as last time: just move its time on. Speed from the last
    position when the page doesn't give one. One older than the newest (a phone's that came late, or the
    ship's own report behind a phone's) goes in its place in time."""
    fixes = t.setdefault("fixes", [])
    if _same_report(fixes, fix):
        return
    fix.pop("rough", None)
    if fixes and fix["at"] < fixes[-1]["at"]:
        i = len(fixes)
        while i and fixes[i - 1]["at"] > fix["at"]:
            i -= 1
        fixes.insert(i, fix)
        del fixes[:-TRACK_MAX]
        return
    prev = fixes[-1] if fixes else None
    if prev and prev["at"] == fix["at"]:
        return
    if prev and fix.get("sog") is None:
        try:
            hrs = (datetime.fromisoformat(fix["at"]) - datetime.fromisoformat(prev["at"])).total_seconds() / 3600
        except ValueError:
            hrs = 0
        if 0.1 <= hrs <= LIVE_HOURS:
            fix["sog"] = round(km((prev["lat"], prev["lon"]), (fix["lat"], fix["lon"])) / 1.852 / hrs, 1)
    if prev and km((prev["lat"], prev["lon"]), (fix["lat"], fix["lon"])) < 0.1:   # still there: keep when it got there
        prev.setdefault("since", prev["at"])
        prev.update(at=fix["at"], sog=fix["sog"] if fix.get("sog") is not None else prev.get("sog"))
        return
    fixes.append(fix)
    del fixes[:-TRACK_MAX]


def check_now(demo: bool, wait_seconds: float = 215) -> dict:   # a docked ship reports every 3 minutes
    """Read the ship's CruiseMapper page (AISStream as the backup) and keep what it says. Returns the saved track."""
    store = read_store(demo)
    cfg = config(store)
    tried = datetime.now(timezone.utc).isoformat(timespec="seconds")
    problems, fix, dest = [], None, ""
    if cfg.get("page_url"):
        try:
            fix, dest = fetch_cruisemapper(cfg["page_url"])
        except PageError as exc:
            problems.append(str(exc))
            log.warning("trip tracker: %s", exc)
    if fix is None and api_key(store) and cfg["mmsi"]:   # the backup needs the ship's MMSI
        try:
            fix, dest = fetch_position(api_key(store), cfg["mmsi"], wait_seconds)
            if fix:
                fix["src"] = "aisstream"
            else:
                problems.append("AISStream heard nothing from the ship.")
        except (AisError, OSError, ssl.SSLError) as exc:
            problems.append(str(exc))
            log.warning("trip tracker: %s", exc)
    if fix is None and not problems:
        problems.append("Add the ship's CruiseMapper page first.")
    with _TRACK_LOCK:   # read the line only now: a phone's position may have come in during the check
        t = read_track(demo)
        if t.get("mmsi") != cfg["mmsi"]:   # a different ship: put the old line aside (never thrown away) and start fresh
            if t.get("fixes") and t.get("mmsi"):
                _track_path(demo).with_name(f"trip-track-{t['mmsi']}.json").write_text(json.dumps(t))
            t = {"mmsi": cfg["mmsi"], "fixes": [], "destination": ""}
        t["last_try"] = tried
        t["last_error"] = None if fix else " ".join(problems)
        t["last_source"] = fix.get("src") if fix else None
        if dest:
            t["destination"] = dest
        if fix:
            _keep(t, fix)
        _write_track(demo, t)
    log.info("trip check: done (%s)", "position heard" if not t.get("last_error") else t["last_error"])
    return t


def add_fix(demo: bool, lat, lon, at=None, src: str = "phone") -> dict:
    """A position from outside the hourly check: a phone on board ("phone"), or typed in Settings ("hand")."""
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        raise ValueError("That isn't a latitude and longitude.")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        raise ValueError("That isn't a latitude and longitude.")
    now = datetime.now(timezone.utc)
    if at in (None, ""):
        when = now
    else:
        try:
            when = datetime.fromisoformat(str(at).strip().replace("Z", "+00:00"))
        except ValueError:
            raise ValueError("The time should look like 2026-11-24T14:30:00-05:00.")
        if when.tzinfo is None:
            raise ValueError("The time needs its time zone (like -05:00).")
    when = when.astimezone(timezone.utc)
    if when > now + timedelta(minutes=10) or when < now - timedelta(days=21):
        raise ValueError("That time is too far from now.")
    fix = {"lat": round(lat, 5), "lon": round(lon, 5), "sog": None, "cog": None, "nav": None,
           "at": when.isoformat(timespec="seconds"), "src": src if src in ("phone", "hand") else "phone"}
    with _TRACK_LOCK:
        t = read_track(demo)
        _keep(t, fix)
        _write_track(demo, t)
    log.info("trip: position from %s", fix["src"])
    return fix


PHONE_ENTITY = re.compile(r"^(device_tracker|person)\.[a-z0-9_]{1,80}$")
PHONE_MINUTES = 5          # how often to look at the phone's tracker in Home Assistant
PHONE_ACCURACY_M = 1500    # a rougher fix than this (cell towers, Wi-Fi guesses) isn't kept


def read_phone(settings, entity: str, demo: bool, http=None) -> Optional[dict]:
    """The phone's latest GPS position from Home Assistant (the companion app, or the iCloud / Find My
    integration), kept as a "phone" position when it's new. Returns the position kept, if any."""
    if not settings.ha_url or not settings.ha_token or not PHONE_ENTITY.match(entity or ""):
        return None
    import httpx
    client = http or httpx.Client(timeout=8)
    r = client.get(f"{settings.ha_url.rstrip('/')}/api/states/{entity}", headers={"Authorization": f"Bearer {settings.ha_token}"})
    r.raise_for_status()
    st = r.json()
    a = st.get("attributes") or {}
    lat, lon, acc = a.get("latitude"), a.get("longitude"), a.get("gps_accuracy")
    if lat is None or lon is None or (acc is not None and float(acc) > PHONE_ACCURACY_M):
        return None
    when = st.get("last_updated") or st.get("last_changed")
    try:
        when_dt = datetime.fromisoformat(str(when).replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None
    t = read_track(demo)
    if any(f.get("src") == "phone" and f["at"] >= when_dt.isoformat(timespec="seconds") for f in (t.get("fixes") or [])[-50:]):
        return None   # nothing newer than what we have
    if when_dt < datetime.now(timezone.utc) - timedelta(days=2):
        return None   # an old position (the phone has been off the air): not news
    return add_fix(demo, lat, lon, when_dt.isoformat(timespec="seconds"), "phone")


def in_window(now: datetime) -> bool:
    if WINDOW is None:
        return True
    return now.replace(hour=WINDOW[0], minute=0, second=0, microsecond=0) <= now <= now.replace(hour=WINDOW[1], minute=0, second=0, microsecond=0)


def next_check(now: datetime, rng=random) -> datetime:
    """The next check: about an hour on, up to 15 minutes either side of the hour, at least half an hour
    after `now`, and inside WINDOW when there is one."""
    base = now.replace(minute=0, second=0, microsecond=0)
    for i in range(1, 48):
        h = base + timedelta(hours=i)
        if WINDOW and not (WINDOW[0] <= h.hour <= WINDOW[1]):
            continue
        t = h + timedelta(minutes=rng.uniform(-JITTER_MIN, JITTER_MIN))
        if WINDOW:
            t = min(max(t, h.replace(hour=WINDOW[0])), h.replace(hour=WINDOW[1]))
        if t - now >= timedelta(minutes=30):
            return t.replace(microsecond=0)
    return base + timedelta(days=1)


class Checker:
    """Checks about once an hour, day and night, while the trip shows, in its own thread (never two at once)."""
    def __init__(self):
        self.running = False
        self.last = 0.0
        self.started = 0.0
        self.next_at: Optional[datetime] = None
        self.phone_at: Optional[datetime] = None   # when the phone's tracker was last looked at

    def busy(self) -> bool:
        """A check that has run over 6 minutes is stuck: let the next one start."""
        if self.running and time.time() - self.started > 360:
            log.warning("trip check: the last check never finished; starting over")
            self.running = False
        return self.running

    def tick(self, services) -> None:
        store = read_store(services.settings.demo)
        cfg = config(store)
        now = services.now()
        if cfg.get("phone_entity") and showing(cfg, now.date()) and (self.phone_at is None or now - self.phone_at >= timedelta(minutes=PHONE_MINUTES)):
            self.phone_at = now
            try:
                read_phone(services.settings, cfg["phone_entity"], services.settings.demo)
            except Exception as exc:   # never let the phone hold up the ship's own check
                log.warning("trip: couldn't read the phone from Home Assistant: %s", exc)
        if self.busy():
            return
        if flight_ready(cfg):   # flying home: the ship's done; ask the ADS-B feeds where the plane is instead
            flight_live.POLLER.tick(cfg["flight"], now, services.settings.demo, airports())
            for fx, _leg in _also_flights(cfg["flight"], now, services.settings.demo):
                flight_live.poller(fx["slot"]).tick(fx, now, services.settings.demo, airports())
        if flight_ready(cfg) or not showing(cfg, now.date()) or not (cfg.get("page_url") or api_key(store)):
            self.next_at = None
            return
        if self.next_at is None:   # just started: check now (with a WINDOW, wait for morning)
            self.next_at = now if in_window(now) else next_check(now)
        if now < self.next_at:
            return
        self.next_at = next_check(now)
        log.info("trip check: next one at %s", self.next_at.strftime("%-I:%M %p"))
        self.kick(services.settings.demo)

    def kick(self, demo: bool) -> None:
        if self.busy():
            return
        self.running, self.last, self.started = True, time.time(), time.time()

        def run():
            try:
                check_now(demo)
            except Exception:
                log.exception("trip tracker check failed")
            finally:
                self.running = False
        threading.Thread(target=run, daemon=True, name="trip-check").start()


CHECKER = Checker()


# ---------------- where the ship is, in words ----------------

def km(a: tuple, b: tuple) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(min(1, math.sqrt(h)))


def nearest_port(lat: float, lon: float) -> tuple[Optional[tuple], float]:
    best, bd = None, 1e9
    for p in PORTS:
        d = km((lat, lon), (p[3], p[4]))
        if d < bd:
            best, bd = p, d
    return best, bd


def xy(lat: float, lon: float) -> list:
    return [round((lon - MAP["lon0"]) * MAP["k"] * MAP["s"], 1), round((MAP["lat1"] - lat) * MAP["s"], 1)]


def _port_view(key: str) -> Optional[dict]:
    p = PORT_BY_KEY.get(key)
    return {"key": p[0], "name": p[1], "place": p[2], "lat": p[3], "lon": p[4], "xy": xy(p[3], p[4])} if p else None


def _dt(day: str, hhmm: str, tz) -> Optional[datetime]:
    if not day or not hhmm:
        return None
    try:
        return datetime.fromisoformat(f"{day}T{hhmm}").replace(tzinfo=tz)
    except ValueError:
        return None


def _clock(hhmm: str) -> str:
    try:
        h, m = map(int, hhmm.split(":"))
    except ValueError:
        return hhmm
    return f"{h % 12 or 12}{':%02d' % m if m else ''} {'AM' if h < 12 else 'PM'}"


DOW = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
DOW_LONG = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _days(cfg: dict) -> list[dict]:
    """The itinerary as one row per day from the first port day to the last (missing days = at sea)."""
    rows = [r for r in cfg["ports"] if r["day"]]
    if not rows:
        return []
    try:
        first, last = date.fromisoformat(rows[0]["day"]), date.fromisoformat(rows[-1]["day"])
    except ValueError:
        return []
    by_day: dict = {}
    for r in rows:
        by_day.setdefault(r["day"], []).append(r)
    out, d = [], first
    while d <= last and len(out) < 40:
        for r in by_day.get(d.isoformat()) or [{"day": d.isoformat(), "port": "", "arrive": "", "depart": "", "note": ""}]:
            out.append(dict(r, dow=DOW[d.weekday()], date_label=f"{DOW[d.weekday()]} {MONTHS[d.month - 1]} {d.day}",
                            port_view=_port_view(r["port"]) if r["port"] else None))
        d += timedelta(days=1)
    return out


def estimate(days: list[dict], now: datetime) -> Optional[dict]:
    """Where the itinerary says the ship is now: in a port, or between two ports (along the likely sea route, by time)."""
    stops = []
    for r in days:
        pv = r["port_view"]
        if not pv:
            continue
        a = _dt(r["day"], r["arrive"] or "07:00", now.tzinfo) if r["arrive"] or r["depart"] else None
        dep = _dt(r["day"], r["depart"] or "17:00", now.tzinfo) if r["arrive"] or r["depart"] else None
        if r["arrive"] and not r["depart"]:
            dep = None
        if r["depart"] and not r["arrive"]:
            a = None
        stops.append((pv, a, dep))
    if not stops:
        return None
    for i, (pv, a, dep) in enumerate(stops):
        if (a is None or a <= now) and (dep is None or now <= dep) and (a or dep):
            if (a is None and now.date() != dep.date()) or (dep is None and now.date() != a.date()):
                continue   # the first port counts from that morning, the last one until that night
            return {"lat": pv["lat"], "lon": pv["lon"], "in_port": pv}
        if i + 1 < len(stops) and dep and stops[i + 1][1] and dep < now < stops[i + 1][1]:
            nxt, arr = stops[i + 1][0], stops[i + 1][1]
            f = (now - dep) / (arr - dep)   # along the likely way by sea, not straight across the land
            path = searoute.route(tuple(pv["xy"]), tuple(nxt["xy"]), searoute.PORT_TRIM, searoute.PORT_TRIM)
            la, lo = searoute.latlon(searoute.along(path, f))
            return {"lat": round(la, 4), "lon": round(lo, 4), "in_port": None}
    return None


def _ago(minutes: float) -> str:
    if minutes < 2:
        return "just now"
    if minutes < 60:
        return f"{int(minutes)} min ago"
    h = minutes / 60
    if h < 24:
        return f"{int(h)} hr ago" if h >= 1.5 else "an hour ago"
    return f"{int(h // 24)} day{'s' if h >= 48 else ''} ago"


def view(cfg: dict, track: dict, now: datetime, demo: bool = False, house: Optional[tuple] = None) -> dict:
    """What the frame draws: the ship, the line sailed, the ports, and a sentence or two.
    house: (lat, lon) of the house (the weather location), for "How far is Mom?"."""
    if flight_ready(cfg):
        return flight_view(cfg, now, demo)
    days = _days(cfg)
    today = now.date().isoformat()
    fixes = track.get("fixes") or []
    last = fixes[-1] if fixes else None
    age_min = None
    if last:
        try:
            age_min = (now - datetime.fromisoformat(last["at"])).total_seconds() / 60
        except ValueError:
            age_min = None
    live = last is not None and age_min is not None and age_min <= LIVE_HOURS * 60
    plan = estimate(days, now)   # where the itinerary says the ship is
    planned = plan if live else None
    # Not live, but heard in the last day and the itinerary doesn't put the ship in a port: show where it was
    # last heard (not a guess across the map). In port by the itinerary: show the port.
    recent = last is not None and age_min is not None and age_min <= 24 * 60 and not (plan and plan["in_port"])
    est = None if live or recent else plan

    ship = None
    in_port = None
    if live:
        p, d = nearest_port(last["lat"], last["lon"])
        stopped = (last.get("sog") is not None and last["sog"] < 1.5) or last.get("nav") in (1, 5) \
            or (last.get("sog") is None and planned is not None and planned["in_port"] is not None
                and planned["in_port"]["key"] == p[0])   # no speed given: in port if the itinerary agrees
        if p and d <= IN_PORT_KM and stopped:
            in_port = _port_view(p[0])
        ship = {"lat": last["lat"], "lon": last["lon"], "xy": xy(last["lat"], last["lon"]), "estimated": False,
                "sog": last.get("sog"), "cog": last.get("cog"), "heard": _ago(age_min), "at": last["at"]}
    elif recent:
        ship = {"lat": last["lat"], "lon": last["lon"], "xy": xy(last["lat"], last["lon"]), "estimated": False, "stale": True,
                "sog": last.get("sog"), "cog": last.get("cog"), "heard": _ago(age_min), "at": last["at"]}
    if ship and last and not ship["estimated"]:
        ship["src"] = last.get("src")
    elif est:
        in_port = est["in_port"]
        ship = {"lat": est["lat"], "lon": est["lon"], "xy": xy(est["lat"], est["lon"]), "estimated": True,
                "heard": _ago(age_min) if age_min is not None else None, "at": last["at"] if last else None}
    elif last:   # an old position and nothing to estimate from: show it as it was
        ship = {"lat": last["lat"], "lon": last["lon"], "xy": xy(last["lat"], last["lon"]), "estimated": True,
                "heard": _ago(age_min) if age_min is not None else None, "at": last["at"]}

    # which day of the trip, and what's next
    first_day = days[0]["day"] if days else cfg["show_from"]
    last_day = days[-1]["day"] if days else cfg["show_until"]
    before = today < first_day
    after = today > last_day
    nxt = None
    for r in days:
        if r["port_view"] and (r["day"] > today or (r["day"] == today and r["arrive"] and now.strftime("%H:%M") < r["arrive"])):
            nxt = r
            break
    today_row = next((r for r in days if r["day"] == today), None)

    if in_port:
        headline = f"In port · {in_port['name']}"
        sub = in_port["place"]
        if today_row and today_row["port"] == in_port["key"] and today_row["depart"]:
            sub += f" · sails {_clock(today_row['depart'])}"
    elif ship:
        headline = "At sea"
        sub = f"on the way to {nxt['port_view']['name']}" if nxt else (f"heading for {track['destination'].title()}" if track.get("destination") else "")
    else:
        headline = "Waiting for the ship’s position"
        sub = "Add the AISStream key in Settings" if not track.get("last_try") else "No position heard yet"
    if before and not in_port:
        boards = days[0] if days else None
        headline = f"Sails {DOW_LONG[date.fromisoformat(first_day).weekday()]}" if days else headline
        if boards and boards["port_view"]:
            sub = f"from {boards['port_view']['name']}" + (f" at {_clock(boards['depart'])}" if boards["depart"] else "")

    guess = _guess(ship, nxt, age_min, now) if ship and ship.get("stale") and not in_port else None

    try:
        home_day = date.fromisoformat(last_day)
        left = (home_day - now.date()).days
        home = "Home today" if left == 0 else "Home tomorrow" if left == 1 else f"Home in {left} days" if left > 1 else "Home"
    except ValueError:
        home = ""

    return {
        "name": cfg["name"], "traveler": cfg["traveler"], "ship_name": cfg["ship"],
        "map": {"w": round((MAP["lon1"] - MAP["lon0"]) * MAP["k"] * MAP["s"], 1), "h": round((MAP["lat1"] - MAP["lat0"]) * MAP["s"], 1)},
        "ship": ship, "in_port": in_port, "headline": headline, "sub": sub, "home": home,
        "before": before, "after": after,
        "track": [xy(f["lat"], f["lon"]) for f in fixes[-600:]],
        "moves": [{"xy": xy(f["lat"], f["lon"]), "at": f["at"], "since": f.get("since", f["at"])} for f in fixes[-600:]],   # for replaying the trip
        "ahead": [[round(a, 1), round(b, 1)] for a, b in searoute.route(tuple(ship["xy"]), tuple(nxt["port_view"]["xy"]))]
        if ship and nxt and not in_port else None,   # the likely way to the next port, by sea
        "next": {"name": nxt["port_view"]["name"], "xy": nxt["port_view"]["xy"], "date_label": nxt["date_label"],
                 "arrive": _clock(nxt["arrive"]) if nxt["arrive"] else ""} if nxt else None,
        "days": [{"day": r["day"], "date_label": r["date_label"], "dow": r["dow"], "today": r["day"] == today, "past": r["day"] < today,
                  "port": r["port_view"]["name"] if r["port_view"] else (r["port"] if r["port"] and r["port"] not in PORT_BY_KEY else "At sea"),
                  "place": r["port_view"]["place"] if r["port_view"] else "",
                  "xy": r["port_view"]["xy"] if r["port_view"] else None,
                  "hours": " – ".join(x for x in (_clock(r["arrive"]) if r["arrive"] else "", _clock(r["depart"]) if r["depart"] else "") if x)
                  if r["arrive"] and r["depart"] else (f"sails {_clock(r['depart'])}" if r["depart"] else f"arrives {_clock(r['arrive'])}" if r["arrive"] else ""),
                  "note": r["note"]} for r in days],
        "heard": ship.get("heard") if ship else None,
        "estimated": bool(ship and ship["estimated"]),
        "far": far_from_home(house, ship),
        "guess": guess,
    }


def _great_circle(a: tuple, b: tuple, k: float) -> tuple:
    """The point a fraction k of the way from a to b on the shortest path over the globe (lat, lon)."""
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    d = 2 * math.asin(math.sqrt(math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2))
    if d == 0:
        return a
    A, B = math.sin((1 - k) * d) / math.sin(d), math.sin(k * d) / math.sin(d)
    x = A * math.cos(la1) * math.cos(lo1) + B * math.cos(la2) * math.cos(lo2)
    y = A * math.cos(la1) * math.sin(lo1) + B * math.cos(la2) * math.sin(lo2)
    z = A * math.sin(la1) + B * math.sin(la2)
    return math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))


def _clock_dt(d: datetime) -> str:
    return d.strftime("%I:%M %p").lstrip("0")


def _flight_status(phase: str, lv: Optional[dict], sched: datetime, eta: datetime) -> str:
    """The board's status flaps: Scheduled / At the gate / Taxiing / On time / Late 12 min / Early 5 min / Landed."""
    if lv and lv.get("status"):
        return lv["status"]
    if not lv:
        if phase == "before" and eta > sched:
            return "Delayed"
        return "Scheduled" if phase == "before" else "In the air" if phase == "flying" else "Arriving"
    late = round((eta - sched).total_seconds() / 60)
    return "On time" if abs(late) < 5 else f"Late {late} min" if late > 0 else f"Early {-late} min"


def _plane_angle(track: float, here: tuple) -> float:
    """The heading the plane reports, turned to the map (north is up; the map squeezes east-west a little)."""
    t = math.radians(track)
    return math.degrees(math.atan2(math.sin(t) * MAP["k"] / math.cos(math.radians(here[0])), math.cos(t)))


def _also_view(fx: dict, leg: tuple, cfg: dict, now: datetime, demo: bool, ports: dict) -> dict:
    """Another flight on the map and the board. With its schedule (legs), worked out just like the flight home
    (live once heard, else the schedule); with no schedule, only once the live feeds hear it."""
    out = {"who": fx["who"], "number": fx["number"], "callsign": fx["slot"], "live": False, "plane": None, "angle": 0,
           "trail": [], "ahead": [], "phase": "waiting", "status": "Not heard yet", "lands": None, "lands_label": "",
           "from": fx["from"], "to": fx["to"], "leg": leg[0], "legs": leg[1], "route": [],
           "from_name": ports[fx["from"]][0], "to_name": ports[fx["to"]][0], "departs_label": "", "leave": None, "leave_label": "",
           "sched_lands_label": "", "drive_min": fx["drive_min"], "curb_min": fx["curb_min"], "next": None}
    nl = fx.get("next_leg")
    if nl:   # a stop on the way: the next leg, for the board
        nd = _local_dt(nl["departs"]).replace(tzinfo=now.tzinfo)
        out["next"] = {"from": nl["from"], "to": nl["to"], "to_name": ports[nl["to"]][0], "departs": nd.isoformat(),
                       "departs_label": _clock_dt(nd), "lands_label": _clock_dt(_local_dt(nl["lands"]).replace(tzinfo=now.tzinfo))}
    st = flight_live.state_for(fx, demo)
    if not fx.get("sched") and not st.get("fixes"):
        return out
    v = flight_view(dict(cfg, flight=fx), now, demo)["flight"]
    if not fx.get("sched") and not v["live"]:
        return out
    trail, ahead = v["trail"], v["ahead"]
    if not v["live"]:   # by the schedule: solid as far as the clock says, dashed the whole way
        n = len(v["route"]) - 1
        trail = v["route"][:int(v["frac"] * n) + 1] + [v["plane"]] if v["frac"] > 0 else []
        ahead = v["route"] if v["phase"] != "landed" else []
    elif v["phase"] == "landed":
        ahead = []
    out.update(live=v["live"], plane=v["plane"], angle=v["angle"], trail=trail, ahead=ahead, phase=v["phase"],
               status=v["status"], lands=v["lands"], lands_label=v["lands_label"], route=v["route"],
               from_xy=v["from"]["xy"], to_xy=v["to"]["xy"], to_name=v["to"]["name"], departs_label=v["departs_label"],
               leave=v["leave"], leave_label=v["leave_label"], sched_lands_label=v["sched_lands_label"])
    return out


def flight_view(cfg: dict, now: datetime, demo: bool = False) -> dict:
    """The flight home: the plane where the ADS-B feeds last heard it (app/flight_live.py), or, until they
    hear it, where the schedule puts it; and the times to count down to (landing, and leaving the house)."""
    f = cfg["flight"]
    tz = now.tzinfo
    dep, sched = _local_dt(f["departs"]).replace(tzinfo=tz), _local_dt(f["lands"]).replace(tzinfo=tz)
    ports = airports()
    a, b = ports[f["from"]], ports[f["to"]]
    pa, pb = (a[1], a[2]), (b[1], b[2])
    route = [xy(*_great_circle(pa, pb, i / 40)) for i in range(41)]
    miles_all = km(pa, pb) * 0.621371
    st = flight_live.state_for(f, demo)
    lv = flight_live.live(f, st, now, ports) if flight_live.callsign(f["number"]) else None
    trail, ahead, live_note = [], [], None
    if lv:
        lands = datetime.fromisoformat(lv["eta"]).astimezone(tz)
        phase = lv["phase"]
        here = lv["here"]
        frac = max(0.0, min(1.0, 1 - lv["to_go_km"] / max(km(pa, pb), 1)))
        trail = [xy(x["lat"], x["lon"]) for x in lv["fixes"] if not x.get("ground") or km((x["lat"], x["lon"]), pa) > 12]
        if phase == "flying":
            trail = [xy(*pa)] + trail + [xy(*here)]
            ahead = [xy(*_great_circle(here, pb, i / 20)) for i in range(21)]
        elif phase == "landed":
            trail = [xy(*pa)] + trail + [xy(*pb)]
        heard = flight_live.ago(lv["age"])
        live_note = f"live · heard {heard} · {st.get('src') or 'ADS-B'}"
    elif flight_live.callsign(f["number"]) and flight_live.delayed(f, st, now):
        # past take-off and the feeds have never heard it: still on the ground, so landing slides back
        lands, frac, phase, here = now + (sched - dep), 0.0, "before", pa
    else:
        lands = sched
        frac = max(0.0, min(1.0, (now - dep).total_seconds() / (lands - dep).total_seconds()))
        phase = "before" if now < dep else "landed" if now >= lands else "flying"
        here = _great_circle(pa, pb, frac)
    leave = lands + timedelta(minutes=f["curb_min"] - f["drive_min"])
    if lv and lv.get("track") is not None and phase == "flying":
        # the heading the plane reports, turned to the map (north is up; the map squeezes east-west a little)
        t = math.radians(lv["track"])
        angle = math.degrees(math.atan2(math.sin(t) * MAP["k"] / math.cos(math.radians(here[0])), math.cos(t)))
    else:
        g0, g1 = _great_circle(pa, pb, max(0.0, frac - 0.01)), _great_circle(pa, pb, min(1.0, frac + 0.01))
        p0, p1 = xy(*g0), xy(*g1)
        angle = math.degrees(math.atan2(p1[0] - p0[0], p0[1] - p1[1]))   # 0 = up the map
    miles_left = int(round((lv["to_go_km"] * 0.621371) if lv else miles_all * (1 - frac), -1)) if phase != "landed" else 0
    label = f["number"] or "the flight"
    when = "today" if dep.date() == now.date() else DOW_LONG[dep.weekday()]
    if phase == "before":
        late = now > dep
        headline = ("Flying home tonight" if dep.hour >= 17 else "Flying home today") if dep.date() == now.date() else f"Flying home {when}"
        sub = (f"{label} hasn't left {a[0]} yet · was due out at {_clock_dt(dep)}" if late
               else f"{label} takes off from {a[0]} at {_clock_dt(dep)}")
    elif phase == "flying":
        up = f" · {lv['alt']:,} ft · {round((lv.get('gs') or 0) * 1.15078):,} mph" if lv and lv.get("alt") else ""
        headline, sub = "In the air", f"about {miles_left:,} miles to {b[0]}{up} · lands {_clock_dt(lands)}"
    elif lv:
        headline, sub = f"Landed in {b[0]}", f"{label} touched down at {_clock_dt(lands)}"
    else:
        headline, sub = f"Should be in {b[0]}", f"{label} was due to land at {_clock_dt(lands)}"
    return {
        "mode": "flight", "name": cfg["name"], "traveler": cfg["traveler"], "ship_name": label,
        "map": {"w": round((MAP["lon1"] - MAP["lon0"]) * MAP["k"] * MAP["s"], 1),
                "h": round((MAP["lat1"] - MAP["lat0"]) * MAP["s"] + NORTH_MAP_H, 1), "y0": -NORTH_MAP_H},
        "headline": headline, "sub": sub, "home": f"Lands {_clock_dt(lands)}",
        "ship": None, "in_port": None, "before": phase == "before", "after": False, "track": [], "moves": [], "ahead": None,
        "next": None, "days": [], "heard": None, "estimated": False, "far": None, "guess": None,
        "flight": {
            "number": f["number"], "phase": phase, "frac": round(frac, 4),
            "from": {"code": f["from"], "name": a[0], "xy": xy(*pa)}, "to": {"code": f["to"], "name": b[0], "xy": xy(*pb)},
            "route": route, "plane": xy(*here), "angle": round(angle, 1), "miles": int(round(miles_all, -1)), "miles_left": miles_left,
            "departs": dep.isoformat(), "lands": lands.isoformat(), "leave": leave.isoformat(),
            "departs_label": _clock_dt(dep), "lands_label": _clock_dt(lands), "leave_label": _clock_dt(leave),
            "sched_lands_label": _clock_dt(sched), "status": _flight_status(phase, lv, sched, lands),
            # live: the line really flown (trail) and the rest of the way from where it is now (ahead)
            "live": bool(lv), "live_note": live_note, "trail": trail, "ahead": ahead,
            "callsign": flight_live.callsign(f["number"]),
            "drive_min": f["drive_min"], "curb_min": f["curb_min"],
            # from 2 hours before take-off to 1 hour after landing the frame stays awake on the flight (no night screen)
            "awake": flight_awake(cfg, now), "stay_awake": f["stay_awake"],
            # other flights on the same route, from the live feeds only
            "also": [_also_view(fx, leg, cfg, now, demo, ports) for fx, leg in _also_flights(f, now, demo)],
        },
    }


GUESS_KNOTS = (6.0, 22.0)   # cruise ships sail between these


def _guess(ship: dict, nxt: Optional[dict], age_min: Optional[float], now: datetime) -> Optional[dict]:
    """Where the ship probably is now, when it hasn't been heard for a while: from where it was last heard,
    along the likely way to the next port, at the speed that gets it there on time (6 to 22 knots).
    It stops short of the port: arriving is for a real position or the itinerary to say."""
    if not nxt or age_min is None or age_min < 30:
        return None
    path = searoute.route(tuple(ship["xy"]), tuple(nxt["port_view"]["xy"]))
    ll = [searoute.latlon(p) for p in path]
    dist = sum(km(ll[i - 1], ll[i]) for i in range(1, len(ll)))
    if dist < 5:
        return None
    arrive = _dt(nxt["day"], nxt["arrive"], now.tzinfo) if nxt.get("arrive") else None
    try:
        heard = datetime.fromisoformat(ship["at"])
    except (TypeError, ValueError):
        return None
    hrs = (arrive - heard).total_seconds() / 3600 if arrive else 0
    kn = dist / 1.852 / hrs if hrs > 0.5 else 17.0
    kn = max(GUESS_KNOTS[0], min(GUESS_KNOTS[1], kn))
    p = searoute.along(path, min(0.95, kn * 1.852 * age_min / 60 / dist))
    return {"xy": [round(p[0], 1), round(p[1], 1)], "knots": round(kn)}


def far_from_home(house: Optional[tuple], ship: Optional[dict]) -> Optional[dict]:
    """The house on the map and how far the ship is from it, in miles as the crow flies (nearest 10)."""
    if not ship or not house or house[0] is None or house[1] is None:
        return None
    miles = km(house, (ship["lat"], ship["lon"])) * 0.621371
    return {"xy": xy(house[0], house[1]), "miles": int(round(miles, -1)) if miles >= 20 else int(round(miles))}


def frame_view(services) -> Optional[dict]:
    """The trip for /api/frame, or None when it isn't showing today."""
    demo = services.settings.demo
    cfg = config(read_store(demo))
    now = services.now()
    if not showing(cfg, now.date()) and not flight_awake(cfg, now):   # a night kept awake runs past midnight
        return None
    return view(cfg, read_track(demo), now, demo, (services.settings.latitude, services.settings.longitude))


# ---------------- Settings > Cruise ship tracker ----------------

def export(cfg: dict, track: dict) -> dict:
    """The whole route as GeoJSON: one line, every position (with its time and since when the ship sat
    there), and the ports of call. For drawing the trip later."""
    fixes = track.get("fixes") or []
    feats = [{"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[f["lon"], f["lat"]] for f in fixes]},
              "properties": {"kind": "route", "ship": cfg["ship"], "mmsi": cfg["mmsi"], "traveler": cfg["traveler"],
                             "from": fixes[0].get("since", fixes[0]["at"]) if fixes else None, "to": fixes[-1]["at"] if fixes else None}}]
    for f in fixes:
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [f["lon"], f["lat"]]},
                      "properties": {"kind": "position", "at": f["at"], "since": f.get("since", f["at"]), "knots": f.get("sog"),
                                     "course": f.get("cog"), "source": f.get("src") or "aisstream"}})
    for r in cfg["ports"]:
        p = PORT_BY_KEY.get(r["port"])
        if p:
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [p[4], p[3]]},
                          "properties": {"kind": "port", "name": p[1], "place": p[2], "day": r["day"], "arrive": r["arrive"],
                                         "depart": r["depart"], "note": r["note"]}})
    return {"type": "FeatureCollection", "name": cfg["name"], "features": feats}


def export_csv(track: dict) -> str:
    rows = ["at_utc,since_utc,lat,lon,knots,course,source"]
    for f in track.get("fixes") or []:
        rows.append(",".join("" if v is None else str(v) for v in (f["at"], f.get("since", f["at"]), f["lat"], f["lon"],
                                                                      f.get("sog"), f.get("cog"), f.get("src") or "aisstream")))
    return "\n".join(rows) + "\n"


def _export_name(cfg: dict) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", f"{cfg['traveler']} {cfg['ship']} {cfg['show_from']}").strip("-")


def make_routers(require_admin, svc):
    admin = APIRouter(prefix="/api/admin/trip", dependencies=[Depends(require_admin)])

    def settings_view(s) -> dict:
        demo = s.settings.demo
        store = read_store(demo)
        cfg = config(store)
        t = read_track(demo)
        fixes = t.get("fixes") or []
        now = s.now()
        last = fixes[-1] if fixes else None
        return {**cfg, "key_set": bool(api_key(store)), "showing": showing(cfg, now.date()),
                "airports": [{"code": k, "name": v[0]} for k, v in sorted(airports().items())],
                "ports_list": [{"key": p[0], "name": p[1], "place": p[2]} for p in PORTS],
                "last_fix": last, "last_try": t.get("last_try"), "last_error": t.get("last_error"),
                "destination": t.get("destination") or "", "fixes": len(fixes), "checking": CHECKER.busy(),
                "last_source": t.get("last_source"),
                "next_check": CHECKER.next_at.isoformat() if CHECKER.next_at else None,
                "preview": view(cfg, t, now, demo)}

    @admin.get("")
    def get_trip(s=Depends(svc)):
        return settings_view(s)

    @admin.put("")
    def put_trip(body: dict, request: Request, s=Depends(svc)):
        demo = s.settings.demo
        store = read_store(demo)
        cur = config(store)
        new = dict(cur)
        for k in ("name", "traveler", "ship"):
            if k in body:
                v = str(body[k] or "").strip()[:60]
                if not v:
                    raise HTTPException(400, f"The {'trip name' if k == 'name' else k} can't be empty.")
                new[k] = v
        if "mmsi" in body:
            v = str(body["mmsi"] or "").strip()
            if v and not (v.isdigit() and len(v) == 9):
                raise HTTPException(400, "The ship’s MMSI is 9 digits. It’s on the ship’s page on CruiseMapper or VesselFinder.")
            new["mmsi"] = v
        if "phone_entity" in body:
            v = str(body["phone_entity"] or "").strip().lower()
            if v and not PHONE_ENTITY.match(v):
                raise HTTPException(400, "The phone’s tracker looks like device_tracker.travelers_iphone or person.traveler (from Home Assistant).")
            new["phone_entity"] = v
        if "page_url" in body:
            v = str(body["page_url"] or "").strip()
            if v and not (v.startswith(CM_PREFIX) and len(v) < 200):
                raise HTTPException(400, "The ship’s page is its CruiseMapper page, starting " + CM_PREFIX)
            new["page_url"] = v
        for k in ("show_from", "show_until"):
            if k in body:
                try:
                    new[k] = date.fromisoformat(str(body[k])).isoformat()
                except ValueError:
                    raise HTTPException(400, "Pick the dates the frame shows the trip.")
        if new["show_from"] > new["show_until"]:
            raise HTTPException(400, "The trip can’t stop showing before it starts.")
        if "check_minutes" in body:
            try:
                new["check_minutes"] = max(5, min(60, int(body["check_minutes"])))
            except (TypeError, ValueError):
                raise HTTPException(400, "Check every: a number of minutes.")
        if "ports" in body:
            rows = []
            for r in body["ports"] or []:
                r = _clean_row(r)
                try:
                    date.fromisoformat(r["day"])
                except ValueError:
                    raise HTTPException(400, "Each port of call needs a date.")
                for t in ("arrive", "depart"):
                    if r[t] and not (len(r[t]) == 5 and r[t][2] == ":" and r[t].replace(":", "").isdigit()):
                        raise HTTPException(400, f"{r['day']}: times look like 07:00.")
                rows.append(r)
            new["ports"] = sorted(rows, key=lambda r: (r["day"], r["arrive"] or r["depart"] or ""))
        if "flight" in body:
            fl = clean_flight(body["flight"])
            if fl["on"] and not flight_ready({"flight": fl}):
                raise HTTPException(400, "The flight needs a take-off time and a landing time after it.")
            new["flight"] = fl
        store["trip"] = new
        if "aisstream_key" in body:
            k = str(body["aisstream_key"] or "").strip()
            sec = store.setdefault("secrets", {})
            if k:
                sec["aisstream_key"] = k
            elif body.get("clear_key"):
                sec.pop("aisstream_key", None)
        write_store(store, demo)
        from .main import _payload_cache
        _payload_cache["at"] = 0.0   # the frame sees the change on its next poll
        if showing(new, s.now().date()) and not flight_ready(new) and (new.get("page_url") or api_key(store)):
            CHECKER.kick(demo)
        return settings_view(s)

    @admin.get("/export.geojson")
    def get_export(s=Depends(svc)):
        demo = s.settings.demo
        cfg = config(read_store(demo))
        return Response(json.dumps(export(cfg, read_track(demo)), indent=1), media_type="application/geo+json",
                        headers={"Content-Disposition": f'attachment; filename="{_export_name(cfg)}.geojson"'})

    @admin.get("/export.csv")
    def get_export_csv(s=Depends(svc)):
        demo = s.settings.demo
        cfg = config(read_store(demo))
        return Response(export_csv(read_track(demo)), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{_export_name(cfg)}.csv"'})

    @admin.post("/feed-test")
    def post_feed_test(body: Optional[dict] = None, s=Depends(svc)):
        """Settings: does the key get anything at all? (every ship near Miami for 25 s, no ship filter;
        or {"mmsi": [...], "seconds": n} to try the ship filter on ships we know are on the air)"""
        body = body or {}
        mm = [str(x) for x in (body.get("mmsi") or []) if str(x).isdigit()][:10] or None
        secs = max(5, min(240, float(body.get("seconds") or 25)))
        try:
            return feed_test(api_key(read_store(s.settings.demo)), secs, mmsi=mm)
        except (AisError, OSError, ssl.SSLError) as exc:
            raise HTTPException(502, str(exc))

    @admin.post("/fix")
    def post_fix(body: dict, s=Depends(svc)):
        """Settings: a position typed in by hand (seen on a tracking site, or sent by text)."""
        try:
            add_fix(s.settings.demo, body.get("lat"), body.get("lon"), body.get("at"), "hand")
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        return settings_view(s)

    @admin.post("/check")
    def post_check(s=Depends(svc)):
        demo = s.settings.demo
        store = read_store(demo)
        if not (config(store).get("page_url") or api_key(store)):
            raise HTTPException(400, "Add the ship’s CruiseMapper page first.")
        CHECKER.kick(demo)
        return settings_view(s)

    return admin
