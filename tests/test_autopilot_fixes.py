"""Tests for session autopilot code-review fixes."""

from __future__ import annotations

import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from bot.cogs.autopilot import (
    BackfillApprovalView,
    CancelSessionButton,
    RescheduleButton,
    SessionConfirmView,
)
from bot.db import queries
from bot.scheduler import _session_confirm_check

GUILD = 1000
DM = 2000
P1, P2, P3 = 3001, 3002, 3003


def _make_embed_message(footer_text: str):
    msg = MagicMock()
    embed = MagicMock()
    embed.footer = MagicMock()
    embed.footer.text = footer_text
    msg.embeds = [embed]
    msg.delete = AsyncMock()
    return msg


def _make_member(uid):
    m = MagicMock()
    m.id = uid
    m.send = AsyncMock()
    m.display_name = f"Player{uid}"
    m.mention = f"<@{uid}>"
    return m


def _make_interaction(user_id, message=None, db=None):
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
    interaction.client.db = db
    interaction.client.guilds = []
    return interaction


def _make_guild(members=None):
    member_map = members or {}
    guild = SimpleNamespace(
        id=GUILD,
        name="TestGuild",
        get_member=lambda uid: member_map.get(uid),
        create_scheduled_event=AsyncMock(return_value=SimpleNamespace(id=99999)),
    )
    return guild


def _make_bot(db, guilds):
    return SimpleNamespace(db=db, guilds=guilds)


async def _setup_campaign(db, player_min=3, player_max=6):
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
        player_max=player_max,
    )
    await db.execute(
        "UPDATE campaigns SET auto_confirm=1, lead_time_days=7, rsvp_cutoff_hours=0 WHERE id=?",
        (cid,),
    )
    for uid in (P1, P2, P3):
        await queries.add_to_roster(db, GUILD, cid, uid)
    return cid


# --- C1: Reschedule re-DMs roster ---


@pytest.mark.asyncio
async def test_reschedule_button_dms_roster(db):
    cid = await _setup_campaign(db)
    sid = await queries.create_session_row(db, cid, 1, "2026-12-20")
    for uid in (P1, P2, P3):
        await queries.create_confirmation(db, sid, uid)

    btn = RescheduleButton(session_id=sid, date="2026-12-21", block="evening", label="test")
    members = {uid: _make_member(uid) for uid in (DM, P1, P2, P3)}
    guild = _make_guild(members)

    interaction = _make_interaction(DM, db=db)
    interaction.client.guilds = [guild]
    await btn.callback(interaction)

    for uid in (P1, P2, P3):
        assert members[uid].send.called, f"Player {uid} not DM'd after reschedule"


# --- C2: Cancel notifies roster ---


@pytest.mark.asyncio
async def test_cancel_button_dms_roster(db):
    cid = await _setup_campaign(db)
    sid = await queries.create_session_row(db, cid, 1, "2026-12-20")
    for uid in (P1, P2, P3):
        await queries.create_confirmation(db, sid, uid)

    btn = CancelSessionButton(session_id=sid)
    members = {uid: _make_member(uid) for uid in (DM, P1, P2, P3)}
    guild = _make_guild(members)

    interaction = _make_interaction(DM, db=db)
    interaction.client.guilds = [guild]
    await btn.callback(interaction)

    for uid in (P1, P2, P3):
        assert members[uid].send.called, f"Player {uid} not DM'd after cancel"


# --- C4: Lead time validation ---


@pytest.mark.asyncio
async def test_lead_time_less_than_cutoff_rejected(db):
    cid = await _setup_campaign(db)
    err = await queries.update_campaign_autopilot(
        db,
        cid,
        GUILD,
        lead_time_days=1,
        rsvp_cutoff_hours=48,
    )
    assert err is not None
    assert "Lead time" in err


@pytest.mark.asyncio
async def test_lead_time_greater_than_cutoff_accepted(db):
    cid = await _setup_campaign(db)
    err = await queries.update_campaign_autopilot(
        db,
        cid,
        GUILD,
        lead_time_days=7,
        rsvp_cutoff_hours=24,
    )
    assert err is None


# --- I1: Session status check on confirm ---


@pytest.mark.asyncio
async def test_confirm_on_cancelled_session_rejected(db):
    cid = await _setup_campaign(db)
    sid = await queries.create_session_row(db, cid, 1, "2026-12-20")
    await queries.create_confirmation(db, sid, P1)
    await db.execute("UPDATE sessions SET status='cancelled' WHERE id=?", (sid,))

    view = SessionConfirmView(db)
    msg = _make_embed_message(f"Session #{sid}")
    interaction = _make_interaction(P1, message=msg, db=db)
    await view.confirm.callback(interaction)

    call_args = interaction.response.send_message.call_args
    assert "no longer active" in call_args[0][0]


