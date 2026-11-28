"""Tests for require_feature decorator wired into cog commands."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.cogs.settings import require_feature
from bot.db import queries

GUILD_ID = 1


@pytest.fixture
async def guild_db(db):
    await queries.ensure_guild(db, GUILD_ID)
    return db


def _make_cog_and_interaction(db):
    bot = SimpleNamespace(db=db)
    cog = SimpleNamespace(bot=bot)
    response = AsyncMock()
    response.send_message = AsyncMock()
    interaction = SimpleNamespace(guild_id=GUILD_ID, response=response)
    return cog, interaction


# --- Decorator core behaviour ---


async def test_require_feature_blocks_when_disabled(guild_db):
    await queries.set_feature(guild_db, GUILD_ID, "games", False)
    inner = AsyncMock()

    @require_feature("games")
    async def command(self, interaction):
        await inner()

    cog, interaction = _make_cog_and_interaction(guild_db)
    await command(cog, interaction)

    inner.assert_not_called()
    interaction.response.send_message.assert_called_once()
    msg = interaction.response.send_message.call_args[0][0]
    assert "games" in msg
    assert "disabled" in msg
    assert interaction.response.send_message.call_args[1]["ephemeral"] is True


async def test_require_feature_passes_when_enabled(guild_db):
    inner = AsyncMock()

    @require_feature("games")
    async def command(self, interaction):
        await inner()

    cog, interaction = _make_cog_and_interaction(guild_db)
    await command(cog, interaction)

    inner.assert_called_once()
    interaction.response.send_message.assert_not_called()


async def test_require_feature_passes_args_through(guild_db):
    captured = {}

    @require_feature("games")
    async def command(self, interaction, title, count=5):
        captured["title"] = title
        captured["count"] = count

    cog, interaction = _make_cog_and_interaction(guild_db)
    await command(cog, interaction, "Test", count=10)

    assert captured == {"title": "Test", "count": 10}


async def test_require_feature_per_guild_isolation(guild_db):
    await queries.ensure_guild(guild_db, 2)
    await queries.set_feature(guild_db, GUILD_ID, "games", False)
    inner = AsyncMock()

    @require_feature("games")
    async def command(self, interaction):
        await inner()

    bot = SimpleNamespace(db=guild_db)
    cog = SimpleNamespace(bot=bot)

    # Guild 1: disabled
    response1 = AsyncMock()
    response1.send_message = AsyncMock()
    interaction1 = SimpleNamespace(guild_id=GUILD_ID, response=response1)
    await command(cog, interaction1)
    inner.assert_not_called()

    # Guild 2: enabled
    response2 = AsyncMock()
    response2.send_message = AsyncMock()
    interaction2 = SimpleNamespace(guild_id=2, response=response2)
    await command(cog, interaction2)
    inner.assert_called_once()


# --- Verify every gated command has the decorator ---


AVAILABILITY_COMMANDS = ["available", "available_clear", "available_quick", "available_import"]
WINDOWS_COMMANDS = ["windows", "whofree"]
GAMES_COMMANDS = ["game_create", "games_list", "game_cancel", "game_edit"]
CAMPAIGNS_COMMANDS = [
    "campaign_create",
    "campaigns_list",
    "campaign_status",
    "campaign_end",
    "session_complete",
    "campaign_pause",
]
ADMIN_COMMANDS = ["widget"]


def _get_callback(cls, method_name):
    """Get underlying callback from a discord.py Command or plain method."""
    attr = getattr(cls, method_name)
    if hasattr(attr, "callback"):
        return attr.callback
    return attr


@pytest.mark.parametrize("method_name", AVAILABILITY_COMMANDS)
async def test_availability_commands_gated(method_name):
    from bot.cogs.availability import AvailabilityCog

    cb = _get_callback(AvailabilityCog, method_name)
    assert hasattr(cb, "__wrapped__"), f"{method_name} missing @require_feature"


@pytest.mark.parametrize("method_name", WINDOWS_COMMANDS)
async def test_windows_commands_gated(method_name):
    from bot.cogs.windows import WindowsCog

    cb = _get_callback(WindowsCog, method_name)
    assert hasattr(cb, "__wrapped__"), f"{method_name} missing @require_feature"


@pytest.mark.parametrize("method_name", GAMES_COMMANDS)
async def test_games_commands_gated(method_name):
    from bot.cogs.games import GamesCog

    cb = _get_callback(GamesCog, method_name)
    assert hasattr(cb, "__wrapped__"), f"{method_name} missing @require_feature"


@pytest.mark.parametrize("method_name", CAMPAIGNS_COMMANDS)
async def test_campaigns_commands_gated(method_name):
    from bot.cogs.campaigns import CampaignsCog

    cb = _get_callback(CampaignsCog, method_name)
    assert hasattr(cb, "__wrapped__"), f"{method_name} missing @require_feature"


@pytest.mark.parametrize("method_name", ADMIN_COMMANDS)
async def test_admin_commands_gated(method_name):
    from bot.cogs.admin import AdminCog

    cb = _get_callback(AdminCog, method_name)
    assert hasattr(cb, "__wrapped__"), f"{method_name} missing @require_feature"


# --- Integration: decorator blocks real feature names ---


@pytest.mark.parametrize(
    "feature,feature_name",
    [
        ("availability", "availability"),
        ("games", "games"),
        ("campaigns", "campaigns"),
        ("widget", "widget"),
    ],
)
async def test_each_feature_blocks_when_disabled(guild_db, feature, feature_name):
    await queries.set_feature(guild_db, GUILD_ID, feature, False)
    inner = AsyncMock()

    @require_feature(feature_name)
    async def command(self, interaction):
        await inner()

    cog, interaction = _make_cog_and_interaction(guild_db)
    await command(cog, interaction)
    inner.assert_not_called()


@pytest.mark.parametrize(
    "feature",
    ["availability", "games", "campaigns", "widget"],
)
async def test_each_feature_allows_when_reenabled(guild_db, feature):
    await queries.set_feature(guild_db, GUILD_ID, feature, False)
    await queries.set_feature(guild_db, GUILD_ID, feature, True)
    inner = AsyncMock()

    @require_feature(feature)
    async def command(self, interaction):
        await inner()

    cog, interaction = _make_cog_and_interaction(guild_db)
    await command(cog, interaction)
    inner.assert_called_once()
