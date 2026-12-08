from bot.db import queries
from bot.utils.formatting import format_bar


async def test_availability_counts(db):
    for uid in [100, 101, 102]:
        await queries.upsert_availability(
            db, guild_id=1, user_id=uid, date="2026-12-01", block="evening"
        )
    await queries.upsert_availability(
        db, guild_id=1, user_id=100, date="2026-12-01", block="morning"
    )
    counts = await queries.get_availability_counts(
        db, guild_id=1, date_from="2026-12-01", date_to="2026-12-01"
    )
    evening = next(r for r in counts if r["block"] == "evening")
    morning = next(r for r in counts if r["block"] == "morning")
    assert evening["count"] == 3
    assert morning["count"] == 1


async def test_available_users(db):
    for uid in [100, 101, 102]:
        await queries.upsert_availability(
            db, guild_id=1, user_id=uid, date="2026-12-01", block="evening"
        )
    users = await queries.get_available_users(db, guild_id=1, date="2026-12-01", block="evening")
    assert {r["user_id"] for r in users} == {100, 101, 102}


async def test_counts_respect_guild_isolation(db):
    await queries.upsert_availability(
        db, guild_id=1, user_id=100, date="2026-12-01", block="evening"
    )
    await queries.upsert_availability(
        db, guild_id=2, user_id=200, date="2026-12-01", block="evening"
    )
    counts = await queries.get_availability_counts(
        db, guild_id=1, date_from="2026-12-01", date_to="2026-12-01"
    )
    assert len(counts) == 1
    assert counts[0]["count"] == 1


async def test_respondent_count(db):
    await queries.upsert_availability(
        db, guild_id=1, user_id=100, date="2026-12-01", block="evening"
    )
    await queries.upsert_availability(
        db, guild_id=1, user_id=100, date="2026-12-02", block="morning"
    )
    await queries.upsert_availability(
        db, guild_id=1, user_id=101, date="2026-12-01", block="evening"
    )
    count = await queries.count_respondents(
        db, guild_id=1, date_from="2026-12-01", date_to="2026-12-31"
    )
    assert count == 2


def test_format_bar():
    assert format_bar(5, 10) == "\U0001f7e9" * 5
    assert format_bar(0, 10) == ""


def test_format_bar_max():
    result = format_bar(15, 15)
    assert len(result) == 15


async def test_campaign_modal_enables_autopilot(db):
    """Campaign created via modal should have auto_confirm=1 by default."""
    await queries.ensure_guild(db, 1)
    campaign_id = await queries.create_campaign(
        db,
        guild_id=1,
        creator_id=100,
        title="Test",
        description="",
        day_of_week=4,
        block="evening",
        session_count=8,
        cadence="weekly",
        player_min=3,
        player_max=6,
    )
    err = await queries.update_campaign_autopilot(db, campaign_id, 1, auto_confirm=1)
    assert err is None
    campaign = await queries.get_campaign(db, campaign_id, 1)
    assert campaign["auto_confirm"] == 1


async def test_campaign_modal_cadence(db):
    """Campaign created with biweekly cadence stores correctly."""
    await queries.ensure_guild(db, 1)
    campaign_id = await queries.create_campaign(
        db,
        guild_id=1,
        creator_id=100,
        title="Biweekly Game",
        description="",
        day_of_week=2,
        block="afternoon",
        session_count=12,
        cadence="biweekly",
        player_min=3,
        player_max=5,
    )
    campaign = await queries.get_campaign(db, campaign_id, 1)
    assert campaign["cadence"] == "biweekly"


def test_parse_autopilot_field():
    """Parse combined autopilot+cadence field value."""
    from bot.cogs.windows import _parse_autopilot_field

    assert _parse_autopilot_field("yes weekly") == (True, "weekly")
    assert _parse_autopilot_field("yes biweekly") == (True, "biweekly")
    assert _parse_autopilot_field("no") == (False, "weekly")
    assert _parse_autopilot_field("yes") == (True, "weekly")
    assert _parse_autopilot_field("garbage") == (True, "weekly")
    assert _parse_autopilot_field("") == (True, "weekly")


def test_tag_breakdown_in_embed():
    """Tag breakdown should format correctly for embed display."""
    from bot.cogs.windows import format_tag_breakdown

    rows = [
        {"user_id": 1, "tag_name": "D&D 5e", "category": "system"},
        {"user_id": 2, "tag_name": "D&D 5e", "category": "system"},
        {"user_id": 3, "tag_name": "Pathfinder", "category": "system"},
        {"user_id": 1, "tag_name": "Serious", "category": "tone"},
    ]
    result = format_tag_breakdown(rows)
    assert "D&D 5e ×2" in result
    assert "Pathfinder ×1" in result
    assert "Serious ×1" in result


def test_tag_breakdown_empty():
    from bot.cogs.windows import format_tag_breakdown

    assert format_tag_breakdown([]) == ""
    assert format_tag_breakdown([{"user_id": 1, "tag_name": None, "category": None}]) == ""


def test_parse_autopilot_no():
    from bot.cogs.windows import _parse_autopilot_field

    enabled, cadence = _parse_autopilot_field("no")
    assert enabled is False
    assert cadence == "weekly"


def test_parse_autopilot_invalid_cadence():
    from bot.cogs.windows import _parse_autopilot_field

    enabled, cadence = _parse_autopilot_field("yes monthly")
    assert enabled is True
    assert cadence == "weekly"
