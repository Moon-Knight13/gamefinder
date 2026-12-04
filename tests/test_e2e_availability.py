"""E2E tests for /available, /available-quick, /available-clear, feature gates."""

import datetime

import pytest

from bot.cogs.availability import CalendarGrid, PreferencePickerView
from bot.db import queries
from tests.mock_discord import MockChoice

GUILD = 500
USER = 600


@pytest.fixture
async def ready(harness):
    await harness.setup_guild(GUILD)
    await harness.setup_user(USER)
    await harness.enable_feature(GUILD, "availability")
    await harness.enable_feature(GUILD, "game_preferences")
    return harness


async def test_available_first_time_shows_prefs(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.availability.available.callback(ready.availability, inter)
    view = inter.response.last_send.get("view")
    assert view is not None
    assert isinstance(view, PreferencePickerView)


async def test_available_returning_shows_calendar(ready):
    await queries.set_dm_pref(ready.db, GUILD, USER, "prefs_prompted", "1")
    inter = ready.interaction(GUILD, USER)
    await ready.availability.available.callback(ready.availability, inter)
    view = inter.response.last_send.get("view")
    assert isinstance(view, CalendarGrid)


async def test_available_quick_sets_recurring(ready):
    inter = ready.interaction(GUILD, USER)
    day = MockChoice("Monday", "0")
    block = MockChoice("PM (Evening)", "evening")
    await ready.availability.available_quick.callback(
        ready.availability, inter, day=day, block=block, weeks=2
    )
    content = inter.followup.sends[0]["content"]
    assert "Monday" in content
    rows = await ready.db.fetch_all(
        "SELECT * FROM availability WHERE guild_id = ? AND user_id = ?",
        (GUILD, USER),
    )
    assert len(rows) >= 1


async def test_available_clear_shows_confirmation(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.availability.available_clear.callback(ready.availability, inter)
    assert "cannot be undone" in inter.response.last_send["content"].lower()
    assert inter.response.last_send.get("view") is not None


async def test_available_feature_gate(harness):
    guild = 501
    await harness.setup_guild(guild)
    await harness.setup_user(USER)
    await queries.set_feature(harness.db, guild, "availability", False)
    inter = harness.interaction(guild, USER)
    await harness.availability.available.callback(harness.availability, inter)
    assert "disabled" in inter.response.last_send["content"].lower()
