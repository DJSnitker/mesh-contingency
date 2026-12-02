import datetime
import unittest
from unittest import mock

from mesh_commands import MAX_REPLY_LEN, CommandError, Sender
from mesh_commands.testing import make_context

from mesh_contingency.commands.wx import WxCommand, _compass, _fmt, format_report, format_short, parse_where

SENDER = Sender("Dana", "d0" * 32)


def obs(**fields):
    """Observation properties with NWS-style {"value": ...} fields."""
    out = {"textDescription": fields.pop("text", None), "timestamp": "2026-10-19T12:00:00+00:00"}
    out.update({k: {"value": v} for k, v in fields.items()})
    return out


def wx(observation=None, pop=None, alerts=(), where="12345", forecast=()):
    return {"where": where, "place": "Town, ST", "station": "Town Airport",
            "obs": observation, "pop": pop, "alerts": list(alerts), "forecast": list(forecast)}


def period(name, temp, short, wind="10 mph S"):
    return {"name": name, "temp": temp, "unit": "F", "short": short, "wind": wind}


TODAY = period("Today", 76, "Mostly Sunny")
TONIGHT = period("Tonight", 58, "Rain Showers", "5 to 20 mph SSW")
# Tuesday 2026-12-01, 2PM Central.
NOW = datetime.datetime(2026, 12, 1, 14, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=-6)))


STORMY = obs(text="Heavy Rain", temperature=20, windSpeed=40, windDirection=200,
             windGust=70, precipitationLastHour=8, relativeHumidity=90, dewpoint=18)


class HelpersTest(unittest.TestCase):
    def test_compass(self):
        self.assertEqual(_compass(0), "N")
        self.assertEqual(_compass(90), "E")
        self.assertEqual(_compass(200), "S")
        self.assertEqual(_compass(350), "N")
        self.assertEqual(_compass(None), "")

    def test_fmt(self):
        self.assertEqual(_fmt(61.6, "F"), "62F")
        self.assertEqual(_fmt(1.234, "in", 2), "1.23in")
        self.assertEqual(_fmt(None, "F"), "n/a")


class ParseWhereTest(unittest.TestCase):
    def test_zipcode(self):
        self.assertEqual(parse_where(" 79601 "), ("zip", "79601"))
        self.assertEqual(parse_where("7960"), ("zip", "7960"))  # fetch_weather rejects it

    def test_county_code(self):
        self.assertEqual(parse_where("TXC441"), ("code", "TXC441"))
        self.assertEqual(parse_where("txc441"), ("code", "TXC441"))

    def test_county_and_state(self):
        for text in ("Taylor, TX", "Taylor tx", "Taylor County, TX"):
            self.assertEqual(parse_where(text), ("county", "Taylor, TX"))
        self.assertEqual(parse_where("Tom Green, TX"), ("county", "Tom Green, TX"))

    def test_neither(self):
        for text in ("", "12345 67890", "Taylor", "Taylor, XX"):
            with self.assertRaises(ValueError):
                parse_where(text)


