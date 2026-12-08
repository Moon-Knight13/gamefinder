#!/usr/bin/env python3
"""Local test harness for Session Autopilot.

Creates a test DB with mock campaign/roster data, then runs scheduler
functions with mocked Discord objects to verify DM and event flow.

Usage:
    python -I scripts/test_autopilot_local.py [--phase send|check|both]
"""
from __future__ import annotations

import argparse
import asyncio
import datetime
import sys
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

GUILD_ID = 1575853962156834866  # Dev_Test
CREATOR_ID = 123456789
PLAYER_IDS = [111111111, 222222222, 333333333, 444444444]

CAMPAIGN_TITLE = "Autopilot Test Campaign"
CAMPAIGN_DAY = datetime.date.today().weekday()  # today's weekday
CAMPAIGN_BLOCK = "evening"


async def setup_test_db(db_path: str):
    from bot.db.database import Database

    db = await Database.connect(db_path)
    await db.migrate()

    # Guild
    await db.execute(
        "INSERT OR IGNORE INTO guilds (guild_id, scheduling_channel_id, timezone)"
        " VALUES (?, ?, ?)",
        (GUILD_ID, 1575855617443110913, "Europe/London"),
    )

    # Enable session_autopilot feature
    await db.execute(
        "INSERT OR REPLACE INTO guild_features (guild_id, feature, enabled)"
        " VALUES (?, 'session_autopilot', 1)",
        (GUILD_ID,),
    )

    # Creator + players as users
    for uid in [CREATOR_ID] + PLAYER_IDS:
        await db.execute(
            "INSERT OR IGNORE INTO users (user_id) VALUES (?)", (uid,)
        )

    # Campaign with autopilot ON, next session = today, lead_time = 7 days
    await db.execute(
        "INSERT OR IGNORE INTO campaigns"
        " (guild_id, creator_id, title, day_of_week, block, cadence,"
        "  player_min, player_max, session_count, sessions_completed,"
        "  status, auto_confirm, lead_time_days, rsvp_cutoff_hours)"
        " VALUES (?, ?, ?, ?, ?, 'weekly', 3, 5, 8, 0, 'active', 1, 7, 1)",
        (GUILD_ID, CREATOR_ID, CAMPAIGN_TITLE, CAMPAIGN_DAY, CAMPAIGN_BLOCK),
    )

    # Get campaign ID
    row = await db.fetch_one(
        "SELECT id FROM campaigns WHERE guild_id = ? AND title = ?",
        (GUILD_ID, CAMPAIGN_TITLE),
    )
    campaign_id = row["id"]
    print(f"  Campaign #{campaign_id}: {CAMPAIGN_TITLE}")
    print(f"  Day: {CAMPAIGN_DAY} ({datetime.date.today().strftime('%A')})")
    print(f"  Block: {CAMPAIGN_BLOCK}, Lead: 7d, Cutoff: 1h")

    # Roster — 4 active players
    for uid in PLAYER_IDS:
        await db.execute(
            "INSERT OR IGNORE INTO campaign_roster (campaign_id, user_id, status)"
            " VALUES (?, ?, 'active')",
            (campaign_id, uid),
        )
    print(f"  Roster: {len(PLAYER_IDS)} active players")

    return db, campaign_id


def make_mock_bot(db, *, cache_members=True):
    bot = MagicMock()
    bot.db = db

    # Mock guild
    guild = MagicMock()
    guild.id = GUILD_ID
    guild.name = "Dev_Test"

    # Mock members who can receive DMs
    dm_log = []

    def make_member(uid):
        member = MagicMock()
        member.id = uid
        member.display_name = f"Player_{uid}"
        member.__str__ = lambda self: f"Player_{self.id}"

        async def mock_send(content=None, **kwargs):
            dm_log.append({"user_id": uid, "kwargs": kwargs})
            embed = kwargs.get("embed")
            view = kwargs.get("view")
            title = embed.title if embed else content or "no embed"
            buttons = []
            if view:
                for item in view.children:
                    buttons.append(getattr(item, "label", "?"))
            print(f"    DM -> Player_{uid}: {title}")
            if buttons:
                print(f"       Buttons: {buttons}")
            return MagicMock()

        member.send = mock_send
        return member

    members = {uid: make_member(uid) for uid in [CREATOR_ID] + PLAYER_IDS}

    if cache_members:
        guild.get_member = lambda uid: members.get(uid)
    else:
        guild.get_member = lambda uid: None
        print("  [cache_members=False — simulating no Members intent]")

    async def fetch_member(uid):
        m = members.get(uid)
        if m:
            print(f"    fetch_member({uid}) -> OK")
        else:
            print(f"    fetch_member({uid}) -> NOT FOUND")
        return m
    guild.fetch_member = fetch_member

    # Mock event creation
    async def create_scheduled_event(**kwargs):
        event = MagicMock()
        event.id = 99999
        print(f"    Discord Event created: {kwargs.get('name')}")
        print(f"      Start: {kwargs.get('start_time')}")
        print(f"      End:   {kwargs.get('end_time')}")
        return event
    guild.create_scheduled_event = create_scheduled_event

    bot.guilds = [guild]
    return bot, dm_log


