"""End-to-end tests for DM-initiated reschedule flow."""

from __future__ import annotations

import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from bot.cogs.reschedule import (
    _CancelFromResultButton,
    _ConfirmDateButton,
    _ExtendDeadlineButton,
    create_and_send_poll,
)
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
    target = datetime.date.today() + datetime.timedelta(days=3)
    sid = await queries.create_session_row(db, cid, 1, target.isoformat())
    return cid, sid


@pytest.mark.asyncio
async def test_full_reschedule_happy_path(db):
    """DM initiates → players respond → DM confirms → session rescheduled."""
    cid, sid = await _setup(db)
    members = {uid: _make_member(uid) for uid in (DM_ID, P1, P2, P3)}
    guild = _make_guild(GUILD_ID, members)

    new_date = (datetime.date.today() + datetime.timedelta(days=5)).isoformat()
    dates = [{"date": new_date, "block": "evening"}]

    poll_id = await create_and_send_poll(db, sid, GUILD_ID, DM_ID, dates, 24, guild, cid)

    sess = await db.fetch_one("SELECT status FROM sessions WHERE id = ?", (sid,))
    assert sess["status"] == "rescheduling"

    for uid in (P1, P2, P3):
        await queries.record_poll_response(db, poll_id, uid, new_date, True, GUILD_ID)

    summary = await queries.get_poll_summary(db, poll_id, GUILD_ID)
    assert summary[new_date]["available"] == 3

    await queries.resolve_poll(db, poll_id, GUILD_ID, new_date)

    sess = await db.fetch_one("SELECT status, date FROM sessions WHERE id = ?", (sid,))
    assert sess["status"] == "scheduled"
    assert sess["date"] == new_date

    poll = await queries.get_reschedule_poll(db, poll_id, GUILD_ID)
    assert poll["status"] == "resolved"


@pytest.mark.asyncio
async def test_full_reschedule_cancel_flow(db):
    """DM initiates → timeout → DM cancels session."""
    cid, sid = await _setup(db)
    past = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=1)).isoformat()
    poll_id = await queries.create_reschedule_poll(
        db, sid, GUILD_ID, DM_ID, past, [{"date": "2026-12-25", "block": "evening"}]
    )
    await db.execute("UPDATE sessions SET status = 'rescheduling' WHERE id = ?", (sid,))

    dm_member = _make_member(DM_ID)
    members = {DM_ID: dm_member}
    guild = _make_guild(GUILD_ID, members)
    guild.fetch_member = AsyncMock(return_value=dm_member)
    bot = _make_bot(db, [guild])

    await _reschedule_poll_check(bot)

    poll = await queries.get_reschedule_poll(db, poll_id, GUILD_ID)
    assert poll["status"] == "expired"
    assert dm_member.send.called

    await queries.cancel_poll(db, poll_id, GUILD_ID)
    await db.execute(
        "UPDATE sessions SET status = 'cancelled', evaluated = 1 WHERE id = ?", (sid,)
    )

    sess = await db.fetch_one("SELECT status FROM sessions WHERE id = ?", (sid,))
    assert sess["status"] == "cancelled"


@pytest.mark.asyncio
async def test_confirm_past_date_rejected(db):
    """Review Focus #5: DM can't confirm a date that's already passed."""
    cid, sid = await _setup(db)
    past_date = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    btn = _ConfirmDateButton(poll_id=1, date=past_date, guild_id=GUILD_ID, meets_quorum=True)

    interaction = MagicMock()
    interaction.client = MagicMock()
    interaction.client.db = db
    interaction.response = MagicMock()
    interaction.response.send_message = AsyncMock()

    await btn.callback(interaction)

    call_args = interaction.response.send_message.call_args
    assert "passed" in str(call_args).lower()


@pytest.mark.asyncio
async def test_extend_deadline_works(db):
    """DM extends deadline by 24h."""
    cid, sid = await _setup(db)
    original = datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=24)
    deadline = original.isoformat()
    poll_id = await queries.create_reschedule_poll(
        db, sid, GUILD_ID, DM_ID, deadline, [{"date": "2026-12-25", "block": "evening"}]
    )

    btn = _ExtendDeadlineButton(poll_id=poll_id, guild_id=GUILD_ID)
    interaction = MagicMock()
    interaction.client = MagicMock()
    interaction.client.db = db
    interaction.response = MagicMock()
    interaction.response.send_message = AsyncMock()

    await btn.callback(interaction)

    poll = await queries.get_reschedule_poll(db, poll_id, GUILD_ID)
    assert poll["deadline"] > deadline
    interaction.response.send_message.assert_called_once()


@pytest.mark.asyncio
async def test_cancel_from_result_cancels_session(db):
    """DM cancels from results view."""
    cid, sid = await _setup(db)
    deadline = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=24)).isoformat()
    poll_id = await queries.create_reschedule_poll(
        db, sid, GUILD_ID, DM_ID, deadline, [{"date": "2026-12-25", "block": "evening"}]
    )
    await db.execute("UPDATE sessions SET status = 'rescheduling' WHERE id = ?", (sid,))

    btn = _CancelFromResultButton(poll_id=poll_id, guild_id=GUILD_ID)
    interaction = MagicMock()
    interaction.client = MagicMock()
    interaction.client.db = db
    interaction.client.guilds = [_make_guild(GUILD_ID, {DM_ID: _make_member(DM_ID)})]
    interaction.response = MagicMock()
    interaction.response.send_message = AsyncMock()

    await btn.callback(interaction)

    sess = await db.fetch_one("SELECT status FROM sessions WHERE id = ?", (sid,))
    assert sess["status"] == "cancelled"

    camp = await db.fetch_one("SELECT sessions_completed FROM campaigns WHERE id = ?", (cid,))
    assert camp["sessions_completed"] == 1