class FormatShortTest(unittest.TestCase):
    def test_temperature_and_wind(self):
        reply = format_short(wx(STORMY, pop=90))
        self.assertEqual(reply, "12345 Heavy Rain, 0.31in/hr, 90% precip 6h | 68F S25mph G43 90%RH")

    def test_alerts_come_first_and_are_deduplicated(self):
        alerts = [{"event": "Flood Warning"}, {"event": "Flood Warning"}, {"event": "Wind Advisory"}, {}]
        reply = format_short(wx(STORMY, pop=90, alerts=alerts))
        self.assertTrue(reply.startswith("12345 ALERT: Flood Warning; Wind Advisory | Heavy Rain"))

    def test_lower_priority_sections_dropped_when_full(self):
        alerts = [{"event": e} for e in ("Flood Warning", "Severe Thunderstorm Warning", "Wind Advisory")]
        stormier = dict(STORMY, textDescription="Heavy Rain and Fog/Mist")
        reply = format_short(wx(stormier, pop=90, alerts=alerts))
        self.assertIn("Heavy Rain and Fog/Mist", reply)
        self.assertNotIn("68F", reply)
        self.assertLessEqual(len(reply), MAX_REPLY_LEN)

    def test_many_alerts_never_exceed_limit(self):
        alerts = [{"event": f"Very Long Hazard Statement Number {i}"} for i in range(10)]
        reply = format_short(wx(STORMY, pop=90, alerts=alerts))
        self.assertEqual(len(reply), MAX_REPLY_LEN)
        self.assertTrue(reply.endswith("..."))

    def test_no_wind_and_no_gust(self):
        reply = format_short(wx(obs(text="Clear", temperature=15), pop=0))
        self.assertEqual(reply, "12345 Clear, 0% precip 6h | 59F")

    def test_no_observation(self):
        self.assertEqual(format_short(wx(None)), "12345 no current obs")

    def test_county_prefix(self):
        reply = format_short(wx(obs(text="Clear", temperature=15), pop=0, where="Taylor, TX"))
        self.assertEqual(reply, "Taylor, TX Clear, 0% precip 6h | 59F")

    def test_forecast_periods_come_last(self):
        reply = format_short(wx(obs(text="Clear", temperature=13, windSpeed=22, windDirection=180,
                                    relativeHumidity=94), pop=0, where="79601", forecast=[TODAY, TONIGHT]))
        self.assertEqual(reply, "79601 Clear, 0% precip 6h | 55F S14mph 94%RH | Today 76F Mostly Sunny | "
                                "Tonight 58F Rain Showers")

    def test_forecast_dropped_before_anything_else(self):
        alerts = [{"event": e} for e in ("Flood Warning", "Severe Thunderstorm Warning", "Wind Advisory")]
        reply = format_short(wx(STORMY, pop=90, alerts=alerts, forecast=[TODAY, TONIGHT]))
        self.assertIn("68F", reply)
        self.assertNotIn("Tonight", reply)
        self.assertLessEqual(len(reply), MAX_REPLY_LEN)

    def test_no_forecast_when_now_doesnt_fit(self):
        # The temperature section doesn't fit after these, but Tonight would.
        alerts = [{"event": "Flood Warning", "ends": "2026-12-01T18:15:00-06:00"},
                  {"event": "Wind Advisory", "ends": "2026-12-02T06:00:00-06:00"}]
        reply = format_short(wx(dict(STORMY, visibility={"value": 1600}), pop=90, alerts=alerts,
                                forecast=[TONIGHT]), now=NOW)
        self.assertEqual(reply, "12345 ALERT: Flood Warning til 6:15PM; Wind Advisory til Wed 6AM | Heavy Rain, "
                                "0.31in/hr, 90% precip 6h")

    def test_alert_end_times(self):
        alerts = [
            {"event": "Tornado Warning", "ends": "2026-12-01T18:15:00-06:00"},
            {"event": "Flood Watch", "ends": None, "expires": "2026-12-01T21:00:00-06:00"},
            {"event": "Flood Watch", "ends": "2026-12-03T06:00:00-06:00"},  # the latest of an event's
            {"event": "Wind Advisory", "ends": "soon"},  # not a time
        ]
        reply = format_short(wx(None, alerts=alerts), now=NOW)
        self.assertEqual(reply, "12345 ALERT: Tornado Warning til 6:15PM; Flood Watch til Thu 6AM; Wind Advisory "
                                "| no current obs")

    def test_alert_end_time_is_in_the_alerts_own_zone(self):
        # 8PM Tuesday in Texas is already Wednesday in UTC; the alert ends 9PM Tuesday there.
        evening = (NOW + datetime.timedelta(hours=6)).astimezone(datetime.UTC)
        alert = {"event": "Heat Advisory", "ends": "2026-12-01T21:00:00-06:00"}
        self.assertIn("Heat Advisory til 9PM |", format_short(wx(None, alerts=[alert]), now=evening))

    def test_feels_like_only_when_different(self):
        self.assertIn("80F (feels 88F)", format_short(wx(obs(temperature=26.7, heatIndex=31))))
        self.assertIn("21F (feels 9F)", format_short(wx(obs(temperature=-6.1, windChill=-12.8))))
        self.assertNotIn("feels", format_short(wx(obs(temperature=26.7, heatIndex=27.2))))
        self.assertNotIn("feels", format_short(wx(obs(temperature=10))))

    def test_calm(self):
        self.assertEqual(format_short(wx(obs(temperature=15, windSpeed=0, windDirection=None))), "12345 59F calm")

    def test_visibility_only_when_poor(self):
        self.assertIn("59F vis 0.5mi", format_short(wx(obs(temperature=15, visibility=805))))
        self.assertIn("59F vis 2mi", format_short(wx(obs(temperature=15, visibility=3219))))
        self.assertNotIn("vis", format_short(wx(obs(temperature=15, visibility=16090))))

    def test_most_severe_alert_first(self):
        alerts = [{"event": "Wind Advisory", "severity": "Minor"},
                  {"event": "Flood Watch", "severity": "Severe"},
                  {"event": "Tornado Warning", "severity": "Extreme"},
                  {"event": "Wind Advisory", "severity": "Moderate"},  # the most severe of an event counts
                  {"event": "Special Weather Statement"}]  # no severity: last
        self.assertEqual(format_short(wx(None, alerts=alerts)),
                         "12345 ALERT: Tornado Warning; Flood Watch; Wind Advisory; Special Weather Statement "
                         "| no current obs")

    def test_end_times_left_out_before_an_alert_is(self):
        alerts = [{"event": e, "severity": "Severe", "ends": "2026-12-03T06:00:00-06:00"}
                  for e in ("Severe Thunderstorm Warning", "Flash Flood Warning", "Tornado Watch", "Flood Watch",
                            "Wind Advisory")]
        reply = format_short(wx(STORMY, pop=90, alerts=alerts), now=NOW)
        self.assertTrue(reply.startswith("12345 ALERT: Severe Thunderstorm Warning; Flash Flood Warning; "
                                         "Tornado Watch; Flood Watch; Wind Advisory |"))
        self.assertNotIn("til", reply)
        self.assertNotIn("...", reply)

    def test_reply_is_ascii(self):
        format_short(wx(STORMY, pop=90)).encode("ascii")


