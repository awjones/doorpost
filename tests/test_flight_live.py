"""The flight home, live (app/flight_live.py): callsigns, reading the ADS-B feeds, and what the frame shows."""
import io
import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app import flight_live as fl
from app import trip

TZ = ZoneInfo("America/New_York")
FLIGHT = {"on": True, "number": "WN 100", "from": "MCO", "to": "BOS", "departs": "2027-11-28T14:00", "lands": "2027-11-28T16:45",
          "drive_min": 40, "curb_min": 20}


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(fl, "DATA_DIR", tmp_path)


def cfg(**f):
    base = dict(FLIGHT, **f)
    return trip.config({"trip": {"name": "Where’s the plane?", "traveler": "Traveler", "flight": base}})


def at(h, m=0):
    return datetime(2027, 11, 28, h, m, tzinfo=TZ)


def fix(when, lat, lon, alt=35000, gs=450.0, track=30.0, ground=False):
    return {"at": when.astimezone(timezone.utc).isoformat(timespec="seconds"), "lat": lat, "lon": lon, "alt": 0 if ground else alt,
            "ground": ground, "gs": gs, "track": track, "vs": 0, "hex": "abc123", "reg": "N1", "type": "B38M", "src": "adsb.lol"}


def save(*fixes, **extra):
    c = cfg()
    st = {"key": fl._key(c["flight"]), "fixes": list(fixes), "src": "adsb.lol"}
    st.update(extra)
    fl._write(False, st)
    return c


def test_callsigns():
    assert fl.callsign("WN 3520") == "SWA3520"
    assert fl.callsign("wn0042") == "SWA42"
    assert fl.callsign("DL 1234") == "DAL1234"
    assert fl.callsign("SWA3520") == "SWA3520"
    assert fl.callsign("XX 100") == "" and fl.callsign("") == ""


def test_parse_picks_the_freshest_matching_aircraft():
    now = datetime(2027, 11, 28, 19, 0, tzinfo=timezone.utc)
    body = {"ac": [
        {"flight": "SWA100  ", "lat": 30.0, "lon": -81.0, "alt_baro": 35000, "gs": 450, "track": 20, "seen_pos": 40},
        {"flight": "SWA100 ", "lat": 30.5, "lon": -80.9, "alt_baro": 35000, "gs": 455, "track": 21, "seen_pos": 2},
        {"flight": "SWA1000", "lat": 1, "lon": 1, "alt_baro": 1000, "seen_pos": 0},
    ]}
    f = fl.parse(body, "SWA100", now)
    assert (f["lat"], f["gs"], f["ground"]) == (30.5, 455.0, False)
    assert f["at"] == "2027-11-28T18:59:58+00:00"
    g = fl.parse({"ac": [{"flight": "SWA100", "lat": 28.4, "lon": -81.3, "alt_baro": "ground", "gs": 3}]}, "SWA100", now)
    assert g["ground"] and g["alt"] == 0
    assert fl.parse({"ac": []}, "SWA100", now) is None


def test_fetch_falls_back_to_the_second_feed():
    calls = []

    def opener(req, timeout):
        calls.append(req.full_url)
        assert "Doorpost" in req.get_header("User-agent")
        if "adsb.lol" in req.full_url:
            raise OSError("down")
        return io.BytesIO(json.dumps({"ac": [{"flight": "SWA100", "lat": 30, "lon": -81, "alt_baro": 30000, "seen_pos": 1}]}).encode())
    f, src, err = fl.fetch("SWA100", opener=opener)
    assert src == "adsb.fi" and f["lat"] == 30 and err == ""
    assert len(calls) == 2


def test_no_live_data_keeps_the_schedule():
    v = trip.flight_view(cfg(), at(15), False)["flight"]
    assert v["live"] is False and v["phase"] == "flying" and v["status"] == "In the air"
    assert v["callsign"] == "SWA100"


