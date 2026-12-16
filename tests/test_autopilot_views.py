"""Tests for session autopilot persistent views."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from bot.cogs.autopilot import (
    BackfillApprovalView,
    BackfillPostView,
    CancelSessionButton,
    SessionConfirmView,
)
from bot.db import queries

GUILD = 1000
USER_DM = 2000
USER_P1 = 2001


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
    interaction.client = MagicMock()
    interaction.client.db = None
    return interaction


async def _setup_data(db):
    await queries.ensure_guild(db, GUILD)
    await queries.ensure_user(db, USER_DM)
    await queries.ensure_user(db, USER_P1)
    cid = await queries.create_campaign(
        db,
        GUILD,
        USER_DM,
        "Friday D&D",
        "",
        day_of_week=4,
        block="evening",
        session_count=8,
    )
    await queries.add_to_roster(db, GUILD, cid, USER_P1)
    sid = await queries.create_session_row(db, cid, 1, "2026-12-20")
    await queries.create_confirmation(db, sid, USER_P1)
    return cid, sid


@pytest.mark.asyncio
async def test_confirm_button_updates_status(db):
    _, sid = await _setup_data(db)
    view = SessionConfirmView(db)
    msg = _make_embed_message(f"Session #{sid}")
    interaction = _make_interaction(USER_P1, message=msg)
    await view.confirm.callback(interaction)
    rows = await queries.get_session_confirmations(db, sid)
    assert rows[0]["status"] == "confirmed"


@pytest.mark.asyncio
async def test_cant_button_updates_status(db):
    _, sid = await _setup_data(db)
    view = SessionConfirmView(db)
    msg = _make_embed_message(f"Session #{sid}")
    interaction = _make_interaction(USER_P1, message=msg)
    await view.cant_make_it.callback(interaction)
    rows = await queries.get_session_confirmations(db, sid)
    assert rows[0]["status"] == "declined"


@pytest.mark.asyncio
async def test_cancel_session_button(db):
    _, sid = await _setup_data(db)
    btn = CancelSessionButton(session_id=sid)
    interaction = _make_interaction(USER_DM)
    interaction.client.db = db
    await btn.callback(interaction)
    row = await db.fetch_one("SELECT status FROM sessions WHERE id = ?", (sid,))
    assert row["status"] == "cancelled"


@pytest.mark.asyncio
async def test_backfill_request_creates_pending(db):
    cid, _ = await _setup_data(db)
    view = BackfillPostView(db)
    msg = _make_embed_message(f"Campaign #{cid}")
    await queries.ensure_user(db, 9999)
    interaction = _make_interaction(9999, message=msg)
    interaction.guild.get_member = MagicMock(return_value=None)
    await view.request_join.callback(interaction)
    pending = await queries.get_pending_backfill_requests(db, cid)
    assert len(pending) == 1
    assert pending[0]["user_id"] == 9999


@pytest.mark.asyncio
async def test_backfill_accept_adds_to_roster(db):
    cid, _ = await _setup_data(db)
    await queries.ensure_user(db, 9999)
    rid = await queries.create_backfill_request(db, cid, 9999)
    view = BackfillApprovalView(db, rid)
    msg = _make_embed_message(f"Request #{rid}")
    interaction = _make_interaction(USER_DM, message=msg)
    await view.accept.callback(interaction)
    roster = await queries.get_roster(db, GUILD, cid)
    assert any(r["user_id"] == 9999 for r in roster)


@pytest.mark.asyncio
async def test_backfill_decline(db):
    cid, _ = await _setup_data(db)
    await queries.ensure_user(db, 9999)
    rid = await queries.create_backfill_request(db, cid, 9999)
    view = BackfillApprovalView(db, rid)
    msg = _make_embed_message(f"Request #{rid}")
    interaction = _make_interaction(USER_DM, message=msg)
    await view.decline.callback(interaction)
    pending = await queries.get_pending_backfill_requests(db, cid)
    assert len(pending) == 0
