from __future__ import annotations

from zoneinfo import available_timezones

from discord import app_commands

COMMON_TIMEZONES = [
    "America/New_York",
    "America/Chicago",
    "America/Denver",
    "America/Los_Angeles",
    "America/Toronto",
    "America/Vancouver",
    "America/Sao_Paulo",
    "America/Mexico_City",
    "Europe/London",
    "Europe/Paris",
    "Europe/Berlin",
    "Europe/Amsterdam",
    "Europe/Madrid",
    "Europe/Rome",
    "Europe/Stockholm",
    "Europe/Warsaw",
    "Europe/Moscow",
    "Europe/Istanbul",
    "Asia/Tokyo",
    "Asia/Seoul",
    "Asia/Shanghai",
    "Asia/Singapore",
    "Asia/Kolkata",
    "Asia/Dubai",
    "Australia/Sydney",
    "Australia/Melbourne",
    "Australia/Perth",
    "Pacific/Auckland",
    "Pacific/Honolulu",
]

_ALL_TIMEZONES: list[str] | None = None


def _get_sorted_timezones() -> list[str]:
    global _ALL_TIMEZONES
    if _ALL_TIMEZONES is None:
        _ALL_TIMEZONES = sorted(available_timezones())
    return _ALL_TIMEZONES


async def timezone_autocomplete(
    interaction: app_commands.Interaction,
    current: str,
) -> list[app_commands.Choice[str]]:
    current_lower = current.lower()
    if not current_lower:
        return [
            app_commands.Choice(name=tz, value=tz)
            for tz in COMMON_TIMEZONES[:25]
        ]

    matches = [
        tz for tz in COMMON_TIMEZONES
        if current_lower in tz.lower()
    ]
    if len(matches) < 25:
        matches.extend(
            tz for tz in _get_sorted_timezones()
            if current_lower in tz.lower() and tz not in matches
        )
    return [
        app_commands.Choice(name=tz, value=tz)
        for tz in matches[:25]
    ]
