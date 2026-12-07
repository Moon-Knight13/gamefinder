"""Tests: scheduler jobs respect per-guild feature gates."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from bot.db import queries
from bot.scheduler import (
    _game_day_pings,
    _game_reminders,
    _purge_stale_availability,
    _update_widgets,
)

GUILD_ID = 100


@pytest.fixture
async def guild_db(db):
    await queries.ensure_guild(db, GUILD_ID)
    return db


def _make_bot(db, guilds):
    bot = SimpleNamespace(db=db, guilds=guilds, get_cog=lambda name: None)
    return bot


def _make_guild(guild_id, channels=None, members=None):
    guild = SimpleNamespace(
        id=guild_id,
        name=f"Guild-{guild_id}",
        get_channel=lambda cid: (channels or {}).get(cid),
        get_member=lambda uid: (members or {}).get(uid),
        fetch_member=AsyncMock(return_value=None),
    )
    return guild


# --- _purge_stale_availability ---


async def test_purge_skips_when_availability_disabled(guild_db):
    await queries.set_feature(guild_db, GUILD_ID, "availability", False)
    guild = _make_guild(GUILD_ID)
    bot = _make_bot(guild_db, [guild])

    with patch.object(queries, "get_guild_config", new_callable=AsyncMock) as mock_cfg:
        await _purge_stale_availability(bot)
        mock_cfg.assert_not_called()


async def test_purge_runs_when_availability_enabled(guild_db):
    guild = _make_guild(GUILD_ID)
    bot = _make_bot(guild_db, [guild])

    with (
        patch.object(queries, "get_guild_config", new_callable=AsyncMock, return_value={"id": 1}),
        patch.object(
            queries, "purge_stale_availability", new_callable=AsyncMock, return_value=0
        ) as mock_purge,
    ):
        await _purge_stale_availability(bot)
        mock_purge.assert_called_once()


# --- _game_reminders ---


async def test_reminders_skip_when_disabled(guild_db):
    await queries.set_feature(guild_db, GUILD_ID, "reminders", False)
    guild = _make_guild(GUILD_ID)
    bot = _make_bot(guild_db, [guild])

    with patch.object(queries, "list_games", new_callable=AsyncMock) as mock_lg:
        await _game_reminders(bot)
        mock_lg.assert_not_called()


async def test_reminders_run_when_enabled(guild_db):
    guild = _make_guild(GUILD_ID)
    bot = _make_bot(guild_db, [guild])

    with patch.object(queries, "list_games", new_callable=AsyncMock, return_value=[]) as mock_lg:
        await _game_reminders(bot)
        assert mock_lg.call_count >= 1


# --- _game_day_pings ---


async def test_day_pings_skip_when_disabled(guild_db):
    await queries.set_feature(guild_db, GUILD_ID, "game_day_pings", False)
    guild = _make_guild(GUILD_ID)
    bot = _make_bot(guild_db, [guild])

    with patch.object(queries, "get_guild_config", new_callable=AsyncMock) as mock_cfg:
        await _game_day_pings(bot)
        mock_cfg.assert_not_called()


async def test_day_pings_run_when_enabled(guild_db):
    guild = _make_guild(GUILD_ID)
    bot = _make_bot(guild_db, [guild])

    with patch.object(
        queries, "get_guild_config", new_callable=AsyncMock, return_value=None
    ) as mock_cfg:
        await _game_day_pings(bot)
        mock_cfg.assert_called_once()


# --- _update_widgets ---


async def test_widgets_skip_when_disabled(guild_db):
    await queries.set_feature(guild_db, GUILD_ID, "widget", False)
    guild = _make_guild(GUILD_ID)
    bot = _make_bot(guild_db, [guild])

    with patch.object(queries, "get_guild_config", new_callable=AsyncMock) as mock_cfg:
        await _update_widgets(bot)
        mock_cfg.assert_not_called()


async def test_widgets_run_when_enabled(guild_db):
    guild = _make_guild(GUILD_ID)
    bot = _make_bot(guild_db, [guild])

    with patch.object(
        queries, "get_guild_config", new_callable=AsyncMock, return_value=None
    ) as mock_cfg:
        await _update_widgets(bot)
        mock_cfg.assert_called_once()


# --- Per-guild isolation: one guild disabled, another enabled ---


async def test_per_guild_isolation(guild_db):
    guild_a = GUILD_ID
    guild_b = 200
    await queries.ensure_guild(guild_db, guild_b)
    await queries.set_feature(guild_db, guild_a, "game_day_pings", False)

    g_a = _make_guild(guild_a)
    g_b = _make_guild(guild_b)
    bot = _make_bot(guild_db, [g_a, g_b])

    with patch.object(
        queries, "get_guild_config", new_callable=AsyncMock, return_value=None
    ) as mock_cfg:
        await _game_day_pings(bot)
        # Only guild_b should reach get_guild_config
        assert mock_cfg.call_count == 1
        assert mock_cfg.call_args[0][1] == guild_b


# --- Idempotent ping/reminder (no duplicate sends on restart) ---


async def test_day_ping_not_sent_twice(guild_db):
    """day_ping_sent flag prevents duplicate channel pings on bot restart."""
    import datetime

    today = datetime.date.today().isoformat()
    await queries.ensure_user(guild_db, 1)
    game_id = await queries.create_game(
        guild_db, GUILD_ID, 1, "Dupe Test", "", today, "evening", 5
    )
    await queries.upsert_rsvp(guild_db, GUILD_ID, game_id, 1, "going")

    channel = SimpleNamespace(send=AsyncMock())
    guild = _make_guild(GUILD_ID, channels={None: None})
    guild.get_channel = lambda cid: channel

    await guild_db.execute(
        "UPDATE guilds SET scheduling_channel_id = ? WHERE guild_id = ?",
        (12345, GUILD_ID),
    )

    bot = _make_bot(guild_db, [guild])

    await _game_day_pings(bot)
    assert channel.send.call_count == 1

    # Second run — should not send again
    await _game_day_pings(bot)
    assert channel.send.call_count == 1


async def test_reminder_not_sent_twice(guild_db):
    """reminder_sent flag prevents duplicate DM reminders on bot restart."""
    import datetime

    tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
    creator_id = 42
    await queries.ensure_user(guild_db, creator_id)
    await queries.create_game(
        guild_db, GUILD_ID, creator_id, "Remind Test", "", tomorrow, "evening", 5
    )

    creator_mock = SimpleNamespace(send=AsyncMock())
    guild = _make_guild(
        GUILD_ID, members={creator_id: creator_mock}
    )
    bot = _make_bot(guild_db, [guild])

    await _game_reminders(bot)
    assert creator_mock.send.call_count == 1

    await _game_reminders(bot)
    assert creator_mock.send.call_count == 1
