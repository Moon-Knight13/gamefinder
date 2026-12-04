"""E2E tests for /calendar-sync url, stop, status + SSRF protection."""

from unittest.mock import AsyncMock, patch

import pytest

from bot.cogs.calendar import calendar_sync_status, calendar_sync_stop, calendar_sync_url
from bot.db import queries

GUILD = 500
USER = 600

ICS_SAMPLE = b"""BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
DTSTART:20261205T100000Z
DTEND:20261205T120000Z
SUMMARY:Meeting
END:VEVENT
END:VCALENDAR"""


@pytest.fixture
async def ready(harness):
    await harness.setup_guild(GUILD, timezone="UTC")
    await harness.setup_user(USER)
    return harness


@patch("bot.cogs.calendar.fetch_ics", new_callable=AsyncMock)
async def test_calendar_url_rejects_http(mock_fetch, ready):
    inter = ready.interaction(GUILD, USER)
    await calendar_sync_url.callback(inter, url="http://evil.com/cal.ics")
    assert "https://" in inter.response.last_send["content"]
    mock_fetch.assert_not_called()


@patch("bot.cogs.calendar.fetch_ics", new_callable=AsyncMock)
async def test_calendar_url_rejects_non_url(mock_fetch, ready):
    inter = ready.interaction(GUILD, USER)
    await calendar_sync_url.callback(inter, url="not-a-url")
    assert "https://" in inter.response.last_send["content"]
    mock_fetch.assert_not_called()


@patch("bot.cogs.calendar.fetch_ics", new_callable=AsyncMock, return_value=ICS_SAMPLE)
async def test_calendar_url_success(mock_fetch, ready):
    inter = ready.interaction(GUILD, USER)
    await calendar_sync_url.callback(inter, url="https://example.com/cal.ics")
    assert inter.response.deferred is True
    content = inter.followup.sends[0]["content"]
    assert "Calendar synced" in content
    sub = await queries.get_subscription(ready.db, GUILD, USER)
    assert sub is not None
    assert sub["enabled"] == 1


async def test_calendar_stop_no_subscription(ready):
    inter = ready.interaction(GUILD, USER)
    await calendar_sync_stop.callback(inter)
    assert "No active" in inter.response.last_send["content"]


@patch("bot.cogs.calendar.fetch_ics", new_callable=AsyncMock, return_value=ICS_SAMPLE)
async def test_calendar_stop_active(mock_fetch, ready):
    inter1 = ready.interaction(GUILD, USER)
    await calendar_sync_url.callback(inter1, url="https://example.com/cal.ics")
    inter2 = ready.interaction(GUILD, USER)
    await calendar_sync_stop.callback(inter2)
    assert "paused" in inter2.response.last_send["content"].lower()
    sub = await queries.get_subscription(ready.db, GUILD, USER)
    assert sub["enabled"] == 0


async def test_calendar_status_no_sub(ready):
    inter = ready.interaction(GUILD, USER)
    await calendar_sync_status.callback(inter)
    assert "No calendar subscription" in inter.response.last_send["content"]


@patch("bot.cogs.calendar.fetch_ics", new_callable=AsyncMock, return_value=ICS_SAMPLE)
async def test_calendar_status_active(mock_fetch, ready):
    inter1 = ready.interaction(GUILD, USER)
    await calendar_sync_url.callback(inter1, url="https://example.com/cal.ics")
    inter2 = ready.interaction(GUILD, USER)
    await calendar_sync_status.callback(inter2)
    content = inter2.response.last_send["content"]
    assert "Active" in content