def test_in_the_air_uses_the_real_position_and_an_estimate():
    c = save(fix(at(14, 20), 29.5, -81.0), fix(at(15, 0), 34.0, -78.0))
    v = trip.flight_view(c, at(15, 0), False)
    f = v["flight"]
    assert f["live"] and f["phase"] == "flying"
    assert f["plane"] == trip.xy(34.0, -78.0)
    assert len(f["trail"]) == 4 and f["ahead"][0] == f["plane"]
    lands = datetime.fromisoformat(f["lands"])
    assert at(16, 15) < lands < at(17, 0)   # ~ 830 km to go at 450 kn, plus the approach
    assert f["lands_label"] != "" and f["sched_lands_label"] == "4:45 PM"
    assert f["leave"] == (lands - timedelta(minutes=20)).isoformat()
    assert "live" in f["live_note"] and "adsb.lol" in f["live_note"]
    assert v["headline"] == "In the air" and "35,000 ft" in v["sub"]


def test_late_push_back_moves_the_landing():
    c = save(fix(at(14, 25), 28.43, -81.31, ground=True, gs=0))
    f = trip.flight_view(c, at(14, 30), False)["flight"]
    assert f["phase"] == "before" and f["status"] == "At the gate"
    assert datetime.fromisoformat(f["lands"]) == at(14, 30) + timedelta(hours=2, minutes=45)


def test_landed_on_the_ground_at_the_end():
    c = save(fix(at(14, 20), 29.5, -81.0), fix(at(16, 30), 42.0, -71.5, alt=3000),
             fix(at(16, 41), 42.364, -71.005, ground=True, gs=20))
    v = trip.flight_view(c, at(16, 50), False)
    f = v["flight"]
    assert f["phase"] == "landed" and f["status"] == "Landed"
    assert f["lands_label"] == "4:41 PM" and v["headline"].startswith("Landed")
    assert f["plane"] == f["to"]["xy"]


def test_a_stale_position_is_carried_on_toward_the_airport():
    c = save(fix(at(14, 20), 29.5, -81.0), fix(at(15, 0), 34.0, -78.0))
    a = trip.flight_view(c, at(15, 0), False)["flight"]
    b = trip.flight_view(c, at(15, 10), False)["flight"]
    assert b["miles_left"] < a["miles_left"]
    assert "10 min ago" in b["live_note"]


def test_status_on_time_late_early():
    s = at(16, 45)
    assert trip._flight_status("flying", {"status": None}, s, s + timedelta(minutes=3)) == "On time"
    assert trip._flight_status("flying", {"status": None}, s, s + timedelta(minutes=12)) == "Late 12 min"
    assert trip._flight_status("flying", {"status": None}, s, s - timedelta(minutes=7)) == "Early 7 min"


def test_a_new_flight_starts_fresh():
    save(fix(at(15, 0), 34.0, -78.0))
    other = dict(FLIGHT, number="WN 200")
    assert fl.state_for(other, False)["fixes"] == []


def test_never_heard_past_take_off_reads_delayed():
    c = save(last_try=at(14, 29).astimezone(timezone.utc).isoformat(timespec="seconds"))
    v = trip.flight_view(c, at(14, 30), False)
    f = v["flight"]
    assert f["phase"] == "before" and f["status"] == "Delayed" and f["live"] is False
    assert datetime.fromisoformat(f["lands"]) == at(14, 30) + timedelta(hours=2, minutes=45)
    assert "hasn't left" in v["sub"]
    # the poller keeps watching past the old window
    start, end = fl.window(c["flight"], TZ, fl.state_for(c["flight"], False))
    assert end >= at(19, 59)


def test_silence_without_the_poller_running_keeps_the_schedule():
    c = save()   # never asked the feeds: no reason to think it's late
    f = trip.flight_view(c, at(14, 30), False)["flight"]
    assert f["phase"] == "flying" and f["status"] == "In the air"


