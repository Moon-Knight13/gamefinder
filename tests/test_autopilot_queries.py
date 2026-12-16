"""Tests for session autopilot query functions."""

import datetime

import pytest

from bot.db import queries

GUILD = 1000
USER_DM = 2000
USER_P1 = 2001
USER_P2 = 2002
USER_P3 = 2003


async def _setup_campaign(db, auto_confirm=1, lead_time_days=7, rsvp_cutoff_hours=24):
    await queries.ensure_guild(db, GUILD)
    await queries.ensure_user(db, USER_DM)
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
    await db.execute(
        "UPDATE campaigns SET auto_confirm=?, lead_time_days=?, rsvp_cutoff_hours=? WHERE id=?",
        (auto_confirm, lead_time_days, rsvp_cutoff_hours, cid),
    )
    for uid in (USER_P1, USER_P2, USER_P3):
        await queries.ensure_user(db, uid)
        await queries.add_to_roster(db, GUILD, cid, uid)
    return cid


@pytest.mark.asyncio
async def test_create_session_row_idempotent(db):
    cid = await _setup_campaign(db)
    sid1 = await queries.create_session_row(db, cid, 1, "2026-12-20")
    sid2 = await queries.create_session_row(db, cid, 1, "2026-12-20")
    assert sid1 == sid2
    assert sid1 > 0


@pytest.mark.asyncio
async def test_get_pending_sessions(db):
    cid = await _setup_campaign(db, lead_time_days=7)
    target = (datetime.date.today() + datetime.timedelta(days=7)).isoformat()
    await queries.create_session_row(db, cid, 1, target)
    results = await queries.get_pending_sessions(db, GUILD, target)
    assert len(results) >= 1
    assert any(r["campaign_id"] == cid for r in results)


@pytest.mark.asyncio
async def test_confirmation_lifecycle(db):
    cid = await _setup_campaign(db)
    sid = await queries.create_session_row(db, cid, 1, "2026-12-20")
    await queries.create_confirmation(db, sid, USER_P1)
    rows = await queries.get_session_confirmations(db, sid)
    assert len(rows) == 1
    assert rows[0]["status"] == "pending"
    await queries.update_confirmation(db, sid, USER_P1, "confirmed")
    rows = await queries.get_session_confirmations(db, sid)
    assert rows[0]["status"] == "confirmed"


@pytest.mark.asyncio
async def test_roster_availability_combines_sources(db):
    cid = await _setup_campaign(db)
    fri = "2026-12-18"
    sat = "2026-12-19"
    await db.execute(
        "INSERT INTO recurring_availability (guild_id, user_id, weekday, block) VALUES (?,?,?,?)",
        (GUILD, USER_P1, 4, "evening"),
    )
    await queries.upsert_availability(db, GUILD, USER_P1, sat, "evening")
    result = await queries.get_roster_availability(db, GUILD, cid, [fri, sat])
    assert USER_P1 in result[fri]
    assert USER_P1 in result[sat]


@pytest.mark.asyncio
async def test_backfill_request_lifecycle(db):
    cid = await _setup_campaign(db)
    await queries.ensure_user(db, 9999)
    rid = await queries.create_backfill_request(db, cid, 9999)
    pending = await queries.get_pending_backfill_requests(db, cid)
    assert len(pending) == 1
    await queries.update_backfill_request(db, rid, "accepted")
    pending = await queries.get_pending_backfill_requests(db, cid)
    assert len(pending) == 0
