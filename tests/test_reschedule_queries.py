"""Tests for reschedule poll query functions."""

from __future__ import annotations

import datetime

import pytest

from bot.db import queries

GUILD_ID = 100
DM_ID = 200
P1, P2, P3 = 301, 302, 303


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
        "UPDATE campaigns SET auto_confirm=1, lead_time_days=7 WHERE id=?",
        (cid,),
    )
    for uid in (P1, P2, P3):
        await queries.add_to_roster(db, GUILD_ID, cid, uid)
    yesterday = datetime.date.today() - datetime.timedelta(days=1)
    sid = await queries.create_session_row(db, cid, 1, yesterday.isoformat())
    return cid, sid


@pytest.mark.asyncio
async def test_create_and_get_poll(db):
    cid, sid = await _setup(db)
    deadline = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=24)).isoformat()
    poll_id = await queries.create_reschedule_poll(
        db,
        sid,
        GUILD_ID,
        DM_ID,
        deadline,
        [{"date": "2026-12-22", "block": "evening"}],
    )
    assert poll_id > 0
    poll = await queries.get_reschedule_poll(db, poll_id, GUILD_ID)
    assert poll is not None
    assert poll["status"] == "collecting"
    assert poll["initiated_by"] == DM_ID
    assert poll["session_id"] == sid


@pytest.mark.asyncio
async def test_get_active_poll_for_session(db):
    cid, sid = await _setup(db)
    deadline = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=24)).isoformat()
    poll_id = await queries.create_reschedule_poll(
        db, sid, GUILD_ID, DM_ID, deadline, [{"date": "2026-12-22", "block": "evening"}]
    )
    active = await queries.get_active_poll_for_session(db, sid, GUILD_ID)
    assert active is not None
    assert active["id"] == poll_id


@pytest.mark.asyncio
async def test_no_active_poll_when_none_exists(db):
    cid, sid = await _setup(db)
    active = await queries.get_active_poll_for_session(db, sid, GUILD_ID)
    assert active is None


@pytest.mark.asyncio
async def test_record_and_summarize_responses(db):
    cid, sid = await _setup(db)
    deadline = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=24)).isoformat()
    poll_id = await queries.create_reschedule_poll(
        db,
        sid,
        GUILD_ID,
        DM_ID,
        deadline,
        [
            {"date": "2026-12-22", "block": "evening"},
            {"date": "2026-12-23", "block": "evening"},
        ],
    )
    await queries.record_poll_response(db, poll_id, P1, "2026-12-22", True, GUILD_ID)
    await queries.record_poll_response(db, poll_id, P2, "2026-12-22", False, GUILD_ID)
    await queries.record_poll_response(db, poll_id, P1, "2026-12-23", True, GUILD_ID)

    summary = await queries.get_poll_summary(db, poll_id, GUILD_ID)
    assert summary["2026-12-22"]["available"] == 1
    assert summary["2026-12-22"]["total"] == 2
    assert P1 in summary["2026-12-22"]["users"]
    assert summary["2026-12-23"]["available"] == 1


@pytest.mark.asyncio
async def test_get_poll_responses(db):
    cid, sid = await _setup(db)
    deadline = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=24)).isoformat()
    poll_id = await queries.create_reschedule_poll(
        db, sid, GUILD_ID, DM_ID, deadline, [{"date": "2026-12-22", "block": "evening"}]
    )
    await queries.record_poll_response(db, poll_id, P1, "2026-12-22", True, GUILD_ID)
    responses = await queries.get_poll_responses(db, poll_id, GUILD_ID)
    assert len(responses) == 1
    assert responses[0]["user_id"] == P1
    assert responses[0]["available"] == 1


@pytest.mark.asyncio
async def test_resolve_poll_updates_session(db):
    cid, sid = await _setup(db)
    deadline = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=24)).isoformat()
    poll_id = await queries.create_reschedule_poll(
        db, sid, GUILD_ID, DM_ID, deadline, [{"date": "2026-12-22", "block": "evening"}]
    )
    await db.execute("UPDATE sessions SET status = 'rescheduling' WHERE id = ?", (sid,))

    await queries.resolve_poll(db, poll_id, GUILD_ID, "2026-12-22")

    poll = await queries.get_reschedule_poll(db, poll_id, GUILD_ID)
    assert poll["status"] == "resolved"
    sess = await db.fetch_one("SELECT status, date FROM sessions WHERE id = ?", (sid,))
    assert sess["status"] == "scheduled"
    assert sess["date"] == "2026-12-22"


