import pytest

from bot.db import queries
from bot.utils.calendar_sync import mask_url, validate_ics_url

GUILD = 1
USER = 100


@pytest.fixture
async def seeded(db):
    await queries.ensure_guild(db, GUILD)
    await queries.ensure_user(db, USER)
    return db


async def test_subscribe_stores_url(seeded):
    await queries.upsert_subscription(
        seeded, GUILD, USER, "https://calendar.google.com/basic.ics"
    )
    sub = await queries.get_subscription(seeded, GUILD, USER)
    assert sub["url"] == "https://calendar.google.com/basic.ics"
    assert sub["enabled"] == 1


async def test_stop_disables_subscription(seeded):
    await queries.upsert_subscription(
        seeded, GUILD, USER, "https://calendar.google.com/basic.ics"
    )
    await queries.disable_subscription(seeded, GUILD, USER)
    sub = await queries.get_subscription(seeded, GUILD, USER)
    assert sub["enabled"] == 0


def test_url_validation_rejects_http():
    assert validate_ics_url("https://example.com/cal.ics") is True
    assert validate_ics_url("http://example.com/cal.ics") is False
    assert validate_ics_url("ftp://example.com/cal.ics") is False
    assert validate_ics_url("not a url") is False


def test_url_mask():
    masked = mask_url(
        "https://calendar.google.com/calendar/ical/abc123/basic.ics"
    )
    assert "..." in masked
    assert len(masked) < 60
    assert masked.startswith("https://calendar.google")


def test_url_mask_short():
    short = "https://example.com/cal.ics"
    assert mask_url(short) == short


async def test_resubscribe_resets_error(seeded):
    await queries.upsert_subscription(
        seeded, GUILD, USER, "https://old.com/cal.ics"
    )
    await queries.update_subscription_status(
        seeded, GUILD, USER, None, "fetch failed"
    )
    await queries.upsert_subscription(
        seeded, GUILD, USER, "https://new.com/cal.ics"
    )
    sub = await queries.get_subscription(seeded, GUILD, USER)
    assert sub["url"] == "https://new.com/cal.ics"
    assert sub["enabled"] == 1
    assert sub["last_error"] is None
