"""Tests for session autopilot schema migration."""

import pytest


@pytest.mark.asyncio
async def test_session_autopilot_schema(db):
    cols = {r["name"] for r in await db.fetch_all("PRAGMA table_info(campaigns)")}
    assert "auto_confirm" in cols
    assert "lead_time_days" in cols
    assert "rsvp_cutoff_hours" in cols
    await db.execute("SELECT * FROM session_confirmations LIMIT 0")
    await db.execute("SELECT * FROM backfill_requests LIMIT 0")


@pytest.mark.asyncio
async def test_v11_reschedule_tables_created(db):
    tables = await db.fetch_all(
        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'reschedule_%'"
    )
    table_names = {r["name"] for r in tables}
    assert "reschedule_polls" in table_names
    assert "reschedule_poll_dates" in table_names
    assert "reschedule_poll_responses" in table_names


@pytest.mark.asyncio
async def test_v11_reschedule_deadline_column(db):
    cols = {r["name"] for r in await db.fetch_all("PRAGMA table_info(campaigns)")}
    assert "reschedule_deadline_hours" in cols


@pytest.mark.asyncio
async def test_v11_session_status_accepts_rescheduling(db):
    """Session status CHECK accepts 'rescheduling'."""
    from bot.db import queries

    await queries.ensure_guild(db, 999)
    await queries.ensure_user(db, 999)
    cid = await queries.create_campaign(
        db, 999, 999, "Test", "", day_of_week=0, block="evening", session_count=1
    )
    sid = await queries.create_session_row(db, cid, 99, "2099-01-01")
    await db.execute("UPDATE sessions SET status = 'rescheduling' WHERE id = ?", (sid,))
    row = await db.fetch_one("SELECT status FROM sessions WHERE id = ?", (sid,))
    assert row["status"] == "rescheduling"
