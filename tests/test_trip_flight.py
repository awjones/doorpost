"""The flight home on the trip map (trip.flight_view): phases, the leave time, the night kept awake."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app import trip

TZ = ZoneInfo("America/New_York")


def cfg(**f):
    base = {"on": True, "number": "XX 100", "from": "MCO", "to": "BOS", "departs": "2027-11-28T21:35", "lands": "2027-11-28T23:55"}
    base.update(f)
    return trip.config({"trip": {"name": "Where’s the plane?", "traveler": "Traveler", "flight": base}})


def at(d, h, m=0):
    return datetime(2027, 11, d, h, m, tzinfo=TZ)


def test_phases_and_plane_moves_along_the_route():
    before = trip.view(cfg(), {}, at(28, 12))
    mid = trip.view(cfg(), {}, at(28, 22, 45))
    after = trip.view(cfg(), {}, at(28, 23, 58))
    assert [v["flight"]["phase"] for v in (before, mid, after)] == ["before", "flying", "landed"]
    assert before["flight"]["plane"] == before["flight"]["from"]["xy"]
    assert after["flight"]["plane"] == after["flight"]["to"]["xy"]
    assert mid["flight"]["frac"] == 0.5
    assert mid["flight"]["to"]["xy"][1] < 0   # Boston is up on the northern map
    assert mid["map"]["y0"] == -trip.NORTH_MAP_H


def test_leave_time_is_landing_plus_curb_minus_drive():
    v = trip.view(cfg(drive_min=40, curb_min=20), {}, at(28, 12))
    assert v["flight"]["leave_label"] == "11:35 PM"
    v = trip.view(cfg(drive_min=30, curb_min=0), {}, at(28, 12))
    assert v["flight"]["leave_label"] == "11:25 PM"


def test_awake_window_and_stay_awake_until_morning():
    c = cfg()
    assert not trip.flight_awake(c, at(28, 19, 30))
    assert trip.flight_awake(c, at(28, 19, 40))
    assert trip.flight_awake(c, at(29, 0, 50))
    assert not trip.flight_awake(c, at(29, 1, 0))
    s = cfg(stay_awake=True)
    assert trip.flight_awake(s, at(29, 5, 59))
    assert not trip.flight_awake(s, at(29, 6, 1))


def test_flight_shows_on_its_days_and_bad_flights_are_ignored():
    assert trip.showing(cfg(), date(2027, 11, 28))
    assert not trip.flight_ready(cfg(lands="2027-11-28T20:00"))   # lands before it takes off
    assert not trip.flight_ready(cfg(on=False))
    assert trip.config({"trip": {"flight": {"from": "ZZZ"}}})["flight"]["from"] == "FLL"
    for code, (_, lat, lon) in trip.AIRPORTS.items():   # every airport is on the map
        assert 8 <= lat <= 49 and -98 <= lon <= -58, code
    v = trip.view(cfg(on=False), {}, at(28, 12))
    assert "flight" not in v   # the cruise map, as before


def test_household_airports_from_the_private_overlay(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "airports.yaml").write_text("XYZ: [Hometown, 40.0, -85.0]\n")
    monkeypatch.setenv("FRAME_LOCAL_DIR", str(tmp_path))
    assert trip.airports()["XYZ"] == ("Hometown", 40.0, -85.0)
    v = trip.view(cfg(to="XYZ"), {}, at(28, 12))
    assert v["flight"]["to"]["name"] == "Hometown"
    monkeypatch.setenv("FRAME_LOCAL_DIR", str(tmp_path / "nothing"))
    assert "XYZ" not in trip.airports()
    assert trip.config({"trip": {"flight": {"to": "XYZ"}}})["flight"]["to"] == "ATL"   # unknown without it
