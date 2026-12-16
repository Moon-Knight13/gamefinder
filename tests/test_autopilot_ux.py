"""Tests for autopilot button-based UX (no slash commands)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from bot.cogs.autopilot import AutopilotSettingsView
from bot.db import queries

GUILD = 7000
DM = 7100


async def _setup(db):
    await queries.ensure_guild(db, GUILD)
    await queries.ensure_user(db, DM)
    return await queries.create_campaign(
        db,
        GUILD,
        DM,
        "Friday D&D",
        "",
        day_of_week=4,
        block="evening",
        session_count=8,
    )


def _make_interaction():
    interaction = MagicMock()
    interaction.response = MagicMock()
    interaction.response.edit_message = AsyncMock()
    return interaction


@pytest.mark.asyncio
async def test_settings_view_confirm_enables_autopilot(db):
    cid = await _setup(db)
    view = AutopilotSettingsView(db, cid, GUILD)
    view.lead_time = 7
    view.cutoff = 24
    interaction = _make_interaction()
    await view._confirm(interaction)
    campaign = await queries.get_campaign(db, cid, GUILD)
    assert campaign["auto_confirm"] == 1
    assert campaign["lead_time_days"] == 7
    assert campaign["rsvp_cutoff_hours"] == 24


@pytest.mark.asyncio
async def test_settings_view_auto_enables_feature(db):
    cid = await _setup(db)
    assert not await queries.is_feature_enabled(db, GUILD, "session_autopilot")
    view = AutopilotSettingsView(db, cid, GUILD)
    interaction = _make_interaction()
    await view._confirm(interaction)
    assert await queries.is_feature_enabled(db, GUILD, "session_autopilot")


@pytest.mark.asyncio
async def test_settings_view_rejects_bad_lead_cutoff(db):
    cid = await _setup(db)
    view = AutopilotSettingsView(db, cid, GUILD)
    view.lead_time = 1
    view.cutoff = 48
    interaction = _make_interaction()
    await view._confirm(interaction)
    campaign = await queries.get_campaign(db, cid, GUILD)
    assert campaign["auto_confirm"] == 0


@pytest.mark.asyncio
async def test_settings_view_cancel(db):
    cid = await _setup(db)
    view = AutopilotSettingsView(db, cid, GUILD)
    interaction = _make_interaction()
    await view._cancel(interaction)
    campaign = await queries.get_campaign(db, cid, GUILD)
    assert campaign["auto_confirm"] == 0
