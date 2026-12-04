from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from bot.db import queries
from bot.utils.errors import make_error_id, send_safe_error
from bot.utils.tag_matching import (
    MATCH_THRESHOLD,
    SUGGEST_THRESHOLD,
    build_alias_index,
    find_tag_match,
    get_catalog_names,
    get_default_names,
    load_catalog,
)

if TYPE_CHECKING:
    from bot.bot import GameFinder

log = logging.getLogger(__name__)

CATALOG_PATH = str(Path(__file__).resolve().parent.parent / "data" / "ttrpg_catalog.json")
CATALOG = load_catalog(CATALOG_PATH)
ALIAS_INDEX = build_alias_index(CATALOG)
ALIAS_INDEX_BY_CAT = {
    cat: build_alias_index(CATALOG, cat) for cat in ("system", "tone", "setting")
}

CATEGORY_LABELS = {
    "system": "\U0001f3b2 System",
    "tone": "\U0001f3ad Tone",
    "setting": "\U0001f30d Setting",
}
CATEGORY_ORDER = ["system", "tone", "setting"]

tags_group = app_commands.Group(
    name="tags",
    description="Manage game preference tags for this server",
    default_permissions=discord.Permissions(manage_guild=True),
)


class CatalogPickerView(discord.ui.LayoutView):
    """Admin picks tags from catalog. One Select per category."""

    def __init__(self, db, guild_id: int, user_id: int) -> None:
        super().__init__(timeout=600)
        self.db = db
        self.guild_id = guild_id
        self.user_id = user_id
        self.selected: dict[str, set[str]] = {
            "system": set(),
            "tone": set(),
            "setting": set(),
        }
        self._initialized = False

    async def on_error(self, interaction: discord.Interaction, error: Exception, item) -> None:
        error_id = make_error_id()
        log.exception("Catalog picker error [%s]", error_id, exc_info=error)
        await send_safe_error(interaction, error_id)

    async def build(self) -> None:
        self.clear_items()

        existing_tags = await queries.get_all_tags(self.db, self.guild_id)
        existing_by_cat: dict[str, set[str]] = {"system": set(), "tone": set(), "setting": set()}
        for t in existing_tags:
            existing_by_cat.setdefault(t["category"], set()).add(t["name"])

        has_any_tags = any(bool(v) for v in existing_by_cat.values())

        items: list = [
            discord.ui.TextDisplay(
                "\U0001f3b2 **Seed Game Tags from Catalog**\n"
                "Use the dropdowns below to select which tags players can pick from.\n"
                "Defaults are pre-selected — adjust to fit your server, then hit **Save**."
            ),
        ]

        for cat in CATEGORY_ORDER:
            label = CATEGORY_LABELS[cat]
            catalog_names = get_catalog_names(CATALOG, cat)
            default_names = get_default_names(CATALOG, cat)

            if not self._initialized:
                if has_any_tags:
                    self.selected[cat] = set(existing_by_cat[cat])
                else:
                    self.selected[cat] = set(default_names)

            options = []
            seen = set()
            for name in catalog_names[:25]:
                if name in seen:
                    continue
                seen.add(name)
                options.append(
                    discord.SelectOption(
                        label=name[:100],
                        value=name[:100],
                        default=name in self.selected[cat],
                    )
                )

            if not options:
                items.append(discord.ui.TextDisplay(f"{label} — *no catalog entries*"))
                continue

            sel_count = len(self.selected[cat])
            select = discord.ui.Select(
                custom_id=f"cseed:{cat}:{self.guild_id}",
                placeholder=f"Tap to pick {label.split(' ', 1)[1]} tags...",
                min_values=0,
                max_values=len(options),
                options=options,
            )
            select.callback = self._make_select_callback(cat)
            catalog_name_set = set(catalog_names[:25])
            custom_in_cat = [n for n in self.selected[cat] if n not in catalog_name_set]

            items.append(discord.ui.TextDisplay(
                f"**{label}** — {sel_count} selected ▼"
            ))
            items.append(discord.ui.ActionRow(select))
            if custom_in_cat:
                custom_str = ", ".join(f"**{n}**" for n in sorted(custom_in_cat))
                items.append(discord.ui.TextDisplay(f"  + Custom: {custom_str}"))

        self._initialized = True

        save_btn = discord.ui.Button(
            label="Save",
            style=discord.ButtonStyle.green,
            custom_id=f"cseed:save:{self.guild_id}",
        )
        save_btn.callback = self._on_save

        custom_btn = discord.ui.Button(
            label="+ Custom",
            style=discord.ButtonStyle.secondary,
            custom_id=f"cseed:custom:{self.guild_id}",
        )
        custom_btn.callback = self._on_custom

        cancel_btn = discord.ui.Button(
            label="Cancel",
            style=discord.ButtonStyle.grey,
            custom_id=f"cseed:cancel:{self.guild_id}",
        )
        cancel_btn.callback = self._on_cancel

        total = sum(len(s) for s in self.selected.values())
        items.append(discord.ui.ActionRow(save_btn, custom_btn, cancel_btn))
        items.append(discord.ui.TextDisplay(f"*{total} selected · + Custom for tags not in catalog*"))

        c = discord.ui.Container(*items, accent_colour=discord.Colour.blurple())
        self.add_item(c)

    def _make_select_callback(self, category: str):
        async def callback(interaction: discord.Interaction) -> None:
            values = interaction.data.get("values", [])
            self.selected[category] = set(values)
            await self.build()
            await interaction.response.edit_message(view=self)
        return callback

    async def _on_save(self, interaction: discord.Interaction) -> None:
        created = 0
        for cat in CATEGORY_ORDER:
            existing = await queries.get_tags(self.db, self.guild_id, cat)
            existing_names = {t["name"].lower(): t for t in existing}

            for name in self.selected[cat]:
                if name.lower() not in existing_names:
                    tid = await queries.create_tag(
                        self.db, self.guild_id, cat, name, self.user_id
                    )
                    if tid:
                        created += 1

        PLAYER_PICKER_LIMIT = 5
        warnings = []
        for cat in CATEGORY_ORDER:
            cat_tags = await queries.get_tags(self.db, self.guild_id, cat)
            if len(cat_tags) > PLAYER_PICKER_LIMIT:
                warnings.append(
                    f"⚠️ {CATEGORY_LABELS[cat]} has {len(cat_tags)} tags — "
                    f"players see top {PLAYER_PICKER_LIMIT} in `/available`"
                )

        total = sum(len(s) for s in self.selected.values())
        warn_text = "\n".join(warnings)
        if warn_text:
            warn_text = f"\n\n{warn_text}\nUse `/tags remove` to trim, or players can `+ Add` to find others."

        done_view = discord.ui.LayoutView()
        done_view.add_item(discord.ui.Container(
            discord.ui.TextDisplay(
                f"✅ **Saved {created} new tags** ({total} total).\n"
                f"Players will see these in `/available`.\n"
                f"Use `/tags list` to review, `/tags add` or `/tags remove` to adjust."
                f"{warn_text}"
            ),
            accent_colour=discord.Colour.green() if not warnings else discord.Colour.orange(),
        ))
        await interaction.response.edit_message(view=done_view)
        self.stop()

    async def _on_custom(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(AdminAddTagModal(self))

    async def _on_cancel(self, interaction: discord.Interaction) -> None:
        cancel_view = discord.ui.LayoutView()
        cancel_view.add_item(discord.ui.Container(
            discord.ui.TextDisplay("Cancelled."),
        ))
        await interaction.response.edit_message(view=cancel_view)
        self.stop()


class AdminAddTagModal(discord.ui.Modal, title="Add a custom tag"):
    tag_name = discord.ui.TextInput(
        label="Name", placeholder="e.g. My Homebrew System", max_length=50
    )
    tag_category = discord.ui.TextInput(
        label="Category (system, tone, or setting)",
        placeholder="system",
        max_length=7,
    )

    def __init__(self, picker_view: CatalogPickerView) -> None:
        super().__init__()
        self.picker_view = picker_view

    async def on_submit(self, interaction: discord.Interaction) -> None:
        cat = self.tag_category.value.strip().lower()
        name = self.tag_name.value.strip()
        if cat not in CATEGORY_ORDER:
            await interaction.response.send_message(
                "Category must be `system`, `tone`, or `setting`.", ephemeral=True
            )
            return
        if not name:
            await interaction.response.send_message("Name cannot be empty.", ephemeral=True)
            return

        existing = [t["name"] for t in await queries.get_tags(
            self.picker_view.db, self.picker_view.guild_id, cat
        )]
        catalog_names = get_catalog_names(CATALOG, cat)
        cat_aliases = ALIAS_INDEX_BY_CAT.get(cat, {})
        match_name, score = find_tag_match(name, existing, catalog_names, cat_aliases)

        if match_name and score >= MATCH_THRESHOLD:
            name = match_name

        self.picker_view.selected[cat].add(name)
        await self.picker_view.build()
        await interaction.response.edit_message(view=self.picker_view)


class TagsCog(commands.Cog):
    def __init__(self, bot: GameFinder) -> None:
        self.bot = bot
        self.bot.tree.add_command(tags_group)

    async def cog_unload(self) -> None:
        self.bot.tree.remove_command(tags_group.name)

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: discord.app_commands.AppCommandError,
    ) -> None:
        error_id = make_error_id()
        log.exception("Tags command error [%s]", error_id, exc_info=error)
        await send_safe_error(interaction, error_id)


