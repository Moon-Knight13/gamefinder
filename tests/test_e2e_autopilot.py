"""E2E tests for Session Autopilot: confirmation loop, reschedule, backfill."""

from __future__ import annotations

import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from bot.cogs.autopilot import (
    BackfillApprovalView,
    CancelSessionButton,
    check_vacancy,
)
from bot.db import queries
from bot.scheduler import _session_confirm_check, _session_confirm_send

GUILD = 5000
DM = 5100
P1, P2, P3 = 5201, 5202, 5203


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
        name="E2E-Guild",
        get_member=lambda uid: member_map.get(uid),
        get_channel=lambda cid: channel,
        create_scheduled_event=AsyncMock(return_value=SimpleNamespace(id=99999)),
    )
    return guild


def _make_bot(db, guilds):
    return SimpleNamespace(db=db, guilds=guilds)


def _make_embed_message(footer_text):
    msg = MagicMock()
    embed = MagicMock()
    embed.footer = MagicMock()
    embed.footer.text = footer_text
    msg.embeds = [embed]
    msg.delete = AsyncMock()
    return msg


def _make_interaction(user_id, message=None):
    interaction = MagicMock()
    interaction.user = MagicMock()
    interaction.user.id = user_id
    interaction.user.display_name = f"User{user_id}"
    interaction.guild_id = GUILD
    interaction.guild = MagicMock()
    interaction.guild.get_member = MagicMock(return_value=None)
    interaction.message = message
    interaction.response = MagicMock()
    interaction.response.send_message = AsyncMock()
    interaction.response.is_done = MagicMock(return_value=False)
    interaction.client = MagicMock()
    interaction.client.db = None
    return interaction


async def _setup(db, lead_time_days=7, player_min=3):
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
    await db.execute(
        "UPDATE campaigns SET auto_confirm=1, lead_time_days=?, rsvp_cutoff_hours=0 WHERE id=?",
        (lead_time_days, cid),
    )
    for uid in (P1, P2, P3):
        await queries.add_to_roster(db, GUILD, cid, uid)
    return cid


@pytest.mark.asyncio
async def test_e2e_session_confirmed(db):
    cid = await _setup(db, lead_time_days=7)
    target = datetime.date.today() + datetime.timedelta(days=7)
    sid = await queries.create_session_row(db, cid, 1, target.isoformat())

    members = {uid: _make_member(uid) for uid in (DM, P1, P2, P3)}
    guild = _make_guild(members)
    bot = _make_bot(db, [guild])

    # Send confirmations
    await _session_confirm_send(bot)
    confs = await queries.get_session_confirmations(db, sid)
    assert len(confs) == 3

    # All confirm
    for uid in (P1, P2, P3):
        await queries.update_confirmation(db, sid, uid, "confirmed")

    # Check quorum — session date must be past for cutoff=0 to trigger
    yesterday = datetime.date.today() - datetime.timedelta(days=1)
    await db.execute(
        "UPDATE sessions SET date = ? WHERE id = ?",
        (yesterday.isoformat(), sid),
    )
    await _session_confirm_check(bot)

    row = await db.fetch_one("SELECT status FROM sessions WHERE id = ?", (sid,))
    assert row["status"] == "completed"
    assert members[DM].send.called


@pytest.mark.asyncio
async def test_e2e_quorum_not_met_dm_gets_alternatives(db):
    cid = await _setup(db, lead_time_days=7)
    yesterday = datetime.date.today() - datetime.timedelta(days=1)
    sid = await queries.create_session_row(db, cid, 1, yesterday.isoformat())

    for uid in (P1, P2, P3):
        await queries.create_confirmation(db, sid, uid)
    await queries.update_confirmation(db, sid, P1, "confirmed")
    await queries.update_confirmation(db, sid, P2, "declined")
    await queries.update_confirmation(db, sid, P3, "declined")

    dm_member = _make_member(DM)
    members = {DM: dm_member, P1: _make_member(P1)}
    guild = _make_guild(members)
    bot = _make_bot(db, [guild])

    await _session_confirm_check(bot)
    assert dm_member.send.called


@pytest.mark.asyncio
async def test_e2e_cancel_session(db):
    cid = await _setup(db)
    sid = await queries.create_session_row(db, cid, 1, "2026-12-20")
    await queries.create_confirmation(db, sid, P1)

    btn = CancelSessionButton(session_id=sid)
    interaction = _make_interaction(DM)
    interaction.client.db = db
    await btn.callback(interaction)

    row = await db.fetch_one("SELECT status FROM sessions WHERE id = ?", (sid,))
    assert row["status"] == "cancelled"
    confs = await queries.get_session_confirmations(db, sid)
    assert all(c["status"] == "declined" for c in confs)


@pytest.mark.asyncio
async def test_e2e_backfill_full_flow(db):
    cid = await _setup(db, player_min=3)
    await queries.remove_from_roster(db, GUILD, cid, P3)

    # Vacancy check DMs creator
    dm_member = _make_member(DM)
    members = {DM: dm_member}
    guild = _make_guild(members)
    bot = _make_bot(db, [guild])
    await check_vacancy(bot, GUILD, cid)
    assert dm_member.send.called

    # New player requests to join
    await queries.ensure_user(db, 9999)
    rid = await queries.create_backfill_request(db, cid, 9999)

    # DM accepts
    view = BackfillApprovalView(db, rid)
    msg = _make_embed_message(f"Request #{rid}")
    interaction = _make_interaction(DM, message=msg)
    await view.accept.callback(interaction)

    roster = await queries.get_roster(db, GUILD, cid)
    active = [r for r in roster if r["status"] == "active"]
    assert any(r["user_id"] == 9999 for r in active)
    assert len(active) == 3
