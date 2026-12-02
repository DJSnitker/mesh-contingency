"""wx <zipcode | county, ST>: current conditions, precipitation and alerts."""

import asyncio
import datetime
import re

from mesh_commands import MAX_REPLY_LEN, Command, CommandError, CommandResult

from ..alerts import parse_county
from ..weather import (
    POP_HOURS,
    c_to_f,
    county_code,
    fetch_county_weather,
    fetch_weather,
    kmh_to_mph,
    m_to_mi,
    mm_to_in,
    value,
)

# An NWS county code, e.g. "TXC441".
COUNTY_CODE = re.compile(r"[A-Z]{2}C\d{3}")
# NWS alert severities, most severe first.
SEVERITIES = ("Extreme", "Severe", "Moderate", "Minor", "Unknown")
# The feels-like temperature is shown when it's at least this far (F) from the temperature.
FEELS_DIFFERENT_F = 3
# Visibility is shown in the reply when it's under this many miles.
POOR_VISIBILITY_MI = 3


def _compass(deg):
    if deg is None:
        return ""
    dirs = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
    return dirs[round(deg / 45) % 8]


def _fmt(val, unit, digits=0):
    return "n/a" if val is None else f"{val:.{digits}f}{unit}"


def _feels_f(obs):
    """The heat index or wind chill in F, or None."""
    return c_to_f(value(obs, "heatIndex") if value(obs, "heatIndex") is not None else value(obs, "windChill"))


def _miles(mi):
    """ "0.5mi", "2mi"."""
    return f"{mi:.1f}".rstrip("0").rstrip(".") + "mi" if mi < 10 else f"{mi:.0f}mi"


def _time(iso):
    """An NWS time as a datetime, or None if it isn't one."""
    try:
        return datetime.datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return None


def _til(t, now=None):
    """ "6PM" or "6:15PM" for a time today, in its own time zone, else "Thu 6PM"."""
    clock = f"{t.hour % 12 or 12}{'' if t.minute == 0 else f':{t:%M}'}{'AM' if t.hour < 12 else 'PM'}"
    now = now or datetime.datetime.now(t.tzinfo)
    return clock if now.astimezone(t.tzinfo).date() == t.date() else f"{t:%a} {clock}"


def _alert_section(alerts, where, now=None):
    """ "ALERT: Tornado Warning til 6:15PM; Flood Watch til Thu 6AM", or None.

    Each event once (NWS often issues the same event for several zones),
    with the latest end time among them, most severe first. When the end
    times would push an alert out of the message, they're left out, so every
    alert's name is there; only when the names alone don't fit is the end cut.
    """
    events = {}  # event: (severity rank, end times), in the order first seen
    for a in alerts:
        if a.get("event"):
            rank, ends = events.setdefault(a["event"], (len(SEVERITIES), []))
            rank = min(rank, SEVERITIES.index(a["severity"]) if a.get("severity") in SEVERITIES else len(SEVERITIES))
            end = _time(a.get("ends") or a.get("expires"))
            events[a["event"]] = (rank, ends + [end] if end else ends)
    if not events:
        return None
    order = sorted(events, key=lambda event: events[event][0])  # sorted keeps first-seen order within a rank
    with_times = "ALERT: " + "; ".join(
        f"{event} til {_til(max(events[event][1]), now)}" if events[event][1] else event for event in order)
    if len(f"{where} {with_times}") <= MAX_REPLY_LEN:
        return with_times
    return "ALERT: " + "; ".join(order)


def parse_where(text):
    """What wx was asked about: ("zip", "79601"), ("code", "TXC441") or
    ("county", "Taylor, TX"). Raises ValueError if it is none of these."""
    text = text.strip()
    if text.isdigit():  # fetch_weather says if it isn't 5 digits
        return "zip", text
    if COUNTY_CODE.fullmatch(text.upper()):
        return "code", text.upper()
    return "county", parse_county(text)


def lookup(kind, where):
    """The weather for what parse_where found (blocking; network)."""
    if kind == "zip":
        return fetch_weather(where)
    if kind == "county":
        where = county_code(*where.rsplit(", ", 1))
    return fetch_county_weather(where)


