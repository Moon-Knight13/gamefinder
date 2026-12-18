"""Tests for session autopilot scheduler jobs."""

from __future__ import annotations

import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from bot.db import queries
from bot.scheduler import _session_confirm_check, _session_confirm_send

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
        create_scheduled_event=AsyncMock(return_value=SimpleNamespace(id=99999)),
    )
    return guild


def _make_bot(db, guilds):
    return SimpleNamespace(db=db, guilds=guilds)


async def _setup(db, lead_time_days=7):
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
        "UPDATE campaigns SET auto_confirm=1, lead_time_days=? WHERE id=?",
        (lead_time_days, cid),
    )
    for uid in (P1, P2, P3):
        await queries.add_to_roster(db, GUILD_ID, cid, uid)
    return cid


@pytest.mark.asyncio
async def test_session_confirm_send_creates_confirmations(db):
    cid = await _setup(db, lead_time_days=7)
    target = datetime.date.today() + datetime.timedelta(days=7)
    sid = await queries.create_session_row(db, cid, 1, target.isoformat())

    members = {uid: _make_member(uid) for uid in (DM_ID, P1, P2, P3)}
    guild = _make_guild(GUILD_ID, members)
    bot = _make_bot(db, [guild])

    await _session_confirm_send(bot)
    confs = await queries.get_session_confirmations(db, sid)
    assert len(confs) == 3
    assert all(c["status"] == "pending" for c in confs)


@pytest.mark.asyncio
async def test_session_confirm_send_skips_already_notified(db):
    cid = await _setup(db, lead_time_days=7)
    target = datetime.date.today() + datetime.timedelta(days=7)
    sid = await queries.create_session_row(db, cid, 1, target.isoformat())
    await queries.create_confirmation(db, sid, P1)

    members = {uid: _make_member(uid) for uid in (DM_ID, P1, P2, P3)}
    guild = _make_guild(GUILD_ID, members)
    bot = _make_bot(db, [guild])

    await _session_confirm_send(bot)
    confs = await queries.get_session_confirmations(db, sid)
    assert len(confs) == 3


@pytest.mark.asyncio
async def test_quorum_met_updates_session(db):
    cid = await _setup(db, lead_time_days=7)
    yesterday = datetime.date.today() - datetime.timedelta(days=1)
    await db.execute("UPDATE campaigns SET rsvp_cutoff_hours=0 WHERE id=?", (cid,))
    sid = await queries.create_session_row(db, cid, 1, yesterday.isoformat())
    for uid in (P1, P2, P3):
        await queries.create_confirmation(db, sid, uid)
        await queries.update_confirmation(db, sid, uid, "confirmed")

    members = {uid: _make_member(uid) for uid in (DM_ID, P1, P2, P3)}
    guild = _make_guild(GUILD_ID, members)
    bot = _make_bot(db, [guild])

    await _session_confirm_check(bot)
    row = await db.fetch_one("SELECT status FROM sessions WHERE id=?", (sid,))
    assert row["status"] == "completed"


@pytest.mark.asyncio
async def test_quorum_not_met_cancels_and_notifies(db):
    cid = await _setup(db, lead_time_days=7)
    yesterday = datetime.date.today() - datetime.timedelta(days=1)
    await db.execute("UPDATE campaigns SET rsvp_cutoff_hours=0 WHERE id=?", (cid,))
    sid = await queries.create_session_row(db, cid, 1, yesterday.isoformat())
    await queries.create_confirmation(db, sid, P1)
    await queries.update_confirmation(db, sid, P1, "confirmed")
    await queries.create_confirmation(db, sid, P2)
    await queries.update_confirmation(db, sid, P2, "declined")
    await queries.create_confirmation(db, sid, P3)
    await queries.update_confirmation(db, sid, P3, "declined")

    members = {uid: _make_member(uid) for uid in (DM_ID, P1, P2, P3)}
    guild = _make_guild(GUILD_ID, members)
    bot = _make_bot(db, [guild])

    await _session_confirm_check(bot)
    dm_member = members[DM_ID]
    assert dm_member.send.called
    row = await db.fetch_one("SELECT status FROM sessions WHERE id=?", (sid,))
    assert row["status"] == "cancelled"