def test_also_watching_parses_the_settings_text():
    assert trip.clean_also("Pam WN 209, Bob: DL 12") == [{"who": "Pam", "number": "WN 209", "legs": []}, {"who": "Bob", "number": "DL 12", "legs": []}]
    assert trip.clean_also("Pam WN209") == [{"who": "Pam", "number": "WN209", "legs": []}]
    assert trip.clean_also([{"who": "Pam", "number": "WN 209"}, {"number": "nope"}]) == [{"who": "Pam", "number": "WN 209", "legs": []}]
    assert trip.clean_also("") == []


def test_another_flight_shows_only_once_heard():
    c = cfg(also="Pam WN 209")
    f = trip.flight_view(c, at(15, 0), False)["flight"]
    assert f["also"][0]["who"] == "Pam" and f["also"][0]["plane"] is None and f["also"][0]["status"] == "Not heard yet"
    fx = trip._also_flights(c["flight"], at(15, 0))[0][0]
    assert fx["slot"] == "SWA209"
    st = {"key": fl._key(fx), "fixes": [fix(at(14, 40), 29.0, -81.0), fix(at(15, 0), 33.0, -79.0)], "src": "adsb.lol"}
    fl._write(False, st, "SWA209")
    o = trip.flight_view(c, at(15, 0), False)["flight"]["also"][0]
    assert o["live"] and o["phase"] == "flying" and o["plane"] == trip.xy(33.0, -79.0) and o["lands_label"]
    # the main flight's file is untouched
    assert fl.read(False).get("fixes") in (None, [])


def test_another_flight_with_stops_follows_its_legs():
    legs = [{"from": "MCO", "to": "BWI", "departs": "2027-11-28T16:17", "lands": "2027-11-28T18:29"},
            {"from": "BWI", "to": "BOS", "departs": "2027-11-28T19:10", "lands": "2027-11-28T21:00"}]
    c = cfg(also=[{"who": "Pam", "number": "WN 209", "legs": legs}])
    assert c["flight"]["also"][0]["legs"][1]["to"] == "BOS"
    o = trip.flight_view(c, at(17, 20), False)["flight"]["also"][0]
    assert (o["to"], o["leg"], o["phase"], o["lands_label"]) == ("BWI", 1, "flying", "6:29 PM") and o["plane"] and o["trail"]
    o = trip.flight_view(c, at(18, 50), False)["flight"]["also"][0]   # on the ground in Baltimore, the next leg's turn
    assert (o["from"], o["to"], o["leg"], o["phase"]) == ("BWI", "BOS", 2, "before")
    o = trip.flight_view(c, at(20, 0), False)["flight"]["also"][0]
    assert o["phase"] == "flying" and o["lands_label"] == "9:00 PM"
    # Settings sends the text back with the legs kept
    assert trip.clean_also([{"text": "Pam WN 209", "legs": legs}])[0]["legs"][0]["from"] == "MCO"


def test_lost_on_the_approach_counts_as_landed():
    # last heard 12 km out at 1,300 ft, then nothing: it landed a few minutes later
    c = save(fix(at(14, 20), 29.5, -81.0), fix(at(16, 38), 42.30, -71.13, alt=1300, gs=150))
    f = trip.flight_view(c, at(16, 50), False)["flight"]
    assert f["phase"] == "landed" and f["status"] == "Landed"
    assert at(16, 38) < datetime.fromisoformat(f["lands"]) < at(16, 46)
    # but only once it's been quiet a few minutes
    assert trip.flight_view(c, at(16, 40), False)["flight"]["phase"] == "flying"


def test_long_quiet_and_carried_past_the_airport_counts_as_landed():
    c = save(fix(at(14, 20), 29.5, -81.0), fix(at(15, 0), 38.0, -75.0, alt=30000, gs=450))
    f = trip.flight_view(c, at(17, 30), False)["flight"]
    assert f["phase"] == "landed"