async def run_send_phase(bot):
    print("\n=== PHASE 1: session_confirm_send ===")
    print("  (Daily 09:00 UTC job — DMs roster members for upcoming sessions)")
    from bot.scheduler import _session_confirm_send
    await _session_confirm_send(bot)


async def run_check_phase(bot, simulate_confirms: int = 3):
    print(f"\n=== Simulating {simulate_confirms} player confirmations ===")
    db = bot.db

    # Find session
    row = await db.fetch_one(
        "SELECT s.id FROM sessions s"
        " JOIN campaigns c ON s.campaign_id = c.id"
        " WHERE c.guild_id = ?",
        (GUILD_ID,),
    )
    if not row:
        print("  No session found — run send phase first")
        return
    session_id = row["id"]

    # Simulate player confirmations
    for _i, uid in enumerate(PLAYER_IDS[:simulate_confirms]):
        from bot.db.queries import update_confirmation
        await update_confirmation(db, session_id, uid, "confirmed")
        print(f"  Player_{uid} confirmed")

    # Show confirmation state
    from bot.db.queries import get_session_confirmations
    confs = await get_session_confirmations(db, session_id)
    confirmed = sum(1 for c in confs if c["status"] == "confirmed")
    pending = sum(1 for c in confs if c["status"] == "pending")
    print(f"  State: {confirmed} confirmed, {pending} pending")

    # Patch cutoff to NOW so check fires immediately
    print("\n=== PHASE 2: session_confirm_check ===")
    print("  (Hourly job — evaluates quorum at cutoff)")

    # Set cutoff to 1 hour and session date to today so cutoff has passed
    from bot.scheduler import _session_confirm_check
    await _session_confirm_check(bot)


async def run_scenario(label, db_path, cache_members=True, confirms=3):
    print(f"\n{'='*60}")
    print(f"SCENARIO: {label}")
    print(f"{'='*60}")

    import os
    if os.path.exists(db_path):  # noqa: ASYNC240
        os.unlink(db_path)  # noqa: ASYNC240

    print("\n--- Setting up test data ---")
    db, campaign_id = await setup_test_db(db_path)
    bot, dm_log = make_mock_bot(db, cache_members=cache_members)

    await run_send_phase(bot)
    print(f"\n  Total DMs sent: {len(dm_log)}")

    if dm_log:
        await run_check_phase(bot, simulate_confirms=confirms)
    else:
        print("\n  SKIP check phase — no DMs sent")

    # Summary
    print("\n--- Final DB state ---")
    sessions = await db.fetch_all("SELECT * FROM sessions")
    for s in sessions:
        s = dict(s)
        print(
            f"  Session #{s['id']}: date={s['date']},"
            f" status={s['status']}, evaluated={s['evaluated']}"
        )
    confs = await db.fetch_all("SELECT * FROM session_confirmations")
    for c in confs:
        c = dict(c)
        print(f"  Confirmation: user={c['user_id']}, status={c['status']}")

    result = "PASS" if dm_log else "FAIL — no DMs sent"
    print(f"\n  Result: {result}")
    await db.close()
    return len(dm_log) > 0


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--confirms", type=int, default=3,
        help="Number of players to simulate confirming",
    )
    args = parser.parse_args()

    db_path = "/tmp/autopilot_test.db"

    r1 = await run_scenario(
        "Members cached (normal intent)",
        db_path, cache_members=True, confirms=args.confirms,
    )
    r2 = await run_scenario(
        "Members NOT cached (no Members intent — prod behavior)",
        db_path, cache_members=False, confirms=args.confirms,
    )

    print(f"\n{'='*60}")
    print("SUMMARY")
    print(f"  Cached:    {'PASS' if r1 else 'FAIL'}")
    print(f"  Uncached:  {'PASS' if r2 else 'FAIL'}")
    print(f"{'='*60}")


if __name__ == "__main__":
    asyncio.run(main())
