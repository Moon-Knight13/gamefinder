"""Tests for session autopilot backfill vacancy detection."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from bot.cogs.autopilot import check_vacancy, post_backfill
from bot.db import queries

GUILD = 1000
DM = 2000
P1, P2, P3 = 3001, 3002, 3003


def _make_member(uid):
    m = MagicMock()
    m.id = uid
    m.send = AsyncMock()
    m.display_name = f"Player{uid}"
    m.mention = f"<@{uid}>"
    return m


def _make_channel():
    ch = MagicMock()
    ch.send = AsyncMock()
    return ch


def _make_guild(members=None, channel=None):
    member_map = members or {}
    guild = SimpleNamespace(
        id=GUILD,
        name="TestGuild",
        get_member=lambda uid: member_map.get(uid),
        get_channel=lambda cid: channel,
    )
    return guild


def _make_bot(db, guilds):
    return SimpleNamespace(db=db, guilds=guilds)


async def _setup(db, player_min=3):
    await queries.ensure_guild(db, GUILD)
    for uid in (DM, P1, P2, P3):
        await queries.ensure_user(db, uid)
    await queries.set_feature(db, GUILD, "session_autopilot", True)
    cid = await queries.create_campaign(
        db,
        GUILD,
        DM,
        "Friday D&D",
        "",
        day_of_week=4,
        block="evening",
        session_count=8,
        player_min=player_min,
    )
    await db.execute("UPDATE campaigns SET auto_confirm=1 WHERE id=?", (cid,))
    for uid in (P1, P2, P3):
        await queries.add_to_roster(db, GUILD, cid, uid)
    return cid


@pytest.mark.asyncio
async def test_check_vacancy_dms_creator_when_below_min(db):
    cid = await _setup(db, player_min=3)
    await queries.remove_from_roster(db, GUILD, cid, P3)
    dm_member = _make_member(DM)
    members = {DM: dm_member}
    guild = _make_guild(members)
    bot = _make_bot(db, [guild])
    await check_vacancy(bot, GUILD, cid)
    assert dm_member.send.called


@pytest.mark.asyncio
async def test_check_vacancy_no_dm_when_above_min(db):
    cid = await _setup(db, player_min=2)
    await queries.remove_from_roster(db, GUILD, cid, P3)
    dm_member = _make_member(DM)
    members = {DM: dm_member}
    guild = _make_guild(members)
    bot = _make_bot(db, [guild])
    await check_vacancy(bot, GUILD, cid)
    assert not dm_member.send.called


@pytest.mark.asyncio
async def test_post_backfill_posts_to_channel(db):
    cid = await _setup(db, player_min=3)
    await queries.remove_from_roster(db, GUILD, cid, P3)
    await queries.ensure_user(db, 9001)
    # Set up guild config with scheduling channel
    await db.execute(
        "UPDATE guilds SET scheduling_channel_id = 999 WHERE guild_id = ?",
        (GUILD,),
    )
    # Add availability for the campaign's day (Friday = weekday 4)
    import datetime

    next_fri = datetime.date.today()
    while next_fri.weekday() != 4:
        next_fri += datetime.timedelta(days=1)
    await queries.upsert_availability(db, GUILD, 9001, next_fri.isoformat(), "evening")
    channel = _make_channel()
    members = {DM: _make_member(DM), 9001: _make_member(9001)}
    guild = _make_guild(members, channel)
    bot = _make_bot(db, [guild])
    await post_backfill(bot, GUILD, cid)
    assert channel.send.called
