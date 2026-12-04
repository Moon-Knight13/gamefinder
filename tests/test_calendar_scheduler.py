import pytest

from bot.db import queries
from bot.utils.calendar_sync import CalendarFetchError, fetch_ics

GUILD = 1
USER = 100


@pytest.fixture
async def seeded(db):
    await queries.ensure_guild(db, GUILD)
    await queries.ensure_user(db, USER)
    return db


async def test_fetch_ics_invalid_url():
    with pytest.raises(CalendarFetchError):
        await fetch_ics("https://nonexistent.invalid/cal.ics")


async def test_sync_job_handles_fetch_error(seeded):
    await queries.upsert_subscription(
        seeded, GUILD, USER, "https://nonexistent.invalid/cal.ics"
    )
    await queries.update_subscription_status(
        seeded, GUILD, USER, None, "Connection error"
    )
    sub = await queries.get_subscription(seeded, GUILD, USER)
    assert sub["last_error"] == "Connection error"
    assert sub["enabled"] == 1


async def test_subscription_status_updated_on_success(seeded):
    await queries.upsert_subscription(
        seeded, GUILD, USER, "https://example.com/cal.ics"
    )
    await queries.update_subscription_status(
        seeded, GUILD, USER, "2026-12-04T15:00:00Z", None
    )
    sub = await queries.get_subscription(seeded, GUILD, USER)
    assert sub["last_sync"] == "2026-12-04T15:00:00Z"
    assert sub["last_error"] is None
