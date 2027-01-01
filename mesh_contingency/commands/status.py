"""status: how the node is doing, for admins.

The bot's uptime; the radio (name and model, its own uptime, battery,
contacts); whether the internet is up, checked now; where alerts go, how many
counties are watched and when the NWS last answered; the weekly test; the
last flood advert. Anything the radio
doesn't answer within RADIO_SECONDS is left out.
"""

import asyncio
import time

from mesh_commands import Command, CommandError, CommandResult, pack
from meshcore import EventType

from ..alerts import PUBLIC_CHANNEL, plural_counties, when_text
from ..console import ADVERTS_FILE
from ..state import ago, duration

RADIO_SECONDS = 5


async def ask_radio(request, wanted):
    """The payload of a radio request, or None if it fails, is refused or
    takes more than RADIO_SECONDS."""
    try:
        result = await asyncio.wait_for(request(), RADIO_SECONDS)
    except Exception:
        return None
    return result.payload if result is not None and result.type == wanted else None


async def radio_items(radio):
    """The radio's name and model, its uptime, battery and contacts."""
    if radio is None:
        return ["no radio"]
    info = await ask_radio(radio.commands.send_device_query, EventType.DEVICE_INFO) or {}
    stats = await ask_radio(radio.commands.get_stats_core, EventType.STATS_CORE) or {}
    battery = await ask_radio(radio.commands.get_bat, EventType.BATTERY) or {}
    model = " ".join(part for part in (info.get("model"), info.get("ver")) if part)
    items = [f"radio {radio.self_info.get('name', '?')}" + (f" ({model})" if model else "")]
    if "uptime_secs" in stats:
        items.append(f"radio up {duration(stats['uptime_secs'])}")
    millivolts = battery.get("level") or stats.get("battery_mv")
    if millivolts:
        items.append(f"battery {millivolts / 1000:.2f}V")
    contacts = len(radio.contacts)
    items.append(f"contacts {contacts}/{info['max_contacts']}" if info.get("max_contacts")
                 else f"contacts {contacts}")
    return items


def alert_items(state):
    """Where alerts go, the watched counties and the weekly test."""
    items = [f"channel {state.channel or PUBLIC_CHANNEL}"]
    watcher = state.alert_watcher
    if watcher is None:
        items.append("alerts off (no counties)")
    else:
        checked = f"checked {ago(watcher.last_check)}" if watcher.last_check else "not checked yet"
        if watcher.problem:
            checked += f", last check failed: {watcher.problem}"
        if watcher.unmapped:
            checked += f", not looked up: {'; '.join(watcher.unmapped)}"
        items.append(f"alerts {plural_counties(len(watcher.settings.counties))}, {checked}")
    test = state.alert_test
    if test is not None:
        last = test.store.data.get("last_test")
        items.append(f"last test {ago(last)}" if last else "no test yet")
        if test.settings.weekly:
            items.append(f"next test {when_text(test.next_time(), test.settings.zone)}")
    return items


async def internet_items(state):
    """Whether the internet is up, from a check now."""
    if state.internet is None:
        return []
    return [f"internet {'being reset' if state.internet.resetting else await state.internet.now()}"]


def advert_item(state):
    last = state.store(ADVERTS_FILE).data.get("last_flood")
    return f"last flood advert {ago(last)}" if last else "no flood advert yet"


class StatusCommand(Command):
    summary = "How the node is doing: radio, battery, internet, alerts, last advert"

    async def execute(self, text, sender):
        if text.strip():
            raise CommandError(f"usage: {self.usage}")
        state = self.ctx.extras["state"]
        items = [f"{self.name}: up {duration(time.time() - state.started)}", *await radio_items(self.ctx.radio),
                 *await internet_items(state), *alert_items(state), advert_item(state)]
        return CommandResult(console="; ".join(items), reply=pack(items))
