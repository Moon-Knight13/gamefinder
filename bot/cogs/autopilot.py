"""Session Autopilot — automated confirmation, reschedule, and backfill."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import discord
from discord.ext import commands

from bot.db import queries
from bot.utils.errors import make_error_id, send_safe_error

if TYPE_CHECKING:
    from bot.bot import GameFinder

log = logging.getLogger(__name__)

LEAD_TIME_OPTIONS = [3, 5, 7, 10]
CUTOFF_OPTIONS = [12, 24, 48]


class AutopilotSettingsView(discord.ui.View):
    """Button-based autopilot config. Ephemeral, sent to campaign creator."""

    def __init__(self, db, campaign_id: int, guild_id: int) -> None:
        super().__init__(timeout=120)
        self.db = db
        self.campaign_id = campaign_id
        self.guild_id = guild_id
        self.lead_time = 7
        self.cutoff = 24
        self._rebuild_buttons()

    def _rebuild_buttons(self) -> None:
        self.clear_items()
        for days in LEAD_TIME_OPTIONS:
            style = (
                discord.ButtonStyle.primary
                if days == self.lead_time
                else discord.ButtonStyle.secondary
            )
            btn = discord.ui.Button(
                label=f"{days}d",
                style=style,
                custom_id=f"ap_lead:{days}",
                row=0,
            )
            btn.callback = self._make_lead_callback(days)
            self.add_item(btn)

        for hours in CUTOFF_OPTIONS:
            style = (
                discord.ButtonStyle.primary
                if hours == self.cutoff
                else discord.ButtonStyle.secondary
            )
            btn = discord.ui.Button(
                label=f"{hours}h",
                style=style,
                custom_id=f"ap_cut:{hours}",
                row=1,
            )
            btn.callback = self._make_cutoff_callback(hours)
            self.add_item(btn)

        confirm = discord.ui.Button(
            label="Turn On Autopilot",
            style=discord.ButtonStyle.green,
            emoji="✅",
            row=2,
        )
        confirm.callback = self._confirm
        self.add_item(confirm)

        cancel = discord.ui.Button(
            label="Cancel",
            style=discord.ButtonStyle.grey,
            row=2,
        )
        cancel.callback = self._cancel
        self.add_item(cancel)

    def _make_lead_callback(self, days: int):
        async def callback(interaction: discord.Interaction) -> None:
            self.lead_time = days
            self._rebuild_buttons()
            campaign = await queries.get_campaign(self.db, self.campaign_id, self.guild_id)
            await interaction.response.edit_message(embed=self.build_embed(campaign), view=self)

        return callback

    def _make_cutoff_callback(self, hours: int):
        async def callback(interaction: discord.Interaction) -> None:
            self.cutoff = hours
            self._rebuild_buttons()
            campaign = await queries.get_campaign(self.db, self.campaign_id, self.guild_id)
            await interaction.response.edit_message(embed=self.build_embed(campaign), view=self)

        return callback

    async def _confirm(self, interaction: discord.Interaction) -> None:
        if self.lead_time * 24 <= self.cutoff:
            await interaction.response.edit_message(
                content=(f"Lead time ({self.lead_time}d) must exceed cutoff ({self.cutoff}h)."),
                embed=None,
                view=None,
            )
            return

        await queries.update_campaign_autopilot(
            self.db,
            self.campaign_id,
            self.guild_id,
            auto_confirm=1,
            lead_time_days=self.lead_time,
            rsvp_cutoff_hours=self.cutoff,
        )
        await queries.set_feature(self.db, self.guild_id, "session_autopilot", True)
        await interaction.response.edit_message(
            content=(
                f"⚡ **Autopilot ON** — "
                f"DMs sent {self.lead_time}d before, "
                f"cutoff {self.cutoff}h before session."
            ),
            embed=None,
            view=None,
        )
        self.stop()

    async def _cancel(self, interaction: discord.Interaction) -> None:
        await interaction.response.edit_message(
            content="Autopilot setup cancelled.",
            embed=None,
            view=None,
        )
        self.stop()

    def build_embed(self, campaign: dict) -> discord.Embed:
        status = "ON" if campaign.get("auto_confirm") else "OFF"
        embed = discord.Embed(
            title=f"⚡ Autopilot Settings — {campaign['title']}",
            description=(
                "Bot will DM your roster before each session "
                "and check if enough players can make it."
            ),
            color=0x5865F2,
        )
        embed.add_field(
            name=f"\U0001f4c5 Ask how far ahead? [{self.lead_time}d]",
            value=" / ".join(
                f"**{d}d**" if d == self.lead_time else f"{d}d" for d in LEAD_TIME_OPTIONS
            ),
            inline=False,
        )
        embed.add_field(
            name=f"⏰ Deadline to respond? [{self.cutoff}h]",
            value=" / ".join(f"**{h}h**" if h == self.cutoff else f"{h}h" for h in CUTOFF_OPTIONS),
            inline=False,
        )
        embed.set_footer(text=f"Campaign #{self.campaign_id} · Currently {status}")
        return embed


class SessionConfirmView(discord.ui.View):
    """Confirm/decline session attendance. Sent as DM to roster members."""

    def __init__(self, db=None) -> None:
        super().__init__(timeout=None)
        self.db = db

    async def on_error(self, interaction: discord.Interaction, error: Exception, item) -> None:
        error_id = make_error_id()
        log.exception("SessionConfirm error [%s]", error_id, exc_info=error)
        await send_safe_error(interaction, error_id)

    @discord.ui.button(
        label="Confirm",
        style=discord.ButtonStyle.green,
        custom_id="autopilot:confirm",
        emoji="✅",
    )
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.db:
            self.db = interaction.client.db
        session_id = self._extract_session_id(interaction.message)
        if not session_id:
            await interaction.response.send_message("Session not found.", ephemeral=True)
            return
        sess = await self.db.fetch_one("SELECT status FROM sessions WHERE id = ?", (session_id,))
        if not sess or sess["status"] != "scheduled":
            await interaction.response.send_message(
                "This session is no longer active.", ephemeral=True
            )
            return
        await queries.update_confirmation(self.db, session_id, interaction.user.id, "confirmed")
        await interaction.response.send_message("Confirmed! See you there.", ephemeral=True)

    @discord.ui.button(
        label="Can't Make It",
        style=discord.ButtonStyle.red,
        custom_id="autopilot:cant",
        emoji="❌",
    )
    async def cant_make_it(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.db:
            self.db = interaction.client.db
        session_id = self._extract_session_id(interaction.message)
        if not session_id:
            await interaction.response.send_message("Session not found.", ephemeral=True)
            return
        sess = await self.db.fetch_one("SELECT status FROM sessions WHERE id = ?", (session_id,))
        if not sess or sess["status"] != "scheduled":
            await interaction.response.send_message(
                "This session is no longer active.", ephemeral=True
            )
            return
        await queries.update_confirmation(self.db, session_id, interaction.user.id, "declined")
        await interaction.response.send_message("Marked as can't make it.", ephemeral=True)

    @discord.ui.button(
        label="Reschedule",
        style=discord.ButtonStyle.secondary,
        custom_id="autopilot:reschedule",
        emoji="📅",
    )
    async def reschedule(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.db:
            self.db = interaction.client.db
        session_id = self._extract_session_id(interaction.message)
        if not session_id:
            await interaction.response.send_message("Session not found.", ephemeral=True)
            return

        sess = await self.db.fetch_one(
            "SELECT s.*, c.creator_id, c.guild_id, c.block"
            " FROM sessions s JOIN campaigns c ON s.campaign_id = c.id"
            " WHERE s.id = ?",
            (session_id,),
        )
        if not sess:
            await interaction.response.send_message("Session not found.", ephemeral=True)
            return
        if sess["creator_id"] != interaction.user.id:
            await interaction.response.send_message(
                "Only the campaign creator can reschedule.", ephemeral=True
            )
            return

        active_poll = await queries.get_active_poll_for_session(
            self.db, session_id, sess["guild_id"]
        )
        if active_poll:
            await interaction.response.send_message(
                "A reschedule poll is already active for this session.", ephemeral=True
            )
            return

        import datetime

        session_date = datetime.date.fromisoformat(sess["date"])
        nearby = []
        for offset in range(-3, 8):
            if offset == 0:
                continue
            d = session_date + datetime.timedelta(days=offset)
            if d < datetime.date.today():
                continue
            nearby.append({"date": d.isoformat(), "block": sess["block"]})

        date_lines = "\n".join(f"• **{d['date']}** {d['block'].capitalize()}" for d in nearby[:6])
        await interaction.response.send_message(
            f"📅 **Reschedule Session** (was {sess['date']})\n\n"
            f"Suggested dates:\n{date_lines}\n\n"
            f"Use `/session-reschedule` or the bot will poll your party for these dates.",
            ephemeral=True,
            view=_RescheduleQuickView(self.db, session_id, sess["guild_id"], nearby[:6]),
        )

    @staticmethod
    def _extract_session_id(message) -> int | None:
        if message and message.embeds:
            footer = message.embeds[0].footer.text or ""
            if footer.startswith("Session #"):
                try:
                    return int(footer.split("#")[1])
                except (IndexError, ValueError):
                    return None
        return None


class _RescheduleQuickView(discord.ui.View):
    """Ephemeral view for DM to pick dates and send poll."""

    def __init__(self, db, session_id: int, guild_id: int, dates: list[dict]) -> None:
        super().__init__(timeout=120)
        self.db = db
        self.session_id = session_id
        self.guild_id = guild_id
        self.dates = dates
        self.selected: set[str] = set()

    @discord.ui.button(label="Send Poll to Party", style=discord.ButtonStyle.green, emoji="📨")
    async def send_poll(self, interaction: discord.Interaction, button: discord.ui.Button):
        from bot.cogs.reschedule import create_and_send_poll

        if not self.selected:
            self.selected = {d["date"] for d in self.dates}
        chosen = [d for d in self.dates if d["date"] in self.selected]
        if not chosen:
            await interaction.response.send_message("No dates selected.", ephemeral=True)
            return

        sess = await self.db.fetch_one(
            "SELECT s.campaign_id FROM sessions s WHERE s.id = ?", (self.session_id,)
        )
        guild = next((g for g in interaction.client.guilds if g.id == self.guild_id), None)
        if not guild or not sess:
            await interaction.response.send_message("Could not find guild.", ephemeral=True)
            return

        config = await queries.get_guild_config(self.db, self.guild_id)
        deadline_hours = 24
        if config:
            campaign = await self.db.fetch_one(
                "SELECT reschedule_deadline_hours FROM campaigns WHERE id = ? AND guild_id = ?",
                (sess["campaign_id"], self.guild_id),
            )
            if campaign and campaign["reschedule_deadline_hours"]:
                deadline_hours = campaign["reschedule_deadline_hours"]

        await create_and_send_poll(
            self.db,
            self.session_id,
            self.guild_id,
            interaction.user.id,
            chosen,
            deadline_hours,
            guild,
            sess["campaign_id"],
        )
        roster = await queries.get_roster(self.db, self.guild_id, sess["campaign_id"])
        active_count = sum(1 for r in roster if r["status"] == "active")
        await interaction.response.send_message(
            f"📨 Reschedule poll sent to **{active_count} roster members**. "
            f"Deadline: **{deadline_hours}h** from now.",
            ephemeral=True,
        )


class RescheduleView(discord.ui.View):
    """Alternate date buttons + cancel. Sent as DM to campaign creator."""

    def __init__(
        self, db=None, session_id: int = 0, alternatives: list[dict] | None = None
    ) -> None:
        super().__init__(timeout=None)
        self.db = db
        self.session_id = session_id
        if alternatives:
            for alt in alternatives[:4]:
                self.add_item(
                    RescheduleButton(
                        session_id=session_id,
                        date=alt["date"],
                        block=alt["block"],
                        label=f"{alt['date']} {alt['block'].capitalize()} "
                        f"({alt['count']} available)",
                    )
                )
        self.add_item(CancelSessionButton(session_id=session_id))

    async def on_error(self, interaction: discord.Interaction, error: Exception, item) -> None:
        error_id = make_error_id()
        log.exception("Reschedule error [%s]", error_id, exc_info=error)
        await send_safe_error(interaction, error_id)


class RescheduleButton(discord.ui.Button):
    def __init__(self, session_id: int, date: str, block: str, label: str) -> None:
        super().__init__(
            style=discord.ButtonStyle.primary,
            label=label,
            custom_id=f"autopilot:reschedule:{session_id}:{date}:{block}",
        )
        self.session_id = session_id
        self.new_date = date
        self.new_block = block

    async def callback(self, interaction: discord.Interaction) -> None:
        db = interaction.client.db
        sess = await db.fetch_one(
            "SELECT s.*, c.creator_id, c.guild_id, c.title"
            " FROM sessions s JOIN campaigns c ON s.campaign_id = c.id"
            " WHERE s.id = ?",
            (self.session_id,),
        )
        if sess and sess["creator_id"] != interaction.user.id:
            has_perms = hasattr(interaction.user, "guild_permissions")
            perms = interaction.user.guild_permissions if has_perms else None
            if not (perms and perms.administrator):
                await interaction.response.send_message(
                    "Only the campaign creator can reschedule.",
                    ephemeral=True,
                )
                return
        await db.execute(
            "UPDATE sessions SET date = ?, status = 'scheduled', evaluated = 0 WHERE id = ?",
            (self.new_date, self.session_id),
        )
        await db.execute(
            "DELETE FROM session_confirmations WHERE session_id = ?",
            (self.session_id,),
        )
        await interaction.response.send_message(
            f"Session rescheduled to **{self.new_date} {self.new_block.capitalize()}**. "
            "Notifying roster members...",
            ephemeral=True,
        )
        if sess:
            guild_id = sess["guild_id"]
            roster = await queries.get_roster(db, guild_id, sess["campaign_id"])
            guild = next((g for g in interaction.client.guilds if g.id == guild_id), None)
            if guild:
                for row in roster:
                    member = guild.get_member(row["user_id"])
                    if member:
                        try:
                            await member.send(
                                f"**{sess['title']}** session rescheduled to "
                                f"**{self.new_date} {self.new_block.capitalize()}**. "
                                "You'll get a new confirmation request."
                            )
                        except discord.HTTPException:
                            log.debug("Could not DM user %d for reschedule", row["user_id"])


class CancelSessionButton(discord.ui.Button):
    def __init__(self, session_id: int) -> None:
        super().__init__(
            style=discord.ButtonStyle.danger,
            label="Cancel Session",
            custom_id=f"autopilot:cancel:{session_id}",
            emoji="❌",
        )
        self.session_id = session_id

    async def callback(self, interaction: discord.Interaction) -> None:
        db = interaction.client.db
        sess = await db.fetch_one(
            "SELECT s.*, c.creator_id, c.guild_id, c.title, c.session_count,"
            " c.sessions_completed"
            " FROM sessions s JOIN campaigns c ON s.campaign_id = c.id"
            " WHERE s.id = ?",
            (self.session_id,),
        )
        if sess and sess["creator_id"] != interaction.user.id:
            has_perms = hasattr(interaction.user, "guild_permissions")
            perms = interaction.user.guild_permissions if has_perms else None
            if not (perms and perms.administrator):
                await interaction.response.send_message(
                    "Only the campaign creator can cancel.",
                    ephemeral=True,
                )
                return
        await db.execute(
            "UPDATE sessions SET status = 'cancelled', evaluated = 1 WHERE id = ?",
            (self.session_id,),
        )
        await db.execute(
            "UPDATE session_confirmations SET status = 'declined'"
            " WHERE session_id = ? AND status = 'pending'",
            (self.session_id,),
        )
        await interaction.response.send_message(
            "Session cancelled. Notifying roster...", ephemeral=True
        )
        if sess:
            guild_id = sess["guild_id"]
            roster = await queries.get_roster(db, guild_id, sess["campaign_id"])
            guild = next((g for g in interaction.client.guilds if g.id == guild_id), None)
            if guild:
                for row in roster:
                    member = guild.get_member(row["user_id"])
                    if member:
                        try:
                            await member.send(
                                f"**{sess['title']}** session "
                                f"#{sess['session_number']} has been cancelled."
                            )
                        except discord.HTTPException:
                            log.debug("Could not DM user %d for cancel", row["user_id"])


class BackfillPostView(discord.ui.View):
    """'Request to Join' button posted in scheduling channel."""

    def __init__(self, db=None) -> None:
        super().__init__(timeout=None)
        self.db = db

    async def on_error(self, interaction: discord.Interaction, error: Exception, item) -> None:
        error_id = make_error_id()
        log.exception("Backfill error [%s]", error_id, exc_info=error)
        await send_safe_error(interaction, error_id)

    @discord.ui.button(
        label="Request to Join",
        style=discord.ButtonStyle.green,
        custom_id="autopilot:backfill:join",
        emoji="✋",
    )
    async def request_join(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.db:
            self.db = interaction.client.db
        campaign_id = self._extract_campaign_id(interaction.message)
        if not campaign_id:
            await interaction.response.send_message("Campaign not found.", ephemeral=True)
            return
        existing = await queries.get_pending_backfill_requests(self.db, campaign_id)
        if any(r["user_id"] == interaction.user.id for r in existing):
            await interaction.response.send_message(
                "You already requested to join.", ephemeral=True
            )
            return
        await queries.create_backfill_request(self.db, campaign_id, interaction.user.id)
        await interaction.response.send_message("Request sent to the DM!", ephemeral=True)

        campaign = await queries.get_campaign(self.db, campaign_id, interaction.guild_id)
        if campaign:
            try:
                guild = interaction.guild
                creator = guild.get_member(campaign["creator_id"]) if guild else None
                if creator:
                    req = await queries.get_pending_backfill_requests(self.db, campaign_id)
                    latest = [r for r in req if r["user_id"] == interaction.user.id]
                    if latest:
                        embed = discord.Embed(
                            title=f"Backfill Request — {campaign['title']}",
                            description=f"**{interaction.user.display_name}** wants to join.",
                            color=0x5865F2,
                        )
                        embed.set_footer(text=f"Request #{latest[0]['id']}")
                        view = BackfillApprovalView(self.db, latest[0]["id"])
                        await creator.send(embed=embed, view=view)
            except discord.HTTPException:
                log.debug("Could not DM campaign creator for backfill")

    @discord.ui.button(
        label="Close Posting",
        style=discord.ButtonStyle.grey,
        custom_id="autopilot:backfill:close",
        emoji="\U0001f512",
    )
    async def close_posting(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.db:
            self.db = interaction.client.db
        campaign_id = self._extract_campaign_id(interaction.message)
        if not campaign_id:
            await interaction.response.send_message("Campaign not found.", ephemeral=True)
            return
        campaign = await queries.get_campaign(self.db, campaign_id, interaction.guild_id)
        if campaign and campaign["creator_id"] != interaction.user.id:
            await interaction.response.send_message("Only the DM can close this.", ephemeral=True)
            return
        if interaction.message:
            await interaction.message.delete()
        await interaction.response.send_message("Backfill posting closed.", ephemeral=True)

    @staticmethod
    def _extract_campaign_id(message) -> int | None:
        if message and message.embeds:
            footer = message.embeds[0].footer.text or ""
            if footer.startswith("Campaign #"):
                try:
                    return int(footer.split("#")[1])
                except (IndexError, ValueError):
                    return None
        return None


class BackfillApprovalView(discord.ui.View):
    """Accept/Decline backfill request. Sent as DM to campaign creator."""

    def __init__(self, db=None, request_id: int = 0) -> None:
        super().__init__(timeout=None)
        self.db = db
        self.request_id = request_id

    async def on_error(self, interaction: discord.Interaction, error: Exception, item) -> None:
        error_id = make_error_id()
        log.exception("BackfillApproval error [%s]", error_id, exc_info=error)
        await send_safe_error(interaction, error_id)

    @discord.ui.button(
        label="Accept",
        style=discord.ButtonStyle.green,
        custom_id="autopilot:approve:accept",
        emoji="✅",
    )
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.db:
            self.db = interaction.client.db
        request_id = self._extract_request_id(interaction.message)
        if not request_id:
            await interaction.response.send_message("Request not found.", ephemeral=True)
            return
        req = await self.db.fetch_one("SELECT * FROM backfill_requests WHERE id = ?", (request_id,))
        if not req or req["status"] != "pending":
            await interaction.response.send_message("Request already resolved.", ephemeral=True)
            return
        campaign = await self.db.fetch_one(
            "SELECT * FROM campaigns WHERE id = ?",
            (req["campaign_id"],),
        )
        if not campaign:
            await interaction.response.send_message("Campaign not found.", ephemeral=True)
            return
        if campaign["creator_id"] != interaction.user.id:
            await interaction.response.send_message(
                "Only the campaign creator can accept requests.", ephemeral=True
            )
            return
        added = await queries.add_to_roster(
            self.db, campaign["guild_id"], req["campaign_id"], req["user_id"]
        )
        if not added:
            await interaction.response.send_message(
                "Roster is already full. Request declined.", ephemeral=True
            )
            await queries.update_backfill_request(self.db, request_id, "declined")
            return
        await queries.update_backfill_request(self.db, request_id, "accepted")
        await interaction.response.send_message(
            "Player accepted and added to roster!", ephemeral=True
        )

    @discord.ui.button(
        label="Decline",
        style=discord.ButtonStyle.red,
        custom_id="autopilot:approve:decline",
        emoji="❌",
    )
    async def decline(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.db:
            self.db = interaction.client.db
        request_id = self._extract_request_id(interaction.message)
        if not request_id:
            await interaction.response.send_message("Request not found.", ephemeral=True)
            return
        req = await self.db.fetch_one(
            "SELECT br.*, c.creator_id FROM backfill_requests br"
            " JOIN campaigns c ON br.campaign_id = c.id"
            " WHERE br.id = ?",
            (request_id,),
        )
        if not req:
            await interaction.response.send_message("Request not found.", ephemeral=True)
            return
        if req["creator_id"] != interaction.user.id:
            await interaction.response.send_message(
                "Only the campaign creator can decline requests.", ephemeral=True
            )
            return
        if req["status"] != "pending":
            await interaction.response.send_message("Request already resolved.", ephemeral=True)
            return
        await queries.update_backfill_request(self.db, request_id, "declined")
        await interaction.response.send_message("Request declined.", ephemeral=True)

    @staticmethod
    def _extract_request_id(message) -> int | None:
        if message and message.embeds:
            footer = message.embeds[0].footer.text or ""
            if footer.startswith("Request #"):
                try:
                    return int(footer.split("#")[1])
                except (IndexError, ValueError):
                    return None
        return None


class AdvertiseView(discord.ui.View):
    """Advertise/Not Now buttons sent to DM after vacancy detected."""

    def __init__(self, bot=None, guild_id: int = 0, campaign_id: int = 0) -> None:
        super().__init__(timeout=300)
        self._bot = bot
        self._guild_id = guild_id
        self._campaign_id = campaign_id

    @discord.ui.button(
        label="Advertise",
        style=discord.ButtonStyle.green,
        emoji="\U0001f4e2",
    )
    async def advertise(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(
            "Posting vacancy to scheduling channel...", ephemeral=True
        )
        bot = self._bot or interaction.client
        await post_backfill(bot, self._guild_id, self._campaign_id)
        self.stop()

    @discord.ui.button(
        label="Not Now",
        style=discord.ButtonStyle.grey,
    )
    async def not_now(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("OK.", ephemeral=True)
        self.stop()


async def check_vacancy(bot, guild_id: int, campaign_id: int) -> None:
    campaign = await queries.get_campaign(bot.db, campaign_id, guild_id)
    if not campaign or not campaign["auto_confirm"]:
        return

    roster = await queries.get_roster(bot.db, guild_id, campaign_id)
    active_count = sum(1 for r in roster if r["status"] == "active")

    if active_count >= campaign["player_min"]:
        return

    guild = next((g for g in bot.guilds if g.id == guild_id), None)
    if not guild:
        return

    creator = guild.get_member(campaign["creator_id"])
    if not creator:
        return

    try:
        embed = discord.Embed(
            title=f"Roster below minimum — {campaign['title']}",
            description=(
                f"**{active_count}/{campaign['player_min']}** players. Advertise the open seat?"
            ),
            color=0xF0A020,
        )
        embed.set_footer(text=f"Campaign #{campaign_id}")
        view = AdvertiseView(bot, guild_id, campaign_id)
        await creator.send(embed=embed, view=view)
    except discord.HTTPException:
        log.debug("Could not DM creator %d for vacancy", campaign["creator_id"])


async def post_backfill(bot, guild_id: int, campaign_id: int) -> None:
    from bot.cogs.campaigns import _next_weekday

    campaign = await queries.get_campaign(bot.db, campaign_id, guild_id)
    if not campaign:
        return

    config = await queries.get_guild_config(bot.db, guild_id)
    if not config or not config.get("scheduling_channel_id"):
        return

    guild = next((g for g in bot.guilds if g.id == guild_id), None)
    if not guild:
        return

    channel = guild.get_channel(config["scheduling_channel_id"])
    if not channel:
        return

    next_date = _next_weekday(campaign["day_of_week"])
    available = await queries.get_available_users(
        bot.db, guild_id, next_date.isoformat(), campaign["block"]
    )
    available_ids = {r["user_id"] for r in available}

    roster = await queries.get_roster(bot.db, guild_id, campaign_id)
    roster_ids = {r["user_id"] for r in roster}
    candidate_ids = available_ids - roster_ids

    campaign_tags = await queries.get_campaign_tags(bot.db, campaign_id)
    tag_ids = {t["tag_id"] for t in campaign_tags}

    if tag_ids:
        matched = set()
        for uid in candidate_ids:
            player_tags = await bot.db.fetch_all(
                "SELECT tag_id FROM player_tags WHERE guild_id = ? AND user_id = ?",
                (guild_id, uid),
            )
            player_tag_ids = {r["tag_id"] for r in player_tags}
            if player_tag_ids & tag_ids:
                matched.add(uid)
        candidate_ids = matched

    day_name = [
        "Monday",
        "Tuesday",
        "Wednesday",
        "Thursday",
        "Friday",
        "Saturday",
        "Sunday",
    ][campaign["day_of_week"]]

    tag_names = [t["name"] for t in campaign_tags] if campaign_tags else []
    tag_str = " · ".join(tag_names) if tag_names else "Any"

    slots_needed = campaign["player_min"] - sum(1 for r in roster if r["status"] == "active")

    embed = discord.Embed(
        title=f"Player needed — {campaign['title']}",
        description=(
            f"Looking for **{slots_needed}** player(s)\n"
            f"**{day_name}s, {campaign['block'].capitalize()}** · {tag_str}"
        ),
        color=0x5865F2,
    )
    embed.set_footer(text=f"Campaign #{campaign_id}")

    mentions = []
    for uid in list(candidate_ids)[:10]:
        member = guild.get_member(uid)
        if member:
            mentions.append(member.mention)

    content = " ".join(mentions) if mentions else None
    view = BackfillPostView(bot.db)
    await channel.send(content=content, embed=embed, view=view)


class AutopilotCog(commands.Cog):
    def __init__(self, bot: GameFinder) -> None:
        self.bot = bot


async def setup(bot: GameFinder) -> None:
    bot.add_view(SessionConfirmView(bot.db))
    bot.add_view(BackfillPostView(bot.db))
    bot.add_view(RescheduleView(bot.db))
    bot.add_view(BackfillApprovalView(bot.db))
    await bot.add_cog(AutopilotCog(bot))
