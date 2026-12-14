"""Tests with FAKE internet responses (no network needed). Run: python test_mocked.py"""
import os
import shutil
import tempfile
from unittest import mock

import chargers
import engine
import route


class FakeResponse:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status
        self.ok = status < 400

    def json(self):
        return self.data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


# A straight fake road going north from (27.0, 76.0), about 250 km long.
ROAD = [(27.0 + i * 0.0225, 76.0) for i in range(101)]


def fake_get(url, params=None, **kwargs):
    if "geocoding" in url:
        places = {"Alpha": (27.0, 76.0), "Beta": (29.25, 76.0)}
        if params["name"] not in places:
            return FakeResponse({})
        lat, lon = places[params["name"]]
        return FakeResponse({"results": [{"name": params["name"], "latitude": lat, "longitude": lon}]})
    if "osrm" in url:
        return FakeResponse({"code": "Ok", "routes": [{
            "distance": 250_000, "duration": 4 * 3600,
            "geometry": {"coordinates": [[lon, lat] for lat, lon in ROAD]}}]})
    if "elevation" in url:
        n = len(params["latitude"].split(","))
        return FakeResponse({"elevation": [200 + 2 * i for i in range(n)]})  # gentle climb
    if "forecast" in url:
        return FakeResponse({"current": {"temperature_2m": 31.5}})
    if "openchargemap" in url and "polyline" in params:  # one search along the whole road
        return FakeResponse([
            {"AddressInfo": {"Title": "Fast one", "Latitude": lat, "Longitude": 76.001},
             "Connections": [{"PowerKW": 60}, {"PowerKW": 22}]} for lat in (27.8, 28.3, 28.6)
        ] + [{"AddressInfo": {"Title": "Slow one", "Latitude": 28.0, "Longitude": 76.0},
              "Connections": [{"PowerKW": 7.4}]},
             {"AddressInfo": {"Title": "Far away", "Latitude": 28.0, "Longitude": 77.0},
              "Connections": [{"PowerKW": 150}]}])
    if "openchargemap" in url:
        lat = params["latitude"]
        return FakeResponse([
            {"AddressInfo": {"Title": "Fast one", "Latitude": lat, "Longitude": 76.001},
             "Connections": [{"PowerKW": 60}, {"PowerKW": 22}]},
            {"AddressInfo": {"Title": "Slow one", "Latitude": lat, "Longitude": 76.0},
             "Connections": [{"PowerKW": 7.4}]},
            {"AddressInfo": {"Title": "Far away", "Latitude": lat, "Longitude": 77.0},
             "Connections": [{"PowerKW": 150}]},
        ])
    raise AssertionError("unexpected URL " + url)


def broken_get(*args, **kwargs):
    raise ConnectionError("no wifi")


def test_geocode_and_route():
    with mock.patch("requests.get", fake_get):
        a = route.geocode("Alpha")
        assert a[:2] == (27.0, 76.0)
        try:
            route.geocode("Nowhere")
            assert False, "should fail"
        except ValueError:
            pass
        r = route.get_route(a, route.geocode("Beta"))
        assert r["km"] == 250 and r["hours"] == 4 and r["points"][0] == (27.0, 76.0)


def test_segments_with_and_without_elevation():
    with mock.patch("requests.get", fake_get):
        segs = route.build_segments(ROAD, 250, 4)
    assert len(segs) == 60 and abs(segs[-1]["end_km"] - 250) < 1e-6
    assert all(s["slope"] > 0 for s in segs)
    with mock.patch("requests.get", broken_get):
        flat = route.build_segments(ROAD, 250, 4)
    assert all(s["slope"] == 0 for s in flat)  # fallback: flat road


def test_temperature():
    with mock.patch("requests.get", fake_get):
        assert chargers.get_temperature(27, 76) == 31.5
    with mock.patch("requests.get", broken_get):
        assert chargers.get_temperature(27, 76) == 25.0


def test_live_chargers():
    with mock.patch("requests.get", fake_get):
        segs = route.build_segments(ROAD, 250, 4)
        with mock.patch.dict(os.environ, {"OCM_KEY": "fake"}):
            found, source, every = chargers.get_chargers(segs)
    assert source == "live" and found
    assert all(c["name"] == "Fast one" and c["kw"] == 60 for c in found)  # slow + far removed
    names = {c["name"] for c in every}
    assert names == {"Fast one", "Slow one"}  # the map shows slow ones too, never far ones
    kms = [c["at_km"] for c in found]
    assert kms == sorted(kms)


def test_backup_chargers():
    with mock.patch("requests.get", broken_get):
        segs = route.build_segments(ROAD, 250, 4)
        fake_backup = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        fake_backup.write('{"chargers": [{"name": "Backup A", "at_km": 100, "kw": 50, '
                          '"lat": 27.9, "lon": 76.0}]}')
        fake_backup.close()
        with mock.patch.object(chargers, "BACKUP_FILE", fake_backup.name):
            with mock.patch.dict(os.environ, {"OCM_KEY": "bad"}):
                found, source, _ = chargers.get_chargers(segs)  # live fails -> backup
            with mock.patch.dict(os.environ, {"OCM_KEY": ""}):
                found2, source2, _ = chargers.get_chargers(segs)  # no key -> backup
        os.unlink(fake_backup.name)
    assert source == source2 == "backup"
    assert [c["name"] for c in found] == ["Backup A"]
    assert 95 < found[0]["at_km"] < 105


def test_load_trip_and_demo_cache():
    tmp = tempfile.mkdtemp()
    try:
        with mock.patch.object(engine, "DATA_DIR", tmp), \
            mock.patch.dict(os.environ, {"OCM_KEY": "fake", "TOMTOM_KEY": ""}):
            with mock.patch("requests.get", fake_get):
                trip = engine.load_trip_cached("Alpha", "Beta")  # online: saves file
            assert os.path.exists(os.path.join(tmp, "trip_alpha_beta.json"))
            road = trip["routes"][0]
            assert trip["temp"] == 31.5 and road["charger_source"] == "live"
            assert {c["name"] for c in road["all_chargers"]} == {"Fast one", "Slow one"}
            assert len(road["chargers"]) == 3                    # the planner only gets fast ones
            assert any(s["slope"] > 0 for s in road["segments"])  # heights were used
            assert road["traffic"] is None                       # no TomTom key in tests
            with mock.patch("requests.get", broken_get):
                again = engine.load_trip_cached("Alpha", "Beta")  # offline: reads file
            assert again["routes"][0]["km"] == road["km"]
            result = engine.plan_trip(again, engine.DEFAULT_PARAMS)
            assert result["plans"]
    finally:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for test in tests:
        test()
        print("PASS", test.__name__)
    print(f"All {len(tests)} mocked tests passed.")
