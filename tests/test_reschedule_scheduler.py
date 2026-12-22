"""Tests for reschedule poll scheduler job."""

from __future__ import annotations

import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from bot.db import queries
from bot.scheduler import _reschedule_poll_check

GUILD_ID = 100
DM_ID = 200
P1, P2, P3 = 301, 302, 303


def _make_member(uid):
    m = MagicMock()
    m.id = uid
    m.send = AsyncMock()
    m.display_name = f"Player{uid}"
    return m


def _make_guild(guild_id, members=None):
    member_map = members or {}
    guild = SimpleNamespace(
        id=guild_id,
        name=f"Guild-{guild_id}",
        get_member=lambda uid: member_map.get(uid),
        fetch_member=AsyncMock(return_value=None),
    )
    return guild


def _make_bot(db, guilds):
    return SimpleNamespace(db=db, guilds=guilds)


async def _setup(db):
    await queries.ensure_guild(db, GUILD_ID)
    for uid in (DM_ID, P1, P2, P3):
        await queries.ensure_user(db, uid)
    await queries.set_feature(db, GUILD_ID, "session_autopilot", True)
    cid = await queries.create_campaign(
        db,
        GUILD_ID,
        DM_ID,
        "Friday D&D",
        "",
        day_of_week=4,
        block="evening",
        session_count=8,
    )
    await db.execute(
        "UPDATE campaigns SET auto_confirm=1, lead_time_days=7 WHERE id=?", (cid,)
    )
    for uid in (P1, P2, P3):
        await queries.add_to_roster(db, GUILD_ID, cid, uid)
    yesterday = datetime.date.today() - datetime.timedelta(days=1)
    sid = await queries.create_session_row(db, cid, 1, yesterday.isoformat())
    return cid, sid


@pytest.mark.asyncio
async def test_expired_poll_sends_result_to_dm(db):
    cid, sid = await _setup(db)
    past = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=1)).isoformat()
    await queries.create_reschedule_poll(
        db, sid, GUILD_ID, DM_ID, past, [{"date": "2026-12-22", "block": "evening"}]
    )

    dm_member = _make_member(DM_ID)
    members = {DM_ID: dm_member, P1: _make_member(P1), P2: _make_member(P2), P3: _make_member(P3)}
    guild = _make_guild(GUILD_ID, members)
    guild.fetch_member = AsyncMock(return_value=dm_member)
    bot = _make_bot(db, [guild])

    await _reschedule_poll_check(bot)

    assert dm_member.send.called


@pytest.mark.asyncio
async def test_expired_poll_marked_expired(db):
    cid, sid = await _setup(db)
    past = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=1)).isoformat()
    poll_id = await queries.create_reschedule_poll(
        db, sid, GUILD_ID, DM_ID, past, [{"date": "2026-12-22", "block": "evening"}]
    )

    members = {DM_ID: _make_member(DM_ID)}
    guild = _make_guild(GUILD_ID, members)
    guild.fetch_member = AsyncMock(return_value=members[DM_ID])
    bot = _make_bot(db, [guild])

    await _reschedule_poll_check(bot)

    poll = await queries.get_reschedule_poll(db, poll_id, GUILD_ID)
    assert poll["status"] == "expired"


@pytest.mark.asyncio
async def test_non_expired_poll_untouched(db):
    cid, sid = await _setup(db)
    future = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=24)).isoformat()
    poll_id = await queries.create_reschedule_poll(
        db, sid, GUILD_ID, DM_ID, future, [{"date": "2026-12-22", "block": "evening"}]
    )

    members = {DM_ID: _make_member(DM_ID)}
    guild = _make_guild(GUILD_ID, members)
    bot = _make_bot(db, [guild])

    await _reschedule_poll_check(bot)

    poll = await queries.get_reschedule_poll(db, poll_id, GUILD_ID)
    assert poll["status"] == "collecting"