@tags_group.command(name="seed", description="Seed tags from the TTRPG catalog")
async def tags_seed(interaction: discord.Interaction) -> None:
    bot = interaction.client
    picker = CatalogPickerView(bot.db, interaction.guild_id, interaction.user.id)
    await picker.build()
    await interaction.response.send_message(view=picker, ephemeral=True)


@tags_group.command(name="list", description="List all tags on this server")
async def tags_list(interaction: discord.Interaction) -> None:
    bot = interaction.client
    tags = await queries.get_all_tags(bot.db, interaction.guild_id)

    if not tags:
        await interaction.response.send_message(
            "No tags configured. Run `/tags seed` to get started.", ephemeral=True
        )
        return

    lines = []
    current_cat = None
    for t in tags:
        if t["category"] != current_cat:
            current_cat = t["category"]
            lines.append(f"\n**{CATEGORY_LABELS.get(current_cat, current_cat)}**")
        members = t.get("member_count", 0)
        member_str = f" ({members} players)" if members else ""
        lines.append(f"  `#{t['id']}` {t['name']}{member_str}")

    await interaction.response.send_message("\n".join(lines), ephemeral=True)


@tags_group.command(name="add", description="Add a tag manually")
@app_commands.describe(category="system, tone, or setting", name="Tag name")
@app_commands.choices(
    category=[
        app_commands.Choice(name="System", value="system"),
        app_commands.Choice(name="Tone", value="tone"),
        app_commands.Choice(name="Setting", value="setting"),
    ]
)
async def tags_add(
    interaction: discord.Interaction,
    category: app_commands.Choice[str],
    name: str,
) -> None:
    bot = interaction.client
    cat = category.value
    name = name.strip()

    if not name:
        await interaction.response.send_message("Name cannot be empty.", ephemeral=True)
        return

    existing = [t["name"] for t in await queries.get_tags(bot.db, interaction.guild_id, cat)]
    catalog_names = get_catalog_names(CATALOG, cat)
    match_name, score = find_tag_match(name, existing, catalog_names, ALIAS_INDEX_BY_CAT.get(cat, {}))

    if match_name and score >= MATCH_THRESHOLD:
        if match_name.lower() in {n.lower() for n in existing}:
            await interaction.response.send_message(
                f"**{match_name}** already exists in this server.", ephemeral=True
            )
            return
        tid = await queries.create_tag(
            bot.db, interaction.guild_id, cat, match_name, interaction.user.id
        )
        if tid:
            await interaction.response.send_message(
                f"Created **{match_name}** (matched from \"{name}\").", ephemeral=True
            )
        else:
            await interaction.response.send_message(
                f"Could not create tag. Category may be full (max {queries.MAX_TAGS_PER_CATEGORY}).",
                ephemeral=True,
            )
        return

    if match_name and score >= SUGGEST_THRESHOLD:
        await interaction.response.send_message(
            f"Did you mean **{match_name}**? Run `/tags add` again with that name, "
            f"or use the exact name \"{name}\" if it's intentionally different.",
            ephemeral=True,
        )
        return

    tid = await queries.create_tag(
        bot.db, interaction.guild_id, cat, name, interaction.user.id
    )
    if tid:
        await interaction.response.send_message(
            f"Created **{name}** in {CATEGORY_LABELS[cat]}.", ephemeral=True
        )
    else:
        existing_match = next(
            (n for n in existing if n.lower() == name.lower()), None
        )
        if existing_match:
            await interaction.response.send_message(
                f"**{existing_match}** already exists.", ephemeral=True
            )
        else:
            await interaction.response.send_message(
                f"Could not create tag. Category may be full (max {queries.MAX_TAGS_PER_CATEGORY}).",
                ephemeral=True,
            )


