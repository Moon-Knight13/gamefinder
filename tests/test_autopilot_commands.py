"""Tests for campaign autopilot command settings."""

import pytest

from bot.db import queries

GUILD = 1000
DM = 2000


async def _setup(db):
    await queries.ensure_guild(db, GUILD)
    await queries.ensure_user(db, DM)
    cid = await queries.create_campaign(
        db,
        GUILD,
        DM,
        "Friday D&D",
        "",
        day_of_week=4,
        block="evening",
        session_count=8,
    )
    return cid


@pytest.mark.asyncio
async def test_create_campaign_with_autopilot_columns(db):
    cid = await _setup(db)
    await db.execute(
        "UPDATE campaigns SET auto_confirm=1, lead_time_days=5, rsvp_cutoff_hours=12 WHERE id=?",
        (cid,),
    )
    campaign = await queries.get_campaign(db, cid, GUILD)
    assert campaign["auto_confirm"] == 1
    assert campaign["lead_time_days"] == 5
    assert campaign["rsvp_cutoff_hours"] == 12


@pytest.mark.asyncio
async def test_update_campaign_autopilot_settings(db):
    cid = await _setup(db)
    await queries.update_campaign_autopilot(
        db,
        cid,
        GUILD,
        auto_confirm=1,
        lead_time_days=3,
    )
    campaign = await queries.get_campaign(db, cid, GUILD)
    assert campaign["auto_confirm"] == 1
    assert campaign["lead_time_days"] == 3
    assert campaign["rsvp_cutoff_hours"] == 24


@pytest.mark.asyncio
async def test_campaign_status_with_confirmations(db):
    cid = await _setup(db)
    await db.execute("UPDATE campaigns SET auto_confirm=1 WHERE id=?", (cid,))
    sid = await queries.create_session_row(db, cid, 1, "2026-12-20")
    for uid in (3001, 3002, 3003):
        await queries.ensure_user(db, uid)
        await queries.add_to_roster(db, GUILD, cid, uid)
        await queries.create_confirmation(db, sid, uid)
    await queries.update_confirmation(db, sid, 3001, "confirmed")
    await queries.update_confirmation(db, sid, 3002, "confirmed")

    confs = await queries.get_session_confirmations(db, sid)
    confirmed = sum(1 for c in confs if c["status"] == "confirmed")
    pending = sum(1 for c in confs if c["status"] == "pending")
    assert confirmed == 2
    assert pending == 1
