"""The flight home, live: where the plane really is, from the free ADS-B feeds.

Every airliner broadcasts its position, height and speed (ADS-B). Volunteer receivers pass them to open
feeds that answer by callsign: adsb.lol (open data, ODbL) and adsb.fi (open data, for personal use) as
the backup. While the flight's window is open (an hour before take-off to 90 minutes after landing), the
frame asks about once a minute, as "Doorpost". Only the flight's public position is fetched.

The callsign is the airline's ICAO code plus the flight number: "WN 3520" flies as SWA3520.
Positions are kept in data/flight-live.json, set aside when the flight or its date changes."""
from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Optional

from .config import DATA_DIR

log = logging.getLogger(__name__)

SOURCES = [("adsb.lol", "https://api.adsb.lol/v2/callsign/{cs}"),
           ("adsb.fi", "https://opendata.adsb.fi/api/v2/callsign/{cs}")]
AGENT = "Doorpost/2.0 (home photo frame; one flight, once a minute)"
EVERY_S = 60
BEFORE = timedelta(hours=1)        # start asking this long before take-off
AFTER = timedelta(minutes=90)      # ...and stop this long after the (estimated) landing
GRACE = timedelta(minutes=10)      # past take-off with nothing heard for this long: call it delayed
LATE_MAX = timedelta(hours=6)      # ...for up to this long; after that, back to the schedule
FRESH_MIN = 10                     # a position newer than this is live
KEEP = 600                         # positions kept (10 hours at one a minute)
AT_AIRPORT_KM = 12                 # on the ground this close to an airport = at that airport
LOST_KM, LOST_FT, LOST_MIN = 40, 5000, 5   # last heard this close, this low, then this long quiet: landed

# IATA airline code (what a boarding pass says) -> ICAO (what the plane says on the radio)
AIRLINES = {"WN": "SWA", "AA": "AAL", "DL": "DAL", "UA": "UAL", "B6": "JBU", "AS": "ASA", "NK": "NKS",
            "F9": "FFT", "G4": "AAY", "SY": "SCX", "MX": "MXY", "HA": "HAL", "AC": "ACA", "WS": "WJA",
            "QX": "QXE", "OO": "SKW", "YX": "RPA", "9E": "EDV", "MQ": "ENY", "OH": "JIA", "ZW": "AWI",
            "BA": "BAW", "AF": "AFR", "LH": "DLH", "KL": "KLM", "VS": "VIR", "AM": "AMX", "CM": "CMP"}


def callsign(number: str) -> str:
    """'WN 3520' -> 'SWA3520'; 'SWA3520' stays; '' or a number we can't read -> ''."""
    s = re.sub(r"[^A-Z0-9]", "", str(number or "").upper())
    m = re.fullmatch(r"([A-Z]{3})(\d{1,4}[A-Z]?)", s)
    if m and m.group(1) not in AIRLINES:   # already an ICAO callsign (three letters)
        return m.group(1) + m.group(2).lstrip("0")
    m = re.fullmatch(r"([A-Z0-9]{2})(\d{1,4}[A-Z]?)", s)
    if m and m.group(1) in AIRLINES:
        return AIRLINES[m.group(1)] + m.group(2).lstrip("0")
    return ""


def _km(a: tuple, b: tuple) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371.0 * 2 * math.asin(min(1.0, math.sqrt(h)))


# ---------------- reading the feeds ----------------

def parse(body: dict, cs: str, now_utc: datetime) -> Optional[dict]:
    """The freshest aircraft in a feed's answer that flies as cs, as one position."""
    best = None
    for a in body.get("ac") or []:
        if str(a.get("flight") or "").strip().upper() != cs or a.get("lat") is None or a.get("lon") is None:
            continue
        seen = float(a.get("seen_pos") if a.get("seen_pos") is not None else a.get("seen") or 0)
        if best is None or seen < best[0]:
            best = (seen, a)
    if not best:
        return None
    seen, a = best
    alt = a.get("alt_baro")
    ground = alt == "ground"
    try:
        alt = 0 if ground else int(alt if alt is not None else a.get("alt_geom") or 0)
    except (TypeError, ValueError):
        alt = 0
    num = lambda v: round(float(v), 1) if isinstance(v, (int, float)) else None
    return {"at": (now_utc - timedelta(seconds=seen)).isoformat(timespec="seconds"),
            "lat": round(float(a["lat"]), 5), "lon": round(float(a["lon"]), 5),
            "alt": alt, "ground": bool(ground), "gs": num(a.get("gs")), "track": num(a.get("track")),
            "vs": a.get("baro_rate") if isinstance(a.get("baro_rate"), (int, float)) else None,
            "hex": str(a.get("hex") or ""), "reg": str(a.get("r") or ""), "type": str(a.get("t") or "")}


