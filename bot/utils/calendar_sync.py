from __future__ import annotations

import datetime
import logging
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from icalendar import Calendar, Event

from bot.utils.time_blocks import BlockConfig

log = logging.getLogger(__name__)

BLOCK_ORDER = ["morning", "afternoon", "evening"]


class CalendarFetchError(Exception):
    pass


@dataclass
class SyncResult:
    blocks_synced: int = 0
    blocks_busy: int = 0
    blocks_suppressed_skipped: int = 0


def _collect_busy_intervals(
    cal: Calendar, start_date: datetime.date, end_date: datetime.date, server_tz: str
) -> list[tuple[datetime.datetime, datetime.datetime]]:
    try:
        import recurring_ical_events
        events = recurring_ical_events.of(cal).between(
            start_date, end_date + datetime.timedelta(days=1)
        )
    except ImportError:
        events = cal.walk("VEVENT")

    tz = ZoneInfo(server_tz)
    intervals = []
    for event in events:
        dtstart = event.get("dtstart")
        dtend = event.get("dtend")
        if not dtstart:
            continue

        start_val = dtstart.dt
        if dtend:
            end_val = dtend.dt
        elif isinstance(start_val, datetime.date) and not isinstance(
            start_val, datetime.datetime
        ):
            end_val = start_val + datetime.timedelta(days=1)
        else:
            end_val = start_val + datetime.timedelta(hours=1)

        if isinstance(start_val, datetime.date) and not isinstance(
            start_val, datetime.datetime
        ):
            start_dt = datetime.datetime.combine(
                start_val, datetime.time.min, tzinfo=tz
            )
            if isinstance(end_val, datetime.date) and not isinstance(
                end_val, datetime.datetime
            ):
                end_dt = datetime.datetime.combine(
                    end_val, datetime.time.min, tzinfo=tz
                )
            else:
                end_dt = end_val
                if end_dt.tzinfo is None:
                    end_dt = end_dt.replace(tzinfo=tz)
        else:
            start_dt = start_val
            end_dt = end_val
            if start_dt.tzinfo is None:
                start_dt = start_dt.replace(tzinfo=tz)
            if isinstance(end_dt, datetime.datetime) and end_dt.tzinfo is None:
                end_dt = end_dt.replace(tzinfo=tz)

        if isinstance(end_dt, datetime.date) and not isinstance(
            end_dt, datetime.datetime
        ):
            end_dt = datetime.datetime.combine(
                end_dt, datetime.time.max, tzinfo=tz
            )

        intervals.append((start_dt.astimezone(tz), end_dt.astimezone(tz)))

    return intervals


def _block_overlaps_any(
    day: datetime.date,
    block: str,
    bc: BlockConfig,
    tz: ZoneInfo,
    intervals: list[tuple[datetime.datetime, datetime.datetime]],
) -> bool:
    block_start_h = getattr(bc, f"{block}_start")
    block_end_h = getattr(bc, f"{block}_end")
    bs = datetime.datetime.combine(
        day, datetime.time(block_start_h), tzinfo=tz
    )
    be = datetime.datetime.combine(
        day, datetime.time(block_end_h), tzinfo=tz
    )
    return any(ev_start < be and ev_end > bs for ev_start, ev_end in intervals)


async def sync_calendar(
    db,
    guild_id: int,
    user_id: int,
    ics_data: bytes,
    server_tz: str,
    block_config: BlockConfig,
    forecast_days: int = 21,
) -> SyncResult:
    from bot.db import queries

    cal = Calendar.from_ical(ics_data)
    tz = ZoneInfo(server_tz)
    today = datetime.datetime.now(tz).date()
    end_date = today + datetime.timedelta(days=forecast_days - 1)

    intervals = _collect_busy_intervals(cal, today, end_date, server_tz)
    result = SyncResult()

    current = today
    while current <= end_date:
        for block in BLOCK_ORDER:
            source = await queries.get_availability_source(
                db, guild_id, user_id, current.isoformat(), block
            )

            if source in ("manual", "suppressed"):
                if source == "suppressed":
                    result.blocks_suppressed_skipped += 1
                continue

            busy = _block_overlaps_any(
                current, block, block_config, tz, intervals
            )

            if busy:
                await queries.delete_calendar_availability(
                    db, guild_id, user_id, current.isoformat(), block
                )
                result.blocks_busy += 1
            else:
                await queries.upsert_availability_with_source(
                    db, guild_id, user_id, current.isoformat(), block,
                    "calendar",
                )
                result.blocks_synced += 1

        current += datetime.timedelta(days=1)

    return result


def generate_test_ics(events: list[dict]) -> bytes:
    cal = Calendar()
    cal.add("prodid", "-//GameFinder Test//EN")
    cal.add("version", "2.0")

    for ev_data in events:
        event = Event()
        event.add("summary", ev_data.get("summary", "Test Event"))

        if ev_data.get("all_day"):
            start = datetime.date.fromisoformat(ev_data["start"])
            end_str = ev_data.get("end", ev_data["start"])
            end = datetime.date.fromisoformat(end_str)
            end = end + datetime.timedelta(days=1)
            event.add("dtstart", start)
            event.add("dtend", end)
        else:
            tz_str = ev_data.get("tz", "UTC")
            tz = ZoneInfo(tz_str)
            start = datetime.datetime.fromisoformat(
                ev_data["start"]
            ).replace(tzinfo=tz)
            end = datetime.datetime.fromisoformat(
                ev_data["end"]
            ).replace(tzinfo=tz)
            event.add("dtstart", start)
            event.add("dtend", end)

        cal.add_component(event)

    return cal.to_ical()


def validate_ics_url(url: str) -> bool:
    if not url.startswith("https://"):
        return False
    from urllib.parse import urlparse

    try:
        parsed = urlparse(url)
        host = parsed.hostname or ""
    except Exception:
        return False
    blocked = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}
    if host in blocked:
        return False
    if host.startswith("169.254.") or host.startswith("10."):
        return False
    if host.startswith("192.168.") or host.startswith("172."):
        return False
    return True


def mask_url(url: str) -> str:
    if len(url) <= 40:
        return url
    return url[:30] + "..." + url[-6:]


async def fetch_ics(
    url: str, timeout: int = 10, max_size: int = 5_242_880
) -> bytes:
    import aiohttp

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                url,
                timeout=aiohttp.ClientTimeout(total=timeout),
                headers={"User-Agent": "GameFinder-Bot/1.0"},
            ) as resp:
                if resp.status != 200:
                    raise CalendarFetchError(
                        f"HTTP {resp.status}"
                    )
                data = await resp.content.read(max_size + 1)
                if len(data) > max_size:
                    raise CalendarFetchError(
                        "Response too large"
                    )
                return data
    except CalendarFetchError:
        raise
    except aiohttp.ClientError:
        raise CalendarFetchError("Calendar fetch failed") from None
    except Exception:
        raise CalendarFetchError("Calendar fetch failed") from None
