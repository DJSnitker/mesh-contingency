import unittest
from unittest import mock

from mesh_commands import MAX_REPLY_LEN, CommandError, Sender
from mesh_commands.testing import make_context

from mesh_contingency.commands.forecast import ForecastCommand, days, format_report, format_short, short

SENDER = Sender("Dana", "d0" * 32)
WEEK = ["Fri", "Sat", "Sun", "Mon", "Tue", "Wed", "Thu"]


def period(name, day, date, temp, text="Sunny", pop=None, detailed=""):
    return {"name": name, "day": day, "start": f"2026-12-{date:02d}T{'06' if day else '18'}:00:00-06:00",
            "temp": temp, "unit": "F", "short": text, "wind": "10 mph S", "pop": pop, "detailed": detailed}


def week(first_night=False):
    """14 periods from Friday 2026-12-04 (or 13 starting that night)."""
    periods = []
    for i, name in enumerate(WEEK):
        periods += [period(name, True, 4 + i, 70 + i), period(f"{name} Night", False, 4 + i, 40 + i)]
    periods[0]["name"], periods[1]["name"] = "Today", "Tonight"
    return periods[1:] if first_night else periods


def fc(periods, where="79601"):
    return {"where": where, "place": "Abilene, TX", "periods": periods}


class ShortTest(unittest.TestCase):
    def test_chance_words_left_out_when_the_chance_is_known(self):
        self.assertEqual(short("Chance Showers And Thunderstorms", 40), "Showers & T-storms")
        self.assertEqual(short("Slight Chance Rain Showers then Mostly Sunny", 20), "Rain Showers then Mostly Sunny")
        self.assertEqual(short("Showers And Thunderstorms Likely", 70), "Showers & T-storms")
        self.assertEqual(short("Scattered Snow Showers", 30), "Snow Showers")

    def test_kept_when_it_isnt(self):
        self.assertEqual(short("Chance Rain Showers", None), "Chance Rain Showers")


class DaysTest(unittest.TestCase):
    def test_five_days_of_highs_and_lows(self):
        out = days(week())
        self.assertEqual([(d["name"], d["high"], d["low"]) for d in out],
                         [("Today", 70, 40), ("Sat", 71, 41), ("Sun", 72, 42), ("Mon", 73, 43), ("Tue", 74, 44)])

    def test_evening_starts_with_tonight(self):
        out = days(week(first_night=True))
        self.assertEqual([(d["name"], d["high"], d["low"]) for d in out],
                         [("Tonight", None, 40), ("Sat", 71, 41), ("Sun", 72, 42), ("Mon", 73, 43),
                          ("Tue", 74, 44), ("Wed", 75, 45)])

    def test_chance_of_rain_is_the_day_or_night(self):
        periods = week()
        periods[2]["pop"], periods[3]["pop"] = 20, 60
        periods[4]["pop"] = 30
        out = days(periods)
        self.assertEqual([d["pop"] for d in out[:3]], [None, 60, 30])

    def test_short_forecast(self):
        self.assertEqual(days(week(), count=2)[-1]["short"], "Sunny")

    def test_name_without_a_start_time(self):
        periods = week()
        periods[2]["start"] = None
        self.assertEqual(days(periods)[1]["name"], "Sat")


class FormatShortTest(unittest.TestCase):
    def test_one_message(self):
        periods = week()
        periods[4]["short"], periods[4]["pop"] = "Chance Showers And Thunderstorms", 60
        periods[3]["pop"] = 10
        self.assertEqual(format_short(fc(periods)),
                         ["79601 Today 70/40 Sunny | Sat 71/41 Sunny | Sun 72/42 Showers & T-storms 60% | "
                          "Mon 73/43 Sunny | Tue 74/44 Sunny"])

    def test_evening(self):
        self.assertTrue(format_short(fc(week(first_night=True)))[0].startswith("79601 Tonight --/40 Sunny | Sat"))

    def test_more_messages_when_needed(self):
        periods = [dict(p, short="Slight Chance Rain Showers then Partly Sunny", pop=None) for p in week()]
        reply = format_short(fc(periods, where="Tom Green, TX"))
        self.assertEqual(len(reply), 3)
        self.assertTrue(reply[0].startswith("Tom Green, TX Today 70/40 "))
        self.assertTrue(all(len(m) <= MAX_REPLY_LEN for m in reply))
        joined = " | ".join(reply)
        self.assertEqual([day in joined for day in ("Sat", "Sun", "Mon", "Tue", "Wed")], [True] * 4 + [False])

    def test_no_forecast(self):
        self.assertEqual(format_short(fc([])), "79601 no forecast")


class FormatReportTest(unittest.TestCase):
    def test_every_period(self):
        periods = [period("Today", True, 4, 70, detailed="Sunny, with a high near 70."),
                   period("Tonight", False, 4, 40)]
        self.assertEqual(format_report(fc(periods)),
                         "Forecast for 79601 (Abilene, TX)\n  Today: Sunny, with a high near 70.\n"
                         "  Tonight: 40F, Sunny, wind 10 mph S")

    def test_none(self):
        self.assertIn("No forecast available.", format_report(fc([])))


class ForecastCommandTest(unittest.IsolatedAsyncioTestCase):
    async def test_usage_errors(self):
        for text in ("", "Taylor"):
            with self.assertRaisesRegex(CommandError, "^usage: forecast <zipcode | county, ST>$"):
                await ForecastCommand(make_context("forecast")).execute(text, SENDER)

    async def test_zipcode(self):
        data = fc(week())
        with mock.patch("mesh_contingency.commands.forecast.fetch_forecast", return_value=data) as fetch:
            result = await ForecastCommand(make_context("forecast")).execute("79601", SENDER)
        fetch.assert_called_once_with("79601")
        self.assertEqual(result.reply, format_short(data))
        self.assertEqual(result.console, format_report(data))

    async def test_county_name_is_looked_up(self):
        data = fc(week(), where="Tom Green, TX")
        with mock.patch("mesh_contingency.commands.forecast.county_code", return_value="TXC451") as code, \
                mock.patch("mesh_contingency.commands.forecast.fetch_county_forecast", return_value=data) as fetch:
            await ForecastCommand(make_context("forecast")).execute("Tom Green County, tx", SENDER)
        code.assert_called_once_with("Tom Green", "TX")
        fetch.assert_called_once_with("TXC451")

    async def test_county_code(self):
        with mock.patch("mesh_contingency.commands.forecast.fetch_county_forecast",
                        return_value=fc(week())) as fetch:
            await ForecastCommand(make_context("forecast")).execute("txc441", SENDER)
        fetch.assert_called_once_with("TXC441")

    async def test_lookup_errors_become_command_errors(self):
        with mock.patch("mesh_contingency.commands.forecast.fetch_forecast",
                        side_effect=ValueError("unknown zipcode 00000")):
            with self.assertRaisesRegex(CommandError, "^forecast: unknown zipcode 00000$"):
                await ForecastCommand(make_context("forecast")).execute("00000", SENDER)


if __name__ == "__main__":
    unittest.main()
