from __future__ import annotations

import logging
import uuid

import discord

log = logging.getLogger(__name__)


def make_error_id() -> str:
    return uuid.uuid4().hex[:8]


async def send_safe_error(
    interaction: discord.Interaction,
    error_id: str,
    *,
    prefix: str = "Something went wrong",
) -> None:
    msg = (
        f"{prefix}. Reference: `{error_id}`\n"
        "-# [Report this bug](https://github.com/Moon-Knight13/gamefinder/issues/new?template=bug_report.yml)"
    )
    try:
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)
    except discord.HTTPException:
        pass
