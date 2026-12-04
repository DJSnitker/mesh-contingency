import io
import json
import unittest
import urllib.error
from unittest import mock

from mesh_contingency import weather


def http_error(code):
    return urllib.error.HTTPError("https://example.test", code, "error", {}, io.BytesIO())


class FakeApi:
    """Routes weather._get_json URLs to canned responses or exceptions."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        for prefix, response in self.routes.items():
            if url.startswith(prefix):
                if isinstance(response, Exception):
                    raise response
                return response
        raise AssertionError(f"unexpected URL {url}")


ZIP_RESPONSE = {"places": [{"place name": "Miami", "state abbreviation": "FL",
                            "latitude": "25.7743", "longitude": "-80.1937"}]}


def station(sid, name):
    return {"properties": {"stationIdentifier": sid, "name": name}}


def observation(temp_c=20.0):
    return {"properties": {"temperature": {"value": temp_c}, "textDescription": "Clear"}}


class GetJsonTest(unittest.TestCase):
    def test_sends_user_agent_and_parses_json(self):
        with mock.patch("mesh_contingency.weather.urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value = io.BytesIO(json.dumps({"ok": 1}).encode())
            self.assertEqual(weather._get_json("https://example.test/x"), {"ok": 1})
        req = urlopen.call_args.args[0]
        self.assertEqual(req.full_url, "https://example.test/x")
        self.assertEqual(req.get_header("User-agent"), weather.USER_AGENT)
        self.assertEqual(req.get_header("Accept"), "application/geo+json")
        self.assertEqual(urlopen.call_args.kwargs["timeout"], weather.TIMEOUT)


class ConversionTest(unittest.TestCase):
    def test_value(self):
        self.assertEqual(weather.value({"t": {"value": 3}}, "t"), 3)
        self.assertIsNone(weather.value({"t": {"value": None}}, "t"))
        self.assertIsNone(weather.value({"t": None}, "t"))
        self.assertIsNone(weather.value({}, "t"))
        self.assertIsNone(weather.value(None, "t"))

    def test_conversions(self):
        self.assertAlmostEqual(weather.c_to_f(100), 212)
        self.assertAlmostEqual(weather.c_to_f(-40), -40)
        self.assertAlmostEqual(weather.kmh_to_mph(100), 62.1371)
        self.assertAlmostEqual(weather.mm_to_in(25.4), 1)

    def test_conversions_pass_none_through(self):
        for fn in (weather.c_to_f, weather.kmh_to_mph, weather.mm_to_in):
            self.assertIsNone(fn(None))


class GeocodeZipTest(unittest.TestCase):
    def test_returns_lat_lon_and_place(self):
        api = FakeApi({weather.ZIP_API: ZIP_RESPONSE})
        with mock.patch("mesh_contingency.weather._get_json", api):
            self.assertEqual(weather.geocode_zip("33101"), (25.7743, -80.1937, "Miami, FL"))
        self.assertEqual(api.calls, [f"{weather.ZIP_API}/33101"])

    def test_unknown_zip_raises_value_error(self):
        with mock.patch("mesh_contingency.weather._get_json", FakeApi({weather.ZIP_API: http_error(404)})):
            with self.assertRaisesRegex(ValueError, "unknown zipcode 00000"):
                weather.geocode_zip("00000")

    def test_other_http_errors_propagate(self):
        with mock.patch("mesh_contingency.weather._get_json", FakeApi({weather.ZIP_API: http_error(500)})):
            with self.assertRaises(urllib.error.HTTPError):
                weather.geocode_zip("33101")


class LatestObservationTest(unittest.TestCase):
    STATIONS = "https://api.weather.gov/gridpoints/X/1,1/stations"

    def obs_url(self, sid):
        return f"{weather.NWS_API}/stations/{sid}/observations/latest"

    def test_returns_first_station_with_temperature(self):
        api = FakeApi({
            self.STATIONS: {"features": [station("A", "Alpha"), station("B", "Bravo")]},
            self.obs_url("A"): observation(21.0),
        })
        with mock.patch("mesh_contingency.weather._get_json", api):
            name, obs = weather.latest_observation(self.STATIONS)
        self.assertEqual(name, "Alpha")
        self.assertEqual(weather.value(obs, "temperature"), 21.0)
        self.assertNotIn(self.obs_url("B"), api.calls)

    def test_skips_missing_temperature_and_http_errors(self):
        api = FakeApi({
            self.STATIONS: {"features": [station("A", "Alpha"), station("B", "Bravo"), station("C", "Charlie")]},
            self.obs_url("A"): observation(None),
            self.obs_url("B"): http_error(404),
            self.obs_url("C"): observation(5.0),
        })
        with mock.patch("mesh_contingency.weather._get_json", api):
            name, _ = weather.latest_observation(self.STATIONS)
        self.assertEqual(name, "Charlie")

    def test_tries_at_most_max_stations(self):
        features = [station(f"S{i}", f"Station {i}") for i in range(weather.MAX_STATIONS + 2)]
        routes = {self.STATIONS: {"features": features}}
        routes.update({self.obs_url(f"S{i}"): observation(None) for i in range(len(features))})
        api = FakeApi(routes)
        with mock.patch("mesh_contingency.weather._get_json", api):
            self.assertEqual(weather.latest_observation(self.STATIONS), (None, None))
        self.assertEqual(len(api.calls), 1 + weather.MAX_STATIONS)


class PrecipChanceTest(unittest.TestCase):
    URL = "https://api.weather.gov/gridpoints/X/1,1/forecast/hourly"

    def periods(self, *chances):
        return {"properties": {"periods": [{"probabilityOfPrecipitation": {"value": c}} for c in chances]}}

    def test_max_over_next_hours(self):
        with mock.patch("mesh_contingency.weather._get_json", FakeApi({self.URL: self.periods(5, 40, None, 10)})):
            self.assertEqual(weather.precip_chance(self.URL), 40)

    def test_only_first_pop_hours_count(self):
        chances = [0] * weather.POP_HOURS + [90]
        with mock.patch("mesh_contingency.weather._get_json", FakeApi({self.URL: self.periods(*chances)})):
            self.assertEqual(weather.precip_chance(self.URL), 0)

    def test_none_when_no_values(self):
        with mock.patch("mesh_contingency.weather._get_json", FakeApi({self.URL: self.periods(None, None)})):
            self.assertIsNone(weather.precip_chance(self.URL))

    def test_none_on_errors(self):
        for failure in (http_error(500), urllib.error.URLError("down"), TimeoutError("read timed out")):
            with mock.patch("mesh_contingency.weather._get_json", FakeApi({self.URL: failure})):
                self.assertIsNone(weather.precip_chance(self.URL))
        with mock.patch("mesh_contingency.weather._get_json", FakeApi({self.URL: {"unexpected": 1}})):
            self.assertIsNone(weather.precip_chance(self.URL))


FORECAST_PERIOD = {"name": "Tonight", "temperature": 58, "temperatureUnit": "F", "windSpeed": "5 to 20 mph",
                   "windDirection": "SSW", "shortForecast": "Rain Showers", "detailedForecast": "..."}
FORECAST = {"name": "Tonight", "temp": 58, "unit": "F", "short": "Rain Showers", "wind": "5 to 20 mph SSW"}


class ForecastTest(unittest.TestCase):
    URL = "https://api.weather.gov/gridpoints/X/1,1/forecast"

    def test_first_periods(self):
        periods = [FORECAST_PERIOD] * (weather.FORECAST_PERIODS + 2)
        api = FakeApi({self.URL: {"properties": {"periods": periods}}})
        with mock.patch("mesh_contingency.weather._get_json", api):
            self.assertEqual(weather.forecast(self.URL), [FORECAST] * weather.FORECAST_PERIODS)

    def test_missing_fields(self):
        api = FakeApi({self.URL: {"properties": {"periods": [{"name": "Today"}]}}})
        with mock.patch("mesh_contingency.weather._get_json", api):
            self.assertEqual(weather.forecast(self.URL),
                             [{"name": "Today", "temp": None, "unit": "F", "short": "", "wind": ""}])

    def test_empty_on_errors_or_no_url(self):
        self.assertEqual(weather.forecast(None), [])
        for failure in (http_error(500), urllib.error.URLError("down"), TimeoutError("read timed out"),
                        {"unexpected": 1}, {"properties": {"periods": [{}]}}):
            with mock.patch("mesh_contingency.weather._get_json", FakeApi({self.URL: failure})):
                self.assertEqual(weather.forecast(self.URL), [])


class ForecastPeriodsTest(unittest.TestCase):
    URL = ForecastTest.URL

    def test_every_period_in_full(self):
        night = dict(FORECAST_PERIOD, isDaytime=False, startTime="2026-12-04T18:00:00-06:00",
                     probabilityOfPrecipitation={"value": 40})
        api = FakeApi({self.URL: {"properties": {"periods": [night] * 14}}})
        with mock.patch("mesh_contingency.weather._get_json", api):
            periods = weather.forecast_periods(self.URL)
        self.assertEqual(len(periods), 14)
        self.assertEqual(periods[0], {**FORECAST, "day": False, "start": "2026-12-04T18:00:00-06:00",
                                      "pop": 40, "detailed": "..."})

    def test_errors_raise(self):
        with mock.patch("mesh_contingency.weather._get_json", FakeApi({self.URL: http_error(500)})):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                weather.forecast_periods(self.URL)
        caught.exception.close()


class FetchForecastTest(unittest.TestCase):
    DAILY = "https://api.weather.gov/gridpoints/MFL/1,1/forecast"
    POINT = f"{weather.NWS_API}/points/25.7743,-80.1937"

    def test_zipcode(self):
        api = FakeApi({weather.ZIP_API: ZIP_RESPONSE, self.POINT: {"properties": {"forecast": self.DAILY}},
                       self.DAILY: {"properties": {"periods": [FORECAST_PERIOD]}}})
        with mock.patch("mesh_contingency.weather._get_json", api):
            fc = weather.fetch_forecast("33101")
        self.assertEqual((fc["where"], fc["place"]), ("33101", "Miami, FL"))
        self.assertEqual([p["name"] for p in fc["periods"]], ["Tonight"])

    def test_county(self):
        square = [[-100.0, 32.0], [-99.0, 32.0], [-99.0, 33.0], [-100.0, 33.0]]
        api = FakeApi({
            f"{weather.NWS_API}/zones/county/TXC441": {"properties": {"name": "Taylor", "state": "TX"},
                                                       "geometry": {"type": "Polygon", "coordinates": [square]}},
            f"{weather.NWS_API}/points/32.5000,-99.5000": {"properties": {"forecast": self.DAILY}},
            self.DAILY: {"properties": {"periods": [FORECAST_PERIOD]}}})
        with mock.patch("mesh_contingency.weather._get_json", api):
            fc = weather.fetch_county_forecast("TXC441")
        self.assertEqual((fc["where"], fc["place"]), ("Taylor, TX", "TXC441"))

    def test_no_forecast_there(self):
        api = FakeApi({weather.ZIP_API: ZIP_RESPONSE, self.POINT: {"properties": {}}})
        with mock.patch("mesh_contingency.weather._get_json", api):
            with self.assertRaisesRegex(ValueError, "no forecast there"):
                weather.fetch_forecast("33101")

    def test_unreadable_forecast(self):
        api = FakeApi({weather.ZIP_API: ZIP_RESPONSE, self.POINT: {"properties": {"forecast": self.DAILY}},
                       self.DAILY: {"properties": {"periods": [{}]}}})
        with mock.patch("mesh_contingency.weather._get_json", api):
            with self.assertRaisesRegex(ValueError, "couldn't be read"):
                weather.fetch_forecast("33101")

    def test_rejects_invalid_zipcode_without_network(self):
        with mock.patch("mesh_contingency.weather._get_json") as get_json:
            with self.assertRaisesRegex(ValueError, "invalid zipcode"):
                weather.fetch_forecast("123")
        get_json.assert_not_called()


class ActiveAlertsTest(unittest.TestCase):
    def test_returns_alert_properties_for_point(self):
        url = f"{weather.NWS_API}/alerts/active?point=25.7743,-80.1937"
        api = FakeApi({url: {"features": [{"properties": {"event": "Flood Warning"}}]}})
        with mock.patch("mesh_contingency.weather._get_json", api):
            self.assertEqual(weather.active_alerts(25.7743, -80.1937), [{"event": "Flood Warning"}])

    def test_no_features(self):
        with mock.patch("mesh_contingency.weather._get_json", FakeApi({weather.NWS_API: {}})):
            self.assertEqual(weather.active_alerts(1, 2), [])


class FetchWeatherTest(unittest.TestCase):
    def test_rejects_invalid_zipcodes_without_network(self):
        with mock.patch("mesh_contingency.weather._get_json") as get_json:
            for bad in ("abc", "1234", "123456", "", "12a45"):
                with self.assertRaisesRegex(ValueError, "invalid zipcode"):
                    weather.fetch_weather(bad)
        get_json.assert_not_called()

    def test_assembles_full_result(self):
        stations = "https://api.weather.gov/gridpoints/MFL/1,1/stations"
        hourly = "https://api.weather.gov/gridpoints/MFL/1,1/forecast/hourly"
        daily = "https://api.weather.gov/gridpoints/MFL/1,1/forecast"
        api = FakeApi({
            weather.ZIP_API: ZIP_RESPONSE,
            f"{weather.NWS_API}/points/25.7743,-80.1937": {
                "properties": {"observationStations": stations, "forecastHourly": hourly,
                               "forecast": daily}},
            stations: {"features": [station("KMIA", "Miami Intl")]},
            f"{weather.NWS_API}/stations/KMIA/": observation(28.0),
            hourly: {"properties": {"periods": [{"probabilityOfPrecipitation": {"value": 20}}]}},
            daily: {"properties": {"periods": [FORECAST_PERIOD]}},
            f"{weather.NWS_API}/alerts/": {"features": [{"properties": {"event": "Rip Current Statement"}}]},
        })
        with mock.patch("mesh_contingency.weather._get_json", api):
            wx = weather.fetch_weather(" 33101 ")
        self.assertEqual(wx["where"], "33101")
        self.assertEqual(wx["place"], "Miami, FL")
        self.assertEqual(wx["station"], "Miami Intl")
        self.assertEqual(weather.value(wx["obs"], "temperature"), 28.0)
        self.assertEqual(wx["pop"], 20)
        self.assertEqual(wx["forecast"], [FORECAST])
        self.assertEqual(wx["alerts"], [{"event": "Rip Current Statement"}])


class FetchCountyWeatherTest(unittest.TestCase):
    ZONE = f"{weather.NWS_API}/zones/county/TXC441"

    def test_assembles_full_result(self):
        square = [[-100.0, 32.0], [-99.0, 32.0], [-99.0, 33.0], [-100.0, 33.0]]
        stations = "https://api.weather.gov/gridpoints/SJT/1,1/stations"
        hourly = "https://api.weather.gov/gridpoints/SJT/1,1/forecast/hourly"
        daily = "https://api.weather.gov/gridpoints/SJT/1,1/forecast"
        api = FakeApi({
            self.ZONE: {"properties": {"id": "TXC441", "name": "Taylor", "state": "TX"},
                        "geometry": {"type": "Polygon", "coordinates": [square]}},
            f"{weather.NWS_API}/points/32.5000,-99.5000": {
                "properties": {"observationStations": stations, "forecastHourly": hourly,
                               "forecast": daily}},
            stations: {"features": [station("KABI", "Abilene Regional")]},
            f"{weather.NWS_API}/stations/KABI/": observation(18.0),
            hourly: {"properties": {"periods": [{"probabilityOfPrecipitation": {"value": 40}}]}},
            daily: {"properties": {"periods": [FORECAST_PERIOD]}},
            f"{weather.NWS_API}/alerts/active?zone=TXC441": {"features": [{"properties": {"event": "Flood Watch"}}]},
        })
        with mock.patch("mesh_contingency.weather._get_json", api):
            wx = weather.fetch_county_weather("TXC441")
        self.assertEqual(wx["where"], "Taylor, TX")
        self.assertEqual(wx["place"], "TXC441")
        self.assertEqual(wx["station"], "Abilene Regional")
        self.assertEqual(weather.value(wx["obs"], "temperature"), 18.0)
        self.assertEqual(wx["pop"], 40)
        self.assertEqual(wx["forecast"], [FORECAST])
        self.assertEqual(wx["alerts"], [{"event": "Flood Watch"}])

    def test_unknown_code(self):
        with mock.patch("mesh_contingency.weather._get_json", FakeApi({self.ZONE: http_error(404)})):
            with self.assertRaisesRegex(ValueError, "^unknown county code TXC441$"):
                weather.fetch_county_weather("TXC441")

    def test_other_http_errors_propagate(self):
        with mock.patch("mesh_contingency.weather._get_json", FakeApi({self.ZONE: http_error(500)})):
            with self.assertRaises(urllib.error.HTTPError):
                weather.fetch_county_weather("TXC441")


if __name__ == "__main__":
    unittest.main()