# --- I2: Creator permission on backfill approve ---


@pytest.mark.asyncio
async def test_backfill_accept_non_creator_rejected(db):
    cid = await _setup_campaign(db)
    await queries.ensure_user(db, 9999)
    rid = await queries.create_backfill_request(db, cid, 9999)

    view = BackfillApprovalView(db, rid)
    msg = _make_embed_message(f"Request #{rid}")
    interaction = _make_interaction(P1, message=msg, db=db)
    await view.accept.callback(interaction)

    call_args = interaction.response.send_message.call_args
    assert "Only the campaign creator" in call_args[0][0]


@pytest.mark.asyncio
async def test_backfill_decline_non_creator_rejected(db):
    cid = await _setup_campaign(db)
    await queries.ensure_user(db, 9999)
    rid = await queries.create_backfill_request(db, cid, 9999)

    view = BackfillApprovalView(db, rid)
    msg = _make_embed_message(f"Request #{rid}")
    interaction = _make_interaction(P1, message=msg, db=db)
    await view.decline.callback(interaction)

    call_args = interaction.response.send_message.call_args
    assert "Only the campaign creator" in call_args[0][0]


# --- I3: Backfill accept when roster full ---


@pytest.mark.asyncio
async def test_backfill_accept_roster_full(db):
    cid = await _setup_campaign(db, player_min=3, player_max=3)
    await queries.ensure_user(db, 9999)
    rid = await queries.create_backfill_request(db, cid, 9999)

    view = BackfillApprovalView(db, rid)
    msg = _make_embed_message(f"Request #{rid}")
    interaction = _make_interaction(DM, message=msg, db=db)
    await view.accept.callback(interaction)

    call_args = interaction.response.send_message.call_args
    assert "full" in call_args[0][0].lower()


# --- I4: Evaluated flag prevents re-processing ---


@pytest.mark.asyncio
async def test_evaluated_session_not_reprocessed(db):
    cid = await _setup_campaign(db)
    yesterday = datetime.date.today() - datetime.timedelta(days=1)
    sid = await queries.create_session_row(db, cid, 1, yesterday.isoformat())
    for uid in (P1, P2, P3):
        await queries.create_confirmation(db, sid, uid)
        await queries.update_confirmation(db, sid, uid, "confirmed")
    await db.execute("UPDATE sessions SET evaluated=1 WHERE id=?", (sid,))

    dm_member = _make_member(DM)
    members = {DM: dm_member, P1: _make_member(P1), P2: _make_member(P2), P3: _make_member(P3)}
    guild = _make_guild(members)
    bot = _make_bot(db, [guild])

    await _session_confirm_check(bot)
    row = await db.fetch_one("SELECT status FROM sessions WHERE id=?", (sid,))
    assert row["status"] == "scheduled"


# --- I6: Guild-id scoping ---


@pytest.mark.asyncio
async def test_create_session_row_wrong_guild_returns_zero(db):
    cid = await _setup_campaign(db)
    sid = await queries.create_session_row(db, cid, 1, "2026-12-20", guild_id=9999)
    assert sid == 0


@pytest.mark.asyncio
async def test_get_session_confirmations_scoped_by_guild(db):
    cid = await _setup_campaign(db)
    sid = await queries.create_session_row(db, cid, 1, "2026-12-20")
    await queries.create_confirmation(db, sid, P1)

    confs = await queries.get_session_confirmations(db, sid, guild_id=GUILD)
    assert len(confs) == 1

    confs_wrong = await queries.get_session_confirmations(db, sid, guild_id=9999)
    assert len(confs_wrong) == 0


@pytest.mark.asyncio
async def test_create_backfill_request_wrong_guild_returns_zero(db):
    cid = await _setup_campaign(db)
    await queries.ensure_user(db, 9999)
    rid = await queries.create_backfill_request(db, cid, 9999, guild_id=8888)
    assert rid == 0


@pytest.mark.asyncio
async def test_get_pending_backfill_requests_scoped(db):
    cid = await _setup_campaign(db)
    await queries.ensure_user(db, 9999)
    await queries.create_backfill_request(db, cid, 9999)

    pending = await queries.get_pending_backfill_requests(db, cid, guild_id=GUILD)
    assert len(pending) == 1

    pending_wrong = await queries.get_pending_backfill_requests(db, cid, guild_id=8888)
    assert len(pending_wrong) == 0
