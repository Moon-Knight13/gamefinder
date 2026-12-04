from __future__ import annotations

import datetime
import logging
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from bot.db import queries
from bot.utils.calendar_sync import (
    CalendarFetchError,
    fetch_ics,
    mask_url,
    sync_calendar,
    validate_ics_url,
)
from bot.utils.errors import make_error_id, send_safe_error
from bot.utils.formatting import get_guild_config, make_block_config

if TYPE_CHECKING:
    from bot.bot import GameFinder

log = logging.getLogger(__name__)

calendar_group = app_commands.Group(
    name="calendar-sync",
    description="Sync availability from your calendar",
)


class CalendarCog(commands.Cog):
    def __init__(self, bot: GameFinder) -> None:
        self.bot = bot
        self.bot.tree.add_command(calendar_group)

    async def cog_unload(self) -> None:
        self.bot.tree.remove_command(calendar_group.name)

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: discord.app_commands.AppCommandError,
    ) -> None:
        error_id = make_error_id()
        log.exception(
            "Calendar command error [%s]", error_id, exc_info=error
        )
        await send_safe_error(interaction, error_id)


@calendar_group.command(
    name="url",
    description="Subscribe your calendar .ics URL for auto-sync",
)
@app_commands.describe(
    url="Your calendar's secret .ics URL (HTTPS only)"
)
async def calendar_sync_url(
    interaction: discord.Interaction, url: str
) -> None:
    bot = interaction.client

    if not validate_ics_url(url):
        await interaction.response.send_message(
            "URL must start with `https://`.", ephemeral=True
        )
        return

    await interaction.response.defer(ephemeral=True)

    try:
        ics_data = await fetch_ics(url)
    except CalendarFetchError as e:
        await interaction.followup.send(
            f"Could not fetch calendar: {e}", ephemeral=True
        )
        return

    await queries.upsert_subscription(
        bot.db, interaction.guild_id, interaction.user.id, url
    )

    config = await get_guild_config(bot.db, interaction.guild_id)
    bc = make_block_config(config)
    forecast = config["forecast_weeks"] * 7

    result = await sync_calendar(
        bot.db,
        interaction.guild_id,
        interaction.user.id,
        ics_data,
        config["timezone"],
        bc,
        forecast_days=forecast,
    )

    now = datetime.datetime.now(datetime.UTC).isoformat()
    await queries.update_subscription_status(
        bot.db, interaction.guild_id, interaction.user.id, now, None
    )

    await interaction.followup.send(
        f"\U0001f4c5 **Calendar synced!**\n"
        f"URL: `{mask_url(url)}`\n"
        f"Free blocks: {result.blocks_synced} · "
        f"Busy: {result.blocks_busy}\n"
        f"Next auto-sync in ~4 hours.",
        ephemeral=True,
    )


@calendar_group.command(
    name="stop", description="Stop calendar auto-sync"
)
async def calendar_sync_stop(
    interaction: discord.Interaction,
) -> None:
    bot = interaction.client
    sub = await queries.get_subscription(
        bot.db, interaction.guild_id, interaction.user.id
    )
    if not sub or not sub["enabled"]:
        await interaction.response.send_message(
            "No active calendar sync.", ephemeral=True
        )
        return

    await queries.disable_subscription(
        bot.db, interaction.guild_id, interaction.user.id
    )
    await interaction.response.send_message(
        "Calendar sync paused. Current availability preserved.",
        ephemeral=True,
    )


@calendar_group.command(
    name="status", description="Check calendar sync status"
)
async def calendar_sync_status(
    interaction: discord.Interaction,
) -> None:
    bot = interaction.client
    sub = await queries.get_subscription(
        bot.db, interaction.guild_id, interaction.user.id
    )
    if not sub:
        await interaction.response.send_message(
            "No calendar subscription. "
            "Use `/calendar-sync url` to set one up.",
            ephemeral=True,
        )
        return

    status = "\U0001f7e2 Active" if sub["enabled"] else "⏸️ Paused"
    last = sub["last_sync"] or "Never"
    error = ""
    if sub["last_error"]:
        error = f"\n⚠️ Last error: {sub['last_error']}"

    await interaction.response.send_message(
        f"\U0001f4c5 **Calendar Sync**\n"
        f"Status: {status}\n"
        f"URL: `{mask_url(sub['url'])}`\n"
        f"Last sync: {last}"
        f"{error}",
        ephemeral=True,
    )


async def setup(bot: GameFinder) -> None:
    await bot.add_cog(CalendarCog(bot))
