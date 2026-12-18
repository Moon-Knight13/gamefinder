"""Tests for reschedule views: init, poll, and result."""

from __future__ import annotations

import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from bot.db import queries

GUILD = 1000
DM_ID = 2000
P1, P2, P3 = 2001, 2002, 2003


def _make_embed_message(footer_text: str):
    msg = MagicMock()
    embed = MagicMock()
    embed.footer = MagicMock()
    embed.footer.text = footer_text
    msg.embeds = [embed]
    msg.delete = AsyncMock()
    return msg


def _make_interaction(user_id: int, message=None, guild_id: int = GUILD):
    interaction = MagicMock()
    interaction.user = MagicMock()
    interaction.user.id = user_id
    interaction.user.display_name = f"User{user_id}"
    interaction.guild_id = guild_id
    interaction.guild = MagicMock()
    interaction.guild.get_member = MagicMock(return_value=None)
    interaction.message = message
    interaction.response = MagicMock()
    interaction.response.send_message = AsyncMock()
    interaction.response.is_done = MagicMock(return_value=False)
    interaction.followup = MagicMock()
    interaction.followup.send = AsyncMock()
    interaction.client = MagicMock()
    interaction.client.db = None
    interaction.client.guilds = []
    return interaction


async def _setup(db):
    await queries.ensure_guild(db, GUILD)
    for uid in (DM_ID, P1, P2, P3):
        await queries.ensure_user(db, uid)
    cid = await queries.create_campaign(
        db,
        GUILD,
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
        await queries.add_to_roster(db, GUILD, cid, uid)
    sid = await queries.create_session_row(db, cid, 1, "2026-12-20")
    return cid, sid


@pytest.mark.asyncio
async def test_reschedule_button_only_works_for_creator(db):
    """Non-creator tapping Reschedule gets rejection."""
    from bot.cogs.autopilot import SessionConfirmView

    _, sid = await _setup(db)
    view = SessionConfirmView(db)
    msg = _make_embed_message(f"Session #{sid}")
    interaction = _make_interaction(P1, message=msg)

    await view.reschedule.callback(interaction)

    interaction.response.send_message.assert_called_once()
    call_kwargs = interaction.response.send_message.call_args
    assert "creator" in call_kwargs[0][0].lower() or "creator" in str(call_kwargs).lower()


@pytest.mark.asyncio
async def test_reschedule_button_works_for_creator(db):
    """Creator tapping Reschedule gets init view."""
    from bot.cogs.autopilot import SessionConfirmView

    _, sid = await _setup(db)
    view = SessionConfirmView(db)
    msg = _make_embed_message(f"Session #{sid}")
    interaction = _make_interaction(DM_ID, message=msg)

    await view.reschedule.callback(interaction)

    interaction.response.send_message.assert_called_once()
    call_kwargs = interaction.response.send_message.call_args
    assert call_kwargs[1].get("ephemeral") is True


@pytest.mark.asyncio
async def test_reschedule_blocked_if_poll_already_active(db):
    """Review Focus #1: second reschedule attempt blocked while poll collecting."""
    from bot.cogs.autopilot import SessionConfirmView

    _, sid = await _setup(db)
    deadline = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=24)).isoformat()
    await queries.create_reschedule_poll(
        db, sid, GUILD, DM_ID, deadline, [{"date": "2026-12-22", "block": "evening"}]
    )

    view = SessionConfirmView(db)
    msg = _make_embed_message(f"Session #{sid}")
    interaction = _make_interaction(DM_ID, message=msg)

    await view.reschedule.callback(interaction)

    call_args = interaction.response.send_message.call_args
    assert "already" in str(call_args).lower()


@pytest.mark.asyncio
async def test_send_poll_creates_poll_and_sets_status(db):
    """Sending poll creates DB rows and sets session to rescheduling."""
    from bot.cogs.reschedule import create_and_send_poll

    cid, sid = await _setup(db)
    dates = [{"date": "2026-12-22", "block": "evening"}]
    deadline_hours = 24

    mock_guild = MagicMock()
    members = {}
    for uid in (P1, P2, P3):
        m = MagicMock()
        m.id = uid
        m.send = AsyncMock()
        members[uid] = m
    mock_guild.id = GUILD
    mock_guild.get_member = lambda uid: members.get(uid)

    poll_id = await create_and_send_poll(
        db, sid, GUILD, DM_ID, dates, deadline_hours, mock_guild, cid
    )

    assert poll_id > 0
    sess = await db.fetch_one("SELECT status FROM sessions WHERE id = ?", (sid,))
    assert sess["status"] == "rescheduling"
    poll = await queries.get_reschedule_poll(db, poll_id, GUILD)
    assert poll["status"] == "collecting"

    dm_count = sum(1 for m in members.values() if m.send.called)
    assert dm_count == 3
