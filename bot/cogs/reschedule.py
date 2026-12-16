"""Reschedule poll views and helpers for DM-initiated session rescheduling."""

from __future__ import annotations

import contextlib
import datetime
import logging

import discord

from bot.db import queries
from bot.db.database import Database

log = logging.getLogger(__name__)


async def create_and_send_poll(
    db: Database,
    session_id: int,
    guild_id: int,
    initiated_by: int,
    dates: list[dict],
    deadline_hours: int,
    guild: discord.Guild | object,
    campaign_id: int,
) -> int:
    deadline = (
        datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=deadline_hours)
    ).isoformat()

    poll_id = await queries.create_reschedule_poll(
        db, session_id, guild_id, initiated_by, deadline, dates
    )

    await db.execute(
        "UPDATE sessions SET status = 'rescheduling' WHERE id = ?", (session_id,)
    )

    roster = await queries.get_roster(db, guild_id, campaign_id)
    active = [r for r in roster if r["status"] == "active"]

    campaign = await db.fetch_one(
        "SELECT title FROM campaigns WHERE id = ? AND guild_id = ?",
        (campaign_id, guild_id),
    )
    title = campaign["title"] if campaign else "Campaign"

    date_lines = "\n".join(
        f"• **{d['date']}** {d['block'].capitalize()}" for d in dates
    )

    for member_row in active:
        member = guild.get_member(member_row["user_id"])
        if not member:
            continue
        try:
            embed = discord.Embed(
                title=f"📅 Reschedule — {title}",
                description=(
                    f"The DM needs to reschedule. Which dates work for you?\n\n{date_lines}"
                ),
                color=0x5865F2,
            )
            embed.set_footer(text=f"Poll #{poll_id} | Respond by {deadline[:16]}")
            view = ReschedulePollView(db, poll_id, dates, guild_id)
            await member.send(embed=embed, view=view)
        except Exception:
            log.debug("Could not DM user %d for reschedule poll", member_row["user_id"])

    return poll_id


class ReschedulePollView(discord.ui.View):
    """Per-date availability buttons sent to roster members."""

    def __init__(
        self,
        db=None,
        poll_id: int = 0,
        dates: list[dict] | None = None,
        guild_id: int = 0,
    ) -> None:
        super().__init__(timeout=None)
        self.db = db
        self.poll_id = poll_id
        self.guild_id = guild_id
        if dates:
            for d in dates[:4]:
                self.add_item(
                    _PollDateButton(poll_id, d["date"], d["block"], guild_id)
                )
            self.add_item(_PollNeitherButton(poll_id, guild_id))

    async def on_error(
        self, interaction: discord.Interaction, error: Exception, item
    ) -> None:
        log.exception("ReschedulePoll error", exc_info=error)


class _PollDateButton(discord.ui.Button):
    def __init__(self, poll_id: int, date: str, block: str, guild_id: int) -> None:
        super().__init__(
            style=discord.ButtonStyle.green,
            label=date,
            custom_id=f"resched:vote:{poll_id}:{date}",
            emoji="✅",
        )
        self.poll_id = poll_id
        self.date = date
        self.block = block
        self.guild_id = guild_id

    async def callback(self, interaction: discord.Interaction) -> None:
        db = interaction.client.db
        recorded = await queries.record_poll_response(
            db, self.poll_id, interaction.user.id, self.date, True, self.guild_id
        )
        if not recorded:
            await interaction.response.send_message(
                "This poll is no longer active.", ephemeral=True
            )
            return
        await interaction.response.send_message(
            f"✅ Marked available for **{self.date}**.", ephemeral=True
        )
        await _check_all_responded(db, self.poll_id, self.guild_id, interaction)


class _PollNeitherButton(discord.ui.Button):
    def __init__(self, poll_id: int, guild_id: int) -> None:
        super().__init__(
            style=discord.ButtonStyle.red,
            label="Neither",
            custom_id=f"resched:vote:{poll_id}:none",
            emoji="❌",
        )
        self.poll_id = poll_id
        self.guild_id = guild_id

    async def callback(self, interaction: discord.Interaction) -> None:
        db = interaction.client.db
        poll = await queries.get_reschedule_poll(db, self.poll_id, self.guild_id)
        if not poll or poll["status"] != "collecting":
            await interaction.response.send_message(
                "This poll is no longer active.", ephemeral=True
            )
            return
        dates = await db.fetch_all(
            "SELECT date FROM reschedule_poll_dates WHERE poll_id = ?", (self.poll_id,)
        )
        for d in dates:
            await queries.record_poll_response(
                db, self.poll_id, interaction.user.id, d["date"], False, self.guild_id
            )
        await interaction.response.send_message(
            "❌ Marked unavailable for all dates.", ephemeral=True
        )
        await _check_all_responded(db, self.poll_id, self.guild_id, interaction)