@pytest.mark.asyncio
async def test_cancel_poll_reverts_session(db):
    cid, sid = await _setup(db)
    deadline = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=24)).isoformat()
    poll_id = await queries.create_reschedule_poll(
        db, sid, GUILD_ID, DM_ID, deadline, [{"date": "2026-12-22", "block": "evening"}]
    )
    await db.execute("UPDATE sessions SET status = 'rescheduling' WHERE id = ?", (sid,))

    await queries.cancel_poll(db, poll_id, GUILD_ID)

    poll = await queries.get_reschedule_poll(db, poll_id, GUILD_ID)
    assert poll["status"] == "cancelled"
    sess = await db.fetch_one("SELECT status FROM sessions WHERE id = ?", (sid,))
    assert sess["status"] == "scheduled"


@pytest.mark.asyncio
async def test_extend_poll_deadline(db):
    cid, sid = await _setup(db)
    original = datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=24)
    deadline = original.isoformat()
    poll_id = await queries.create_reschedule_poll(
        db, sid, GUILD_ID, DM_ID, deadline, [{"date": "2026-12-22", "block": "evening"}]
    )
    new_deadline = await queries.extend_poll_deadline(db, poll_id, GUILD_ID, 24)
    assert new_deadline > deadline


@pytest.mark.asyncio
async def test_get_expired_polls(db):
    cid, sid = await _setup(db)
    past = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=1)).isoformat()
    poll_id = await queries.create_reschedule_poll(
        db, sid, GUILD_ID, DM_ID, past, [{"date": "2026-12-22", "block": "evening"}]
    )
    expired = await queries.get_expired_polls(db, GUILD_ID)
    assert any(p["id"] == poll_id for p in expired)


@pytest.mark.asyncio
async def test_response_on_resolved_poll_is_noop(db):
    """Review Focus #4: player responds after poll resolved."""
    cid, sid = await _setup(db)
    deadline = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=24)).isoformat()
    poll_id = await queries.create_reschedule_poll(
        db, sid, GUILD_ID, DM_ID, deadline, [{"date": "2026-12-22", "block": "evening"}]
    )
    await db.execute("UPDATE sessions SET status = 'rescheduling' WHERE id = ?", (sid,))
    await queries.resolve_poll(db, poll_id, GUILD_ID, "2026-12-22")

    recorded = await queries.record_poll_response(
        db, poll_id, P1, "2026-12-22", True, GUILD_ID
    )
    assert recorded is False
    responses = await queries.get_poll_responses(db, poll_id, GUILD_ID)
    assert len(responses) == 0


@pytest.mark.asyncio
async def test_resolve_cancelled_poll_is_noop(db):
    """Bug fix: resolve_poll guards against re-resolving cancelled polls."""
    cid, sid = await _setup(db)
    deadline = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=24)).isoformat()
    poll_id = await queries.create_reschedule_poll(
        db, sid, GUILD_ID, DM_ID, deadline, [{"date": "2026-12-22", "block": "evening"}]
    )
    await db.execute("UPDATE sessions SET status = 'rescheduling' WHERE id = ?", (sid,))
    await queries.cancel_poll(db, poll_id, GUILD_ID)

    await queries.resolve_poll(db, poll_id, GUILD_ID, "2026-12-22")

    poll = await queries.get_reschedule_poll(db, poll_id, GUILD_ID)
    assert poll["status"] == "cancelled"
    sess = await db.fetch_one("SELECT status FROM sessions WHERE id = ?", (sid,))
    assert sess["status"] == "scheduled"


@pytest.mark.asyncio
async def test_extend_expired_poll_reactivates(db):
    """Bug fix: extending expired poll resets status to collecting."""
    cid, sid = await _setup(db)
    past = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=1)).isoformat()
    poll_id = await queries.create_reschedule_poll(
        db, sid, GUILD_ID, DM_ID, past, [{"date": "2026-12-22", "block": "evening"}]
    )
    await db.execute(
        "UPDATE reschedule_polls SET status = 'expired' WHERE id = ?", (poll_id,)
    )

    new_deadline = await queries.extend_poll_deadline(db, poll_id, GUILD_ID, 24)
    assert new_deadline > past

    poll = await queries.get_reschedule_poll(db, poll_id, GUILD_ID)
    assert poll["status"] == "collecting"


@pytest.mark.asyncio
async def test_poll_dates_stored(db):
    cid, sid = await _setup(db)
    deadline = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=24)).isoformat()
    dates = [
        {"date": "2026-12-22", "block": "evening"},
        {"date": "2026-12-23", "block": "afternoon"},
    ]
    poll_id = await queries.create_reschedule_poll(
        db, sid, GUILD_ID, DM_ID, deadline, dates
    )
    rows = await db.fetch_all(
        "SELECT date, block FROM reschedule_poll_dates WHERE poll_id = ?", (poll_id,)
    )
    stored = {(r["date"], r["block"]) for r in rows}
    assert ("2026-12-22", "evening") in stored
    assert ("2026-12-23", "afternoon") in stored
