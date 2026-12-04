import datetime

import pytest

from bot.db import queries
from bot.utils.calendar_sync import SyncResult, generate_test_ics, sync_calendar
from bot.utils.time_blocks import BlockConfig

GUILD = 1
USER = 100
SERVER_TZ = "America/New_York"
BC = BlockConfig(
    morning_start=9,
    morning_end=12,
    afternoon_start=12,
    afternoon_end=17,
    evening_start=17,
    evening_end=22,
)


@pytest.fixture
async def seeded(db):
    await queries.ensure_guild(db, GUILD)
    await queries.ensure_user(db, USER)
    return db


async def test_sync_free_blocks_created(seeded):
    ics = generate_test_ics([])
    result = await sync_calendar(
        seeded, GUILD, USER, ics, SERVER_TZ, BC, forecast_days=1
    )
    assert result.blocks_synced == 3
    today = datetime.date.today().isoformat()
    avail = await queries.get_user_availability(
        seeded, GUILD, USER, today, today
    )
    assert len(avail) == 3
    assert all(a["source"] == "calendar" for a in avail)


async def test_sync_busy_event_blocks_slot(seeded):
    today = datetime.date.today().isoformat()
    ics = generate_test_ics([
        {
            "start": f"{today}T10:00:00",
            "end": f"{today}T11:00:00",
            "summary": "Meeting",
            "tz": SERVER_TZ,
        },
    ])
    result = await sync_calendar(
        seeded, GUILD, USER, ics, SERVER_TZ, BC, forecast_days=1
    )
    avail = await queries.get_user_availability(
        seeded, GUILD, USER, today, today
    )
    blocks = {a["block"] for a in avail}
    assert "morning" not in blocks
    assert "afternoon" in blocks
    assert "evening" in blocks


async def test_sync_allday_event_blocks_all(seeded):
    today = datetime.date.today().isoformat()
    ics = generate_test_ics([
        {
            "start": today,
            "end": today,
            "summary": "Holiday",
            "all_day": True,
        },
    ])
    result = await sync_calendar(
        seeded, GUILD, USER, ics, SERVER_TZ, BC, forecast_days=1
    )
    avail = await queries.get_user_availability(
        seeded, GUILD, USER, today, today
    )
    assert len(avail) == 0


async def test_sync_skips_manual_blocks(seeded):
    today = datetime.date.today().isoformat()
    await queries.upsert_availability_with_source(
        seeded, GUILD, USER, today, "evening", "manual"
    )
    ics = generate_test_ics([
        {
            "start": f"{today}T17:00:00",
            "end": f"{today}T22:00:00",
            "summary": "Busy",
            "tz": SERVER_TZ,
        },
    ])
    result = await sync_calendar(
        seeded, GUILD, USER, ics, SERVER_TZ, BC, forecast_days=1
    )
    avail = await queries.get_user_availability(
        seeded, GUILD, USER, today, today
    )
    evening = [a for a in avail if a["block"] == "evening"]
    assert len(evening) == 1
    assert evening[0]["source"] == "manual"


async def test_sync_skips_suppressed_blocks(seeded):
    today = datetime.date.today().isoformat()
    await queries.upsert_availability_with_source(
        seeded, GUILD, USER, today, "afternoon", "suppressed"
    )
    ics = generate_test_ics([])
    result = await sync_calendar(
        seeded, GUILD, USER, ics, SERVER_TZ, BC, forecast_days=1
    )
    avail = await queries.get_user_availability(
        seeded, GUILD, USER, today, today
    )
    afternoon = [a for a in avail if a["block"] == "afternoon"]
    assert len(afternoon) == 1
    assert afternoon[0]["source"] == "suppressed"
    assert result.blocks_suppressed_skipped == 1


async def test_sync_respects_server_timezone(seeded):
    today = datetime.date.today().isoformat()
    ics = generate_test_ics([
        {
            "start": f"{today}T14:00:00",
            "end": f"{today}T15:00:00",
            "summary": "UTC Meeting",
            "tz": "UTC",
        },
    ])
    result = await sync_calendar(
        seeded, GUILD, USER, ics, SERVER_TZ, BC, forecast_days=1
    )
    avail = await queries.get_user_availability(
        seeded, GUILD, USER, today, today
    )
    blocks = {a["block"] for a in avail}
    assert "morning" not in blocks


async def test_sync_removes_stale_calendar_blocks(seeded):
    today = datetime.date.today().isoformat()
    await queries.upsert_availability_with_source(
        seeded, GUILD, USER, today, "morning", "calendar"
    )
    ics = generate_test_ics([
        {
            "start": f"{today}T09:00:00",
            "end": f"{today}T12:00:00",
            "summary": "New meeting",
            "tz": SERVER_TZ,
        },
    ])
    result = await sync_calendar(
        seeded, GUILD, USER, ics, SERVER_TZ, BC, forecast_days=1
    )
    avail = await queries.get_user_availability(
        seeded, GUILD, USER, today, today
    )
    blocks = {a["block"] for a in avail}
    assert "morning" not in blocks


async def test_subscription_crud(seeded):
    await queries.upsert_subscription(
        seeded, GUILD, USER, "https://example.com/cal.ics"
    )
    sub = await queries.get_subscription(seeded, GUILD, USER)
    assert sub is not None
    assert sub["url"] == "https://example.com/cal.ics"
    assert sub["enabled"] == 1

    await queries.disable_subscription(seeded, GUILD, USER)
    sub = await queries.get_subscription(seeded, GUILD, USER)
    assert sub["enabled"] == 0

    all_subs = await queries.get_all_enabled_subscriptions(seeded)
    assert len(all_subs) == 0