async def _check_all_responded(
    db: Database, poll_id: int, guild_id: int, interaction: discord.Interaction
) -> None:
    poll = await queries.get_reschedule_poll(db, poll_id, guild_id)
    if not poll or poll["status"] != "collecting":
        return
    sess = await db.fetch_one(
        "SELECT s.campaign_id FROM sessions s WHERE s.id = ?", (poll["session_id"],)
    )
    if not sess:
        return
    roster = await queries.get_roster(db, guild_id, sess["campaign_id"])
    active_ids = {r["user_id"] for r in roster if r["status"] == "active"}

    responses = await queries.get_poll_responses(db, poll_id, guild_id)
    responded_ids = {r["user_id"] for r in responses}

    if active_ids <= responded_ids:
        await _send_results_to_dm(db, poll_id, guild_id, interaction.client)


async def _send_results_to_dm(
    db: Database, poll_id: int, guild_id: int, bot
) -> None:
    poll = await queries.get_reschedule_poll(db, poll_id, guild_id)
    if not poll:
        return
    summary = await queries.get_poll_summary(db, poll_id, guild_id)
    sess = await db.fetch_one(
        "SELECT s.campaign_id, c.creator_id, c.title, c.player_min"
        " FROM sessions s JOIN campaigns c ON s.campaign_id = c.id"
        " WHERE s.id = ?",
        (poll["session_id"],),
    )
    if not sess:
        return

    guild = next((g for g in bot.guilds if g.id == guild_id), None)
    if not guild:
        return
    creator = guild.get_member(sess["creator_id"])
    if not creator:
        try:
            creator = await guild.fetch_member(sess["creator_id"])
        except Exception:
            return

    embed = discord.Embed(
        title=f"📊 Reschedule Results — {sess['title']}",
        color=0x23A559,
    )

    lines = []
    for date_str, data in sorted(summary.items()):
        status = "✅ Quorum" if data["available"] >= sess["player_min"] else "❌ Below"
        lines.append(f"**{date_str}**: {data['available']}/{data['total']} — {status}")
    embed.description = "\n".join(lines) if lines else "No responses."
    embed.set_footer(text=f"Poll #{poll_id}")

    view = RescheduleResultView(db, poll_id, guild_id, summary, sess["player_min"])
    try:
        await creator.send(embed=embed, view=view)
    except Exception:
        log.debug("Could not DM creator %d with results", sess["creator_id"])


class RescheduleResultView(discord.ui.View):
    """DM picks final date or takes action on poll results."""

    def __init__(
        self,
        db=None,
        poll_id: int = 0,
        guild_id: int = 0,
        summary: dict | None = None,
        player_min: int = 3,
    ) -> None:
        super().__init__(timeout=None)
        self.db = db
        self.poll_id = poll_id
        self.guild_id = guild_id
        if summary:
            for date_str, data in sorted(summary.items()):
                meets_quorum = data["available"] >= player_min
                self.add_item(
                    _ConfirmDateButton(
                        poll_id,
                        date_str,
                        guild_id,
                        meets_quorum,
                    )
                )
        self.add_item(_ExtendDeadlineButton(poll_id, guild_id))
        self.add_item(_CancelFromResultButton(poll_id, guild_id))

    async def on_error(
        self, interaction: discord.Interaction, error: Exception, item
    ) -> None:
        log.exception("RescheduleResult error", exc_info=error)


