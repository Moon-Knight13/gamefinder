"""E2E cross-cutting tests: guild isolation, feature gates, input guards."""

import datetime

import pytest

from bot.cogs.calendar import calendar_sync_status
from bot.cogs.tags import tags_list
from bot.db import queries
from tests.mock_discord import MockChoice

GUILD_A = 500
GUILD_B = 501
USER = 600


@pytest.fixture
async def isolated(harness):
    await harness.setup_guild(GUILD_A)
    await harness.setup_guild(GUILD_B)
    await harness.setup_user(USER)
    return harness


async def test_tags_isolated(isolated):
    await queries.create_tag(isolated.db, GUILD_A, "system", "D&D 5e", USER)
    inter_a = isolated.interaction(GUILD_A, USER)
    await tags_list.callback(inter_a)
    assert "D&D 5e" in inter_a.response.last_send["content"]
    inter_b = isolated.interaction(GUILD_B, USER)
    await tags_list.callback(inter_b)
    assert "No tags" in inter_b.response.last_send["content"]


async def test_availability_isolated(isolated):
    tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
    await queries.upsert_availability(isolated.db, GUILD_A, USER, tomorrow, "evening")
    inter = isolated.interaction(GUILD_B, USER)
    await isolated.windows.whofree.callback(
        isolated.windows,
        inter,
        day=tomorrow,
        block=MockChoice("Evening", "evening"),
    )
    assert "Nobody" in inter.response.last_send["content"]


async def test_games_isolated(isolated):
    date = (datetime.date.today() + datetime.timedelta(days=3)).isoformat()
    inter1 = isolated.interaction(GUILD_A, USER)
    await isolated.games.game_create.callback(
        isolated.games,
        inter1,
        title="Guild A Game",
        description="X",
        date=date,
        block=MockChoice("Evening", "evening"),
    )
    inter2 = isolated.interaction(GUILD_B, USER)
    await isolated.games.games_list.callback(isolated.games, inter2)
    assert "No open games" in inter2.response.last_send["content"]


async def test_calendar_sub_isolated(isolated):
    await queries.upsert_subscription(
        isolated.db, GUILD_A, USER, "https://example.com/cal.ics"
    )
    inter = isolated.interaction(GUILD_B, USER)
    await calendar_sync_status.callback(inter)
    assert "No calendar subscription" in inter.response.last_send["content"]


async def test_all_gated_commands_reject_when_disabled(harness):
    guild = 505
    await harness.setup_guild(guild)
    await harness.setup_user(USER)
    await queries.set_feature(harness.db, guild, "availability", False)
    await queries.set_feature(harness.db, guild, "games", False)
    await queries.set_feature(harness.db, guild, "campaigns", False)

    gated = [
        (harness.availability, "available"),
        (harness.availability, "available_clear"),
        (harness.windows, "windows"),
        (harness.windows, "whofree"),
        (harness.games, "games_list"),
        (harness.games, "game_cancel"),
        (harness.campaigns, "campaigns_list"),
        (harness.campaigns, "campaign_pause"),
    ]
    for cog, cmd_name in gated:
        cmd = getattr(cog, cmd_name)
        inter = harness.interaction(guild, USER)
        if cmd_name in ("game_cancel", "campaign_pause"):
            if "game" in cmd_name:
                await cmd.callback(cog, inter, game_id=1)
            else:
                await cmd.callback(cog, inter, campaign_id=1)
        elif cmd_name == "whofree":
            await cmd.callback(cog, inter, day="2026-12-20", block=MockChoice("Morning", "morning"))
        else:
            await cmd.callback(cog, inter)
        assert "disabled" in inter.response.last_send["content"].lower(), (
            f"/{cmd_name} should reject when feature disabled"
        )