def fetch(cs: str, now_utc: Optional[datetime] = None, opener=urllib.request.urlopen) -> tuple[Optional[dict], str, str]:
    """(position or None, source, error). Tries each feed in turn; a feed that answers but hasn't heard
    the flight is not an error (it's on the ground with its radio off, or not up yet)."""
    errors = []
    for name, url in SOURCES:
        try:
            req = urllib.request.Request(url.format(cs=cs), headers={"User-Agent": AGENT, "Accept": "application/json"})
            with opener(req, timeout=12) as r:
                body = json.loads(r.read().decode("utf-8", "replace"))
            fix = parse(body, cs, now_utc or datetime.now(timezone.utc))
            if fix:
                fix["src"] = name
                return fix, name, ""
            return None, name, ""
        except Exception as exc:   # noqa: BLE001  (one feed down: try the next)
            errors.append(f"{name}: {exc}")
    return None, "", "; ".join(errors)[:300]


# ---------------- the saved positions ----------------

def _path(demo: bool, slot: str = ""):
    """flight-live.json for the flight home; flight-live-<callsign>.json for each other flight watched with it."""
    return DATA_DIR / ("flight-live" + (f"-{slot}" if slot else "") + (".demo" if demo else "") + ".json")


def read(demo: bool, slot: str = "") -> dict:
    try:
        return json.loads(_path(demo, slot).read_text())
    except (OSError, ValueError):
        return {}


def _write(demo: bool, st: dict, slot: str = "") -> None:
    p = _path(demo, slot)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(st))
    tmp.replace(p)


def _key(f: dict) -> str:
    return f"{callsign(f.get('number'))}@{f.get('departs')}"


def state_for(f: dict, demo: bool) -> dict:
    """The saved positions for this flight (a different flight or date starts fresh)."""
    st = read(demo, f.get("slot", ""))
    return st if st.get("key") == _key(f) else {"key": _key(f), "fixes": []}


def record(f: dict, demo: bool, fix: Optional[dict], src: str, err: str, now_utc: datetime) -> dict:
    st = state_for(f, demo)
    st.update({"last_try": now_utc.isoformat(timespec="seconds"), "last_error": err or None, "src": src or st.get("src")})
    if fix and not (st["fixes"] and st["fixes"][-1]["at"] >= fix["at"]):
        st["fixes"] = (st["fixes"] + [fix])[-KEEP:]
    _write(demo, st, f.get("slot", ""))
    return st


def window(f: dict, tz, st: dict) -> tuple[datetime, datetime]:
    dep = datetime.fromisoformat(f["departs"]).replace(tzinfo=tz)
    lands = datetime.fromisoformat(f["lands"]).replace(tzinfo=tz)
    eta = st.get("eta")
    if eta:
        lands = max(lands, datetime.fromisoformat(eta))
    end = lands + AFTER
    if not st.get("fixes"):
        end = max(end, dep + LATE_MAX)   # never heard yet: a delayed flight still gets watched
    return dep - BEFORE, end


class Poller:
    """Asks the feeds once a minute in the flight's window, in its own thread."""
    def __init__(self):
        self.running = False
        self.last = 0.0

    def tick(self, f: dict, now: datetime, demo: bool, ports: dict) -> None:
        cs = callsign(f.get("number"))
        if not cs or self.running or time.time() - self.last < EVERY_S - 5:
            return
        st = state_for(f, demo)
        start, end = window(f, now.tzinfo, st)
        if not (start <= now <= end) or st.get("landed_at"):
            return
        self.running, self.last = True, time.time()

        def run():
            try:
                fix, src, err = fetch(cs)
                st2 = record(f, demo, fix, src, err, datetime.now(timezone.utc))
                if err:
                    log.warning("flight live: %s", err)
                # remember the estimate, so the window stays open for a late flight, and the landing
                lv = live(f, st2, datetime.now(now.tzinfo), ports)
                if lv:
                    st2["eta"] = lv.get("eta")
                    if lv["phase"] == "landed" and lv.get("landed_at"):
                        st2["landed_at"] = lv["landed_at"]
                    _write(demo, st2, f.get("slot", ""))
            except Exception:
                log.exception("flight live check failed")
            finally:
                self.running = False
        threading.Thread(target=run, daemon=True, name="flight-live").start()


POLLER = Poller()
OTHERS: dict = {}   # one Poller for each other flight watched alongside, by callsign


def poller(slot: str = "") -> Poller:
    return OTHERS.setdefault(slot, Poller()) if slot else POLLER


# ---------------- what the positions say ----------------

def _ago(minutes: float) -> str:
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return f"{int(minutes)} min ago"
    return f"{int(minutes // 60)} hr {int(minutes % 60)} min ago"


def delayed(f: dict, st: dict, now: datetime) -> bool:
    """Past take-off, the feeds working (asked in the last 10 minutes), and the plane never heard: it hasn't
    left. Planes in the air over the US are always heard, so silence means it's still at the gate."""
    if st.get("fixes") or not st.get("last_try"):
        return False
    dep = datetime.fromisoformat(f["departs"]).replace(tzinfo=now.tzinfo)
    tried = datetime.fromisoformat(st["last_try"])
    return dep + GRACE <= now <= dep + LATE_MAX and now - tried <= timedelta(minutes=10)