class _ConfirmDateButton(discord.ui.Button):
    def __init__(
        self, poll_id: int, date: str, guild_id: int, meets_quorum: bool
    ) -> None:
        style = discord.ButtonStyle.green if meets_quorum else discord.ButtonStyle.secondary
        super().__init__(
            style=style,
            label=f"{'✅ ' if meets_quorum else ''}Confirm {date}",
            custom_id=f"resched:pick:{poll_id}:{date}",
        )
        self.poll_id = poll_id
        self.date = date
        self.guild_id = guild_id

    async def callback(self, interaction: discord.Interaction) -> None:
        db = interaction.client.db
        if datetime.date.fromisoformat(self.date) < datetime.date.today():
            await interaction.response.send_message(
                "That date has already passed.", ephemeral=True
            )
            return
        await queries.resolve_poll(db, self.poll_id, self.guild_id, self.date)
        await interaction.response.send_message(
            f"✅ Session rescheduled to **{self.date}**. Notifying roster...",
            ephemeral=True,
        )

        poll = await queries.get_reschedule_poll(db, self.poll_id, self.guild_id)
        if poll:
            sess = await db.fetch_one(
                "SELECT s.campaign_id, c.title, c.guild_id"
                " FROM sessions s JOIN campaigns c ON s.campaign_id = c.id"
                " WHERE s.id = ?",
                (poll["session_id"],),
            )
            if sess:
                roster = await queries.get_roster(db, self.guild_id, sess["campaign_id"])
                guild = next(
                    (g for g in interaction.client.guilds if g.id == self.guild_id), None
                )
                if guild:
                    for r in roster:
                        member = guild.get_member(r["user_id"])
                        if member:
                            with contextlib.suppress(Exception):
                                await member.send(
                                    f"📅 **{sess['title']}** rescheduled to **{self.date}**."
                                )


class _ExtendDeadlineButton(discord.ui.Button):
    def __init__(self, poll_id: int, guild_id: int) -> None:
        super().__init__(
            style=discord.ButtonStyle.secondary,
            label="Extend 24h",
            custom_id=f"resched:extend:{poll_id}",
            emoji="🔄",
        )
        self.poll_id = poll_id
        self.guild_id = guild_id

    async def callback(self, interaction: discord.Interaction) -> None:
        db = interaction.client.db
        new_deadline = await queries.extend_poll_deadline(
            db, self.poll_id, self.guild_id, 24
        )
        if new_deadline:
            await interaction.response.send_message(
                f"⏰ Deadline extended. New deadline: **{new_deadline[:16]}**.",
                ephemeral=True,
            )
        else:
            await interaction.response.send_message(
                "Could not extend deadline.", ephemeral=True
            )


class _CancelFromResultButton(discord.ui.Button):
    def __init__(self, poll_id: int, guild_id: int) -> None:
        super().__init__(
            style=discord.ButtonStyle.danger,
            label="Cancel Session",
            custom_id=f"resched:cancel:{poll_id}",
            emoji="🗑️",
        )
        self.poll_id = poll_id
        self.guild_id = guild_id

    async def callback(self, interaction: discord.Interaction) -> None:
        db = interaction.client.db
        poll = await queries.get_reschedule_poll(db, self.poll_id, self.guild_id)
        if not poll:
            await interaction.response.send_message("Poll not found.", ephemeral=True)
            return

        await queries.cancel_poll(db, self.poll_id, self.guild_id)
        await db.execute(
            "UPDATE sessions SET status = 'cancelled', evaluated = 1 WHERE id = ?",
            (poll["session_id"],),
        )
        await interaction.response.send_message(
            "Session cancelled. Notifying roster...", ephemeral=True
        )

        from bot.scheduler import _advance_campaign_counter

        sess = await db.fetch_one(
            "SELECT campaign_id FROM sessions WHERE id = ?", (poll["session_id"],)
        )
        if sess:
            await _advance_campaign_counter(db, sess["campaign_id"], self.guild_id)

            roster = await queries.get_roster(db, self.guild_id, sess["campaign_id"])
            campaign = await db.fetch_one(
                "SELECT title FROM campaigns WHERE id = ? AND guild_id = ?",
                (sess["campaign_id"], self.guild_id),
            )
            title = campaign["title"] if campaign else "Campaign"
            guild = next(
                (g for g in interaction.client.guilds if g.id == self.guild_id), None
            )
            if guild:
                for r in roster:
                    member = guild.get_member(r["user_id"])
                    if member:
                        with contextlib.suppress(Exception):
                            await member.send(f"❌ **{title}** session cancelled.")