@tags_group.command(name="remove", description="Remove a tag")
@app_commands.describe(tag_id="Tag ID (from /tags list)")
async def tags_remove(interaction: discord.Interaction, tag_id: int) -> None:
    bot = interaction.client
    tags = await queries.get_all_tags(bot.db, interaction.guild_id)
    tag = next((t for t in tags if t["id"] == tag_id), None)

    if not tag:
        await interaction.response.send_message("Tag not found.", ephemeral=True)
        return

    await queries.delete_tag(bot.db, interaction.guild_id, tag_id)
    await interaction.response.send_message(
        f"Removed **{tag['name']}** from {CATEGORY_LABELS.get(tag['category'], tag['category'])}.",
        ephemeral=True,
    )


@tags_group.command(name="rename", description="Rename a tag")
@app_commands.describe(tag_id="Tag ID (from /tags list)", name="New name")
async def tags_rename(interaction: discord.Interaction, tag_id: int, name: str) -> None:
    bot = interaction.client
    tags = await queries.get_all_tags(bot.db, interaction.guild_id)
    tag = next((t for t in tags if t["id"] == tag_id), None)

    if not tag:
        await interaction.response.send_message("Tag not found.", ephemeral=True)
        return

    name = name.strip()
    if not name:
        await interaction.response.send_message("Name cannot be empty.", ephemeral=True)
        return

    existing = [t["name"] for t in await queries.get_tags(bot.db, interaction.guild_id, tag["category"])]
    catalog_names = get_catalog_names(CATALOG, tag["category"])
    match_name, score = find_tag_match(name, existing, catalog_names, ALIAS_INDEX_BY_CAT.get(tag["category"], {}))

    if match_name and score >= MATCH_THRESHOLD and match_name.lower() != tag["name"].lower():
        if match_name.lower() in {n.lower() for n in existing}:
            await interaction.response.send_message(
                f"**{match_name}** already exists. Cannot rename to duplicate.", ephemeral=True
            )
            return
        name = match_name

    await queries.rename_tag(bot.db, interaction.guild_id, tag_id, name)
    await interaction.response.send_message(
        f"Renamed **{tag['name']}** → **{name}**.", ephemeral=True
    )


async def setup(bot: GameFinder) -> None:
    await bot.add_cog(TagsCog(bot))