class FormatReportTest(unittest.TestCase):
    def test_full_report(self):
        report = format_report(wx(STORMY, pop=90, alerts=[{
            "event": "Flood Warning", "severity": "Severe", "onset": "start", "ends": "end",
            "headline": "Flood Warning until tonight"}]))
        for expected in ("Weather for 12345 (Town, ST)", "Station:    Town Airport",
                         "Conditions: Heavy Rain", "Temp:       68F (20C)", "Humidity:   90%",
                         "Wind:       S 25 mph, gusts 43 mph", "Dewpoint:   64F",
                         "Precip:     0.31 in last hour", "Precip chance (next 6h): 90%",
                         "Alerts (1):", "- Flood Warning [Severe]", "start -> end",
                         "Flood Warning until tonight"):
            self.assertIn(expected, report)

    def test_visibility_and_forecast(self):
        report = format_report(wx(obs(temperature=15, visibility=16090), forecast=[TODAY, TONIGHT]))
        self.assertIn("Visibility: 10.0 mi", report)
        self.assertIn("Today: 76F, Mostly Sunny, wind 10 mph S", report)
        self.assertIn("Tonight: 58F, Rain Showers, wind 5 to 20 mph SSW", report)

    def test_feels_like_uses_heat_index_or_wind_chill(self):
        self.assertIn("Feels like: 95F", format_report(wx(obs(temperature=30, heatIndex=35))))
        self.assertIn("Feels like: 14F", format_report(wx(obs(temperature=-5, windChill=-10))))
        self.assertNotIn("Feels like", format_report(wx(obs(temperature=10))))

    def test_alert_falls_back_to_effective_and_expires(self):
        report = format_report(wx(obs(temperature=10), alerts=[
            {"event": "Heat Advisory", "severity": "Minor", "effective": "eff", "expires": "exp"}]))
        self.assertIn("eff -> exp", report)

    def test_missing_data(self):
        report = format_report(wx(None))
        self.assertIn("No current observations available.", report)
        self.assertIn("Alerts:     none", report)
        self.assertNotIn("Precip chance", report)


class WxCommandTest(unittest.IsolatedAsyncioTestCase):
    def test_name(self):
        self.assertEqual(WxCommand(make_context("wx")).usage, "wx <zipcode | county, ST>")

    async def test_usage_errors(self):
        for text in ("", "12345 67890", "Taylor"):
            with self.assertRaisesRegex(CommandError, r"usage: wx <zipcode \| county, ST>"):
                await WxCommand(make_context("wx")).execute(text, SENDER)

    async def test_invalid_zip_becomes_command_error(self):
        with mock.patch("mesh_contingency.commands.wx.fetch_weather", side_effect=ValueError("unknown zipcode 00000")):
            with self.assertRaisesRegex(CommandError, "^wx: unknown zipcode 00000$"):
                await WxCommand(make_context("wx")).execute("00000", SENDER)

    async def test_other_errors_propagate(self):
        with mock.patch("mesh_contingency.commands.wx.fetch_weather", side_effect=OSError("network down")):
            with self.assertRaises(OSError):
                await WxCommand(make_context("wx")).execute("12345", SENDER)

    async def test_success(self):
        data = wx(STORMY, pop=90)
        with mock.patch("mesh_contingency.commands.wx.fetch_weather", return_value=data) as fetch:
            result = await WxCommand(make_context("wx")).execute("12345", SENDER)
        fetch.assert_called_once_with("12345")
        self.assertEqual(result.reply, format_short(data))
        self.assertEqual(result.console, format_report(data))

    async def test_county_code(self):
        data = wx(STORMY, pop=90, where="Taylor, TX")
        with mock.patch("mesh_contingency.commands.wx.fetch_county_weather", return_value=data) as fetch:
            result = await WxCommand(make_context("wx")).execute("txc441", SENDER)
        fetch.assert_called_once_with("TXC441")
        self.assertEqual(result.reply, format_short(data))

    async def test_county_name_is_looked_up(self):
        data = wx(STORMY, pop=90, where="Tom Green, TX")
        with mock.patch("mesh_contingency.commands.wx.county_code", return_value="TXC451") as code, \
                mock.patch("mesh_contingency.commands.wx.fetch_county_weather", return_value=data) as fetch:
            await WxCommand(make_context("wx")).execute("Tom Green County, tx", SENDER)
        code.assert_called_once_with("Tom Green", "TX")
        fetch.assert_called_once_with("TXC451")

    async def test_unknown_county_becomes_command_error(self):
        with mock.patch("mesh_contingency.commands.wx.county_code",
                        side_effect=ValueError("the NWS has no county 'Nowhere' in TX")):
            with self.assertRaisesRegex(CommandError, "^wx: the NWS has no county 'Nowhere' in TX$"):
                await WxCommand(make_context("wx")).execute("Nowhere, TX", SENDER)


if __name__ == "__main__":
    unittest.main()
