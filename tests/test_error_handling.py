"""Verify error handlers never leak exception details to Discord users."""

from __future__ import annotations

import re
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from bot.utils.errors import make_error_id, send_safe_error

ERROR_REF_PATTERN = re.compile(
    r"^Something went wrong\. Reference: `[0-9a-f]{8}`\n"
    r"-# \[Report this bug\]",
    re.DOTALL,
)


def test_make_error_id_format():
    eid = make_error_id()
    assert re.fullmatch(r"[0-9a-f]{8}", eid)


def test_make_error_id_unique():
    ids = {make_error_id() for _ in range(100)}
    assert len(ids) == 100


def _make_interaction(*, response_done: bool = False) -> MagicMock:
    interaction = MagicMock(spec=discord.Interaction)
    interaction.response = MagicMock()
    interaction.response.is_done.return_value = response_done
    interaction.response.send_message = AsyncMock()
    interaction.followup = MagicMock()
    interaction.followup.send = AsyncMock()
    return interaction


@pytest.mark.asyncio
async def test_send_safe_error_initial_response():
    interaction = _make_interaction(response_done=False)
    await send_safe_error(interaction, "abc12345")
    interaction.response.send_message.assert_awaited_once()
    msg = interaction.response.send_message.call_args[0][0]
    assert "abc12345" in msg
    assert "Something went wrong" in msg
    assert interaction.response.send_message.call_args[1]["ephemeral"] is True


@pytest.mark.asyncio
async def test_send_safe_error_followup():
    interaction = _make_interaction(response_done=True)
    await send_safe_error(interaction, "def67890")
    interaction.followup.send.assert_awaited_once()
    msg = interaction.followup.send.call_args[0][0]
    assert "def67890" in msg
    assert interaction.followup.send.call_args[1]["ephemeral"] is True


@pytest.mark.asyncio
async def test_send_safe_error_swallows_http_exception():
    interaction = _make_interaction(response_done=False)
    interaction.response.send_message = AsyncMock(
        side_effect=discord.HTTPException(MagicMock(), "fail")
    )
    await send_safe_error(interaction, "aaa11111")


@pytest.mark.asyncio
async def test_send_safe_error_never_contains_exception_string():
    interaction = _make_interaction(response_done=False)
    secret = "sqlite3.OperationalError: no such table: users"
    await send_safe_error(interaction, make_error_id())
    msg = interaction.response.send_message.call_args[0][0]
    assert secret not in msg
    assert "OperationalError" not in msg
    assert "sqlite" not in msg
    assert ERROR_REF_PATTERN.match(msg)


@pytest.mark.asyncio
async def test_bot_global_error_handler_no_leak():
    mock_tree = MagicMock()
    captured_handler = None

    def capture_error(fn):
        nonlocal captured_handler
        captured_handler = fn
        return fn

    mock_tree.error = capture_error

    instance = MagicMock()
    instance.tree = mock_tree
    instance.setup_hook_error_handlers = __import__(
        "bot.bot", fromlist=["GameFinder"]
    ).GameFinder.setup_hook_error_handlers
    await instance.setup_hook_error_handlers(instance)

    assert captured_handler is not None

    interaction = _make_interaction(response_done=False)
    interaction.command = MagicMock()
    interaction.command.name = "test-cmd"

    error = discord.app_commands.AppCommandError("UNIQUE constraint failed: guilds.id")

    with patch("bot.bot.log") as mock_log:
        await captured_handler(interaction, error)

    msg = interaction.response.send_message.call_args[0][0]
    assert "UNIQUE constraint" not in msg
    assert "guilds.id" not in msg
    assert ERROR_REF_PATTERN.match(msg)

    log_call = mock_log.exception.call_args
    assert "UNIQUE constraint" not in log_call[0][0]
    logged_error_id = log_call[0][1]
    assert logged_error_id in msg


@pytest.mark.asyncio
async def test_cog_error_handler_no_leak():
    """Test that cog-level error handlers use generic messages."""
    from bot.cogs.admin import AdminCog

    cog = object.__new__(AdminCog)
    interaction = _make_interaction(response_done=False)

    error = discord.app_commands.AppCommandError("aiosqlite.OperationalError: database is locked")

    with patch("bot.cogs.admin.log"):
        await cog.cog_app_command_error(interaction, error)

    msg = interaction.response.send_message.call_args[0][0]
    assert "aiosqlite" not in msg
    assert "database is locked" not in msg
    assert ERROR_REF_PATTERN.match(msg)


@pytest.mark.asyncio
async def test_rsvp_view_error_no_leak():
    """Test RSVPView.on_error uses generic message."""
    from bot.cogs.games import RSVPView

    view = RSVPView(db=None)
    interaction = _make_interaction(response_done=False)
    error = RuntimeError("/home/user/bot/db/queries.py line 42: KeyError 'guild_id'")

    with patch("bot.cogs.games.log"):
        await view.on_error(interaction, error, MagicMock())

    msg = interaction.response.send_message.call_args[0][0]
    assert "/home/user" not in msg
    assert "KeyError" not in msg
    assert "guild_id" not in msg
    assert ERROR_REF_PATTERN.match(msg)


@pytest.mark.asyncio
async def test_roster_view_error_no_leak():
    """Test RosterView.on_error uses generic message."""
    from bot.cogs.campaigns import RosterView

    view = RosterView(db=None)
    interaction = _make_interaction(response_done=False)
    error = RuntimeError("SELECT * FROM campaigns WHERE id=5; table not found")

    with patch("bot.cogs.campaigns.log"):
        await view.on_error(interaction, error, MagicMock())

    msg = interaction.response.send_message.call_args[0][0]
    assert "SELECT" not in msg
    assert "campaigns" not in msg
    assert ERROR_REF_PATTERN.match(msg)


@pytest.mark.asyncio
async def test_all_error_handlers_log_with_ref_id():
    """Verify server-side log includes error ref for correlation."""
    from bot.cogs.games import GamesCog

    cog = object.__new__(GamesCog)
    interaction = _make_interaction(response_done=False)
    error = discord.app_commands.AppCommandError("test error")

    with patch("bot.cogs.games.log") as mock_log:
        await cog.cog_app_command_error(interaction, error)

    msg = interaction.response.send_message.call_args[0][0]
    ref_match = re.search(r"[0-9a-f]{8}", msg)
    assert ref_match

    log_format = mock_log.exception.call_args[0][0]
    log_ref = mock_log.exception.call_args[0][1]
    assert "[%s]" in log_format
    assert log_ref == ref_match.group()