@pytest.mark.asyncio
async def test_quorum_met_advances_campaign_counter(db):
    cid = await _setup(db, lead_time_days=7)
    yesterday = datetime.date.today() - datetime.timedelta(days=1)
    await db.execute(
        "UPDATE campaigns SET rsvp_cutoff_hours=0 WHERE id=?", (cid,)
    )
    sid = await queries.create_session_row(db, cid, 1, yesterday.isoformat())
    for uid in (P1, P2, P3):
        await queries.create_confirmation(db, sid, uid)
        await queries.update_confirmation(db, sid, uid, "confirmed")

    members = {uid: _make_member(uid) for uid in (DM_ID, P1, P2, P3)}
    guild = _make_guild(GUILD_ID, members)
    bot = _make_bot(db, [guild])

    camp = await db.fetch_one("SELECT sessions_completed FROM campaigns WHERE id=?", (cid,))
    assert camp["sessions_completed"] == 0

    await _session_confirm_check(bot)

    camp = await db.fetch_one("SELECT sessions_completed FROM campaigns WHERE id=?", (cid,))
    assert camp["sessions_completed"] == 1


@pytest.mark.asyncio
async def test_quorum_not_met_advances_campaign_counter(db):
    cid = await _setup(db, lead_time_days=7)
    yesterday = datetime.date.today() - datetime.timedelta(days=1)
    await db.execute(
        "UPDATE campaigns SET rsvp_cutoff_hours=0 WHERE id=?", (cid,)
    )
    sid = await queries.create_session_row(db, cid, 1, yesterday.isoformat())
    await queries.create_confirmation(db, sid, P1)
    await queries.update_confirmation(db, sid, P1, "declined")

    members = {uid: _make_member(uid) for uid in (DM_ID, P1, P2, P3)}
    guild = _make_guild(GUILD_ID, members)
    bot = _make_bot(db, [guild])

    camp = await db.fetch_one("SELECT sessions_completed FROM campaigns WHERE id=?", (cid,))
    assert camp["sessions_completed"] == 0

    await _session_confirm_check(bot)

    camp = await db.fetch_one("SELECT sessions_completed FROM campaigns WHERE id=?", (cid,))
    assert camp["sessions_completed"] == 1


@pytest.mark.asyncio
async def test_evaluated_session_not_rechecked(db):
    """Once evaluated, a session should not be returned by get_sessions_at_cutoff."""
    cid = await _setup(db, lead_time_days=7)
    yesterday = datetime.date.today() - datetime.timedelta(days=1)
    await db.execute(
        "UPDATE campaigns SET rsvp_cutoff_hours=0 WHERE id=?", (cid,)
    )
    sid = await queries.create_session_row(db, cid, 1, yesterday.isoformat())
    await queries.create_confirmation(db, sid, P1)
    await queries.update_confirmation(db, sid, P1, "declined")

    members = {uid: _make_member(uid) for uid in (DM_ID, P1, P2, P3)}
    guild = _make_guild(GUILD_ID, members)
    bot = _make_bot(db, [guild])

    await _session_confirm_check(bot)
    members[DM_ID].send.reset_mock()

    await _session_confirm_check(bot)
    assert not members[DM_ID].send.called


@pytest.mark.asyncio
async def test_session_confirm_check_skips_rescheduling_session(db):
    """Sessions with status='rescheduling' are not evaluated by quorum check."""
    cid = await _setup(db, lead_time_days=7)
    yesterday = datetime.date.today() - datetime.timedelta(days=1)
    await db.execute("UPDATE campaigns SET rsvp_cutoff_hours=0 WHERE id=?", (cid,))
    sid = await queries.create_session_row(db, cid, 1, yesterday.isoformat())
    await db.execute("UPDATE sessions SET status = 'rescheduling' WHERE id = ?", (sid,))

    members = {uid: _make_member(uid) for uid in (DM_ID, P1, P2, P3)}
    guild = _make_guild(GUILD_ID, members)
    bot = _make_bot(db, [guild])

    await _session_confirm_check(bot)

    row = await db.fetch_one("SELECT status, evaluated FROM sessions WHERE id=?", (sid,))
    assert row["status"] == "rescheduling"
    assert row["evaluated"] == 0
    assert not members[DM_ID].send.called


@pytest.mark.asyncio
async def test_session_confirm_send_skips_session_with_active_poll(db):
    """_session_confirm_send skips sessions that have an active reschedule poll."""
    cid = await _setup(db, lead_time_days=7)
    target = datetime.date.today() + datetime.timedelta(days=3)
    sid = await queries.create_session_row(db, cid, 1, target.isoformat())
    deadline = (
        datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=24)
    ).isoformat()
    await queries.create_reschedule_poll(
        db, sid, GUILD_ID, DM_ID, deadline, [{"date": "2026-12-22", "block": "evening"}]
    )

    members = {uid: _make_member(uid) for uid in (DM_ID, P1, P2, P3)}
    guild = _make_guild(GUILD_ID, members)
    bot = _make_bot(db, [guild])

    await _session_confirm_send(bot)

    confs = await queries.get_session_confirmations(db, sid)
    assert len(confs) == 0