def live(f: dict, st: dict, now: datetime, ports: dict) -> Optional[dict]:
    """The live picture, or None when the feeds haven't heard the flight (the schedule stands in).
    phase: before (on the ground at the start), flying, landed. eta: the landing time to count down to."""
    fixes = st.get("fixes") or []
    if not fixes:
        return None
    tz = now.tzinfo
    dep = datetime.fromisoformat(f["departs"]).replace(tzinfo=tz)
    sched = datetime.fromisoformat(f["lands"]).replace(tzinfo=tz)
    a, b = ports[f["from"]], ports[f["to"]]
    pa, pb = (a[1], a[2]), (b[1], b[2])
    last = fixes[-1]
    at = datetime.fromisoformat(last["at"]).astimezone(tz)
    age = max(0.0, (now - at).total_seconds() / 60)
    here = (last["lat"], last["lon"])
    to_go = _km(here, pb)
    airborne = [x for x in fixes if not x.get("ground") and x.get("alt", 0) > 0]
    took_off = datetime.fromisoformat(airborne[0]["at"]).astimezone(tz) if airborne else None
    block = sched - dep

    # the feeds often lose a plane in its last few hundred feet, so it's never heard on the ground: last heard
    # low and close to the airport, then quiet for a few minutes, is a landing (about when it would have got there)
    lost_low = (not last.get("ground") and took_off and to_go < LOST_KM and (last.get("alt") or 0) < LOST_FT
                and age >= LOST_MIN)
    # ...and anything carried on all the way to the airport by its last speed, long since quiet
    gs0 = last.get("gs") or 430.0
    lost_long = not last.get("ground") and took_off and age >= 30 and gs0 * 1.852 * age / 60 >= to_go
    if st.get("landed_at") or (last.get("ground") and to_go < AT_AIRPORT_KM and took_off) or lost_low or lost_long:
        landed_at = st.get("landed_at") or next(
            (x["at"] for x in fixes if x.get("ground") and _km((x["lat"], x["lon"]), pb) < AT_AIRPORT_KM), None)
        if not landed_at:
            run = to_go / (max(min(gs0, 300.0), 140.0) * 1.852) * 60 + (2 if lost_low else 4)
            landed_at = (at + timedelta(minutes=run)).astimezone(timezone.utc).isoformat(timespec="seconds")
        return {"phase": "landed", "here": pb, "track": last.get("track"), "age": age, "fixes": fixes,
                "eta": datetime.fromisoformat(landed_at).astimezone(tz).isoformat(), "landed_at": landed_at,
                "took_off": took_off.isoformat() if took_off else None, "status": "Landed", "to_go_km": 0}

    if not airborne or (last.get("ground") and _km(here, pa) < AT_AIRPORT_KM):
        # still at the start: at the gate, or taxiing; a late push-back moves the landing
        moving = (last.get("gs") or 0) > 5
        eta = max(sched, now + block) if now > dep else sched
        return {"phase": "before", "here": pa, "track": last.get("track"), "age": age, "fixes": fixes,
                "eta": eta.isoformat(), "took_off": None, "to_go_km": _km(pa, pb),
                "status": "Taxiing" if moving and age < FRESH_MIN else "At the gate" if age < FRESH_MIN else None}

    # in the air: the last position, carried on toward the airport if it's a few minutes old
    gs = last.get("gs") or 430.0
    if age > 1 and gs > 60:
        moved = min(to_go - 5, gs * 1.852 * age / 60)
        if moved > 0:
            here = _toward(here, pb, moved / max(to_go, 1e-6))
            to_go -= moved
    # the cruise speed overstates the end of the trip: the last ~60 km run at approach speed
    cruise = max(gs, 250.0) * 1.852
    mins = (max(0.0, to_go - 60) / cruise + min(to_go, 60) / (300 * 1.852)) * 60 + 4
    eta = now + timedelta(minutes=mins)
    return {"phase": "flying", "here": here, "track": last.get("track"), "age": age, "fixes": fixes,
            "eta": eta.isoformat(), "took_off": took_off.isoformat() if took_off else None, "to_go_km": to_go,
            "alt": last.get("alt"), "gs": last.get("gs"), "vs": last.get("vs"), "status": None}


def _toward(a: tuple, b: tuple, k: float) -> tuple:
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    d = 2 * math.asin(math.sqrt(math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2))
    if d == 0:
        return a
    k = max(0.0, min(1.0, k))
    A, B = math.sin((1 - k) * d) / math.sin(d), math.sin(k * d) / math.sin(d)
    x = A * math.cos(la1) * math.cos(lo1) + B * math.cos(la2) * math.cos(lo2)
    y = A * math.cos(la1) * math.sin(lo1) + B * math.cos(la2) * math.sin(lo2)
    z = A * math.sin(la1) + B * math.sin(la2)
    return math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))


def ago(minutes: float) -> str:
    return _ago(minutes)
