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
