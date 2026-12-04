"""E2E tests for /windows and /whofree."""

import datetime

import pytest

from bot.db import queries
from tests.factory import Factory
from tests.mock_discord import MockChoice

GUILD = 500
USER = 600


@pytest.fixture
async def ready(harness):
    await harness.setup_guild(GUILD)
    await harness.setup_user(USER)
    return harness


async def test_windows_returns_view(ready):
    f = Factory(ready.db, GUILD)
    await f.setup_guild(threshold=2)
    party = await f.create_party(size=4)
    await f.fill_availability(party, weeks=3)
    inter = ready.interaction(GUILD, USER)
    await ready.windows.windows.callback(ready.windows, inter)
    assert inter.response.deferred is True
    assert len(inter.followup.sends) == 1
    assert inter.followup.sends[0].get("view") is not None


async def test_whofree_with_data(ready):
    tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
    await queries.upsert_availability(ready.db, GUILD, USER, tomorrow, "evening")
    inter = ready.interaction(GUILD, USER)
    await ready.windows.whofree.callback(
        ready.windows, inter, day=tomorrow, block=MockChoice("Evening", "evening")
    )
    content = inter.response.last_send["content"]
    assert "1 available" in content


async def test_whofree_empty(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.windows.whofree.callback(
        ready.windows, inter, day="2026-12-20", block=MockChoice("Morning", "morning")
    )
    assert "Nobody" in inter.response.last_send["content"]


async def test_windows_feature_gate(harness):
    guild = 502
    await harness.setup_guild(guild)
    await queries.set_feature(harness.db, guild, "availability", False)
    inter = harness.interaction(guild, USER)
    await harness.windows.windows.callback(harness.windows, inter)
    assert "disabled" in inter.response.last_send["content"].lower()
