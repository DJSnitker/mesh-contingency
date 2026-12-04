"""forecast <zipcode | county, ST>: the next 5 days, from the NWS forecast.

Each day is its high and the low of the night after it, what the day will be
like, and the chance of rain that day or night when it's 20% or more:

    79601 Fri 72/48 Sunny | Sat 75/50 Mostly Sunny | Sun 68/45 Showers & T-storms 60% | ...

Asked in the evening, it starts with tonight's low ("Tonight --/48 Clear").
Most days that's one message; a wordy forecast goes on in a second or third.
The console gets every period of the forecast in full.
"""

import asyncio
import re

from mesh_commands import Command, CommandError, CommandResult, pack

from ..weather import county_code, fetch_county_forecast, fetch_forecast
from .wx import _time, parse_where

DAYS = 5
# A chance of rain under this (%) isn't shown.
MIN_POP = 20
# Words the chance of rain says already, left out when it's known.
CHANCE_WORDS = re.compile(r"\b(?:Slight Chance|Chance|Isolated|Scattered)\s+|\s+Likely\b")


def short(text, pop):
    """The NWS short forecast in fewer characters: "Chance Showers And
    Thunderstorms" is "Showers & T-storms" when the chance of rain is known."""
    if pop is not None:
        text = CHANCE_WORDS.sub("", text)
    return " ".join(text.replace("Thunderstorms", "T-storms").replace(" And ", " & ").split())


def days(periods, count=DAYS):
    """The forecast's periods as days, each {"name", "high", "low", "short",
    "pop"}: a day's high and the next night's low. A night first (asked in
    the evening) is "Tonight", with no high, and isn't one of the count."""
    out = []
    for p in periods:
        if not p["day"] and out and out[-1]["low"] is None and out[-1]["high"] is not None:
            day = out[-1]  # the night after a day
            day["low"] = p["temp"]
            day["pop"] = max([c for c in (day["pop"], p["pop"]) if c is not None], default=None)
            continue
        if not p["day"] and out:
            continue  # a night with no day before it, past the first: the forecast skipped one
        if p["day"] and len([d for d in out if d["high"] is not None]) == count:
            break
        start = _time(p["start"])
        if not out:
            name = "Today" if p["day"] else "Tonight"
        else:
            name = f"{start:%a}" if start else p["name"][:3]
        out.append({"name": name, "high": p["temp"] if p["day"] else None, "low": None if p["day"] else p["temp"],
                    "short": short(p["short"], p["pop"]), "pop": p["pop"]})
    return out


def _temp(t):
    return "--" if t is None else str(t)


def format_short(fc):
    """The mesh reply: one message, or as many as the days need."""
    items = [f"{d['name']} {_temp(d['high'])}/{_temp(d['low'])} {d['short']}".strip()
             + (f" {d['pop']:.0f}%" if d["pop"] is not None and d["pop"] >= MIN_POP else "")
             for d in days(fc["periods"])]
    if not items:
        return f"{fc['where']} no forecast"
    return pack([f"{fc['where']} {items[0]}", *items[1:]], separator=" | ")


def format_report(fc):
    """Every period of the forecast, in full, for the console."""
    lines = [f"Forecast for {fc['where']} ({fc['place']})"]
    for p in fc["periods"]:
        if p["detailed"]:
            lines.append(f"  {p['name']}: {p['detailed']}")
        else:
            lines.append(f"  {p['name']}: {_temp(p['temp'])}{p['unit']}, {p['short']}"
                         + (f", wind {p['wind']}" if p["wind"] else ""))
    if not fc["periods"]:
        lines.append("  No forecast available.")
    return "\n".join(lines)


def lookup(kind, where):
    """The forecast for what parse_where found (blocking; network)."""
    if kind == "zip":
        return fetch_forecast(where)
    if kind == "county":
        where = county_code(*where.rsplit(", ", 1))
    return fetch_county_forecast(where)


class ForecastCommand(Command):
    args = "<zipcode | county, ST>"
    summary = "The next 5 days' forecast for a US zipcode or county"

    async def execute(self, text, sender):
        try:
            kind, where = parse_where(text)
        except ValueError:
            raise CommandError(f"usage: {self.usage}") from None
        try:
            fc = await asyncio.to_thread(lookup, kind, where)
        except ValueError as e:
            raise CommandError(f"{self.name}: {e}") from e
        return CommandResult(console=format_report(fc), reply=format_short(fc))