def format_report(wx):
    """Return the full multi-line report for the console."""
    obs = wx["obs"]
    lines = [f"Weather for {wx['where']} ({wx['place']})"]
    if obs is None:
        lines.append("  No current observations available.")
    else:
        temp_c = value(obs, "temperature")
        feels_f = _feels_f(obs)
        wind = kmh_to_mph(value(obs, "windSpeed"))
        gust = kmh_to_mph(value(obs, "windGust"))
        wind_str = f"{_compass(value(obs, 'windDirection'))} {_fmt(wind, ' mph')}".strip()
        if gust:
            wind_str += f", gusts {_fmt(gust, ' mph')}"
        lines += [
            f"  Station:    {wx['station']} (as of {obs.get('timestamp', 'unknown')})",
            f"  Conditions: {obs.get('textDescription') or 'n/a'}",
            f"  Temp:       {_fmt(c_to_f(temp_c), 'F')} ({_fmt(temp_c, 'C')})",
        ]
        if feels_f is not None:
            lines.append(f"  Feels like: {_fmt(feels_f, 'F')}")
        lines += [
            f"  Humidity:   {_fmt(value(obs, 'relativeHumidity'), '%')}",
            f"  Wind:       {wind_str}",
            f"  Dewpoint:   {_fmt(c_to_f(value(obs, 'dewpoint')), 'F')}",
            f"  Visibility: {_fmt(m_to_mi(value(obs, 'visibility')), ' mi', 1)}",
        ]
        rain = mm_to_in(value(obs, "precipitationLastHour"))
        if rain:
            lines.append(f"  Precip:     {rain:.2f} in last hour")
    if wx["pop"] is not None:
        lines.append(f"  Precip chance (next {POP_HOURS}h): {wx['pop']:.0f}%")
    for period in wx.get("forecast", []):
        lines.append(f"  {period['name']}: {period['temp']}{period['unit']}, {period['short']}"
                     + (f", wind {period['wind']}" if period["wind"] else ""))

    alerts = wx["alerts"]
    if not alerts:
        lines.append("  Alerts:     none")
    else:
        lines.append(f"  Alerts ({len(alerts)}):")
        for a in alerts:
            lines.append(f"    - {a.get('event')} [{a.get('severity')}]")
            lines.append(f"      {a.get('onset') or a.get('effective')} -> {a.get('ends') or a.get('expires')}")
            if a.get("headline"):
                lines.append(f"      {a['headline']}")
    return "\n".join(lines)


def format_short(wx, now=None):
    """Return a one-line mesh reply: alerts and when they end, then
    precipitation, then temperature, wind, humidity and poor visibility, then
    the forecast for the next periods. Sections that don't fit are dropped."""
    obs = wx["obs"]
    sections = []

    alert = _alert_section(wx["alerts"], wx["where"], now)
    if alert:
        sections.append(alert)

    precip = []
    if obs is not None and obs.get("textDescription"):
        precip.append(obs["textDescription"])
    rain = mm_to_in(value(obs, "precipitationLastHour"))
    if rain:
        precip.append(f"{rain:.2f}in/hr")
    if wx["pop"] is not None:
        precip.append(f"{wx['pop']:.0f}% precip {POP_HOURS}h")
    if precip:
        sections.append(", ".join(precip))

    if obs is not None:
        temp_f = c_to_f(value(obs, "temperature"))
        temp = [_fmt(temp_f, "F")]
        feels_f = _feels_f(obs)
        if feels_f is not None and temp_f is not None and abs(round(feels_f) - round(temp_f)) >= FEELS_DIFFERENT_F:
            temp.append(f"(feels {feels_f:.0f}F)")
        wind = kmh_to_mph(value(obs, "windSpeed"))
        if wind is not None:
            temp.append(f"{_compass(value(obs, 'windDirection'))}{wind:.0f}mph" if round(wind) else "calm")
        gust = kmh_to_mph(value(obs, "windGust"))
        if gust:
            temp.append(f"G{gust:.0f}")
        humidity = value(obs, "relativeHumidity")
        if humidity is not None:
            temp.append(f"{humidity:.0f}%RH")
        visibility = m_to_mi(value(obs, "visibility"))
        if visibility is not None and visibility < POOR_VISIBILITY_MI:
            temp.append(f"vis {_miles(visibility)}")
        sections.append(" ".join(temp))
    else:
        sections.append("no current obs")

    # The forecast only once everything about now fits: fit_reply skips a
    # section that doesn't fit and goes on, which could keep the forecast but
    # leave out the temperature.
    now_only = Command.fit_reply(wx["where"], sections)
    if now_only != " ".join([wx["where"], " | ".join(sections)]):
        return now_only
    forecast = [f"{p['name']} {p['temp']}{p['unit']} {p['short']}".strip() for p in wx.get("forecast", [])]
    return Command.fit_reply(wx["where"], sections + forecast)


class WxCommand(Command):
    args = "<zipcode | county, ST>"
    summary = "Weather, precipitation and alerts for a US zipcode or county"

    async def execute(self, text, sender):
        try:
            kind, where = parse_where(text)
        except ValueError:
            raise CommandError(f"usage: {self.usage}") from None
        try:
            wx = await asyncio.to_thread(lookup, kind, where)
        except ValueError as e:
            raise CommandError(f"{self.name}: {e}") from e
        return CommandResult(console=format_report(wx), reply=format_short(wx))
