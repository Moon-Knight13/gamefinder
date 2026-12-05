from __future__ import annotations

import json
import logging

from rapidfuzz import fuzz, process, utils

log = logging.getLogger(__name__)

MATCH_THRESHOLD = 80
SUGGEST_THRESHOLD = 65
MIN_INPUT_LENGTH = 3
STOPWORDS = frozenset(
    {
        "the",
        "a",
        "an",
        "of",
        "and",
        "in",
        "on",
        "or",
        "for",
        "to",
        "is",
        "it",
        "my",
        "game",
        "rpg",
        "play",
        "this",
        "that",
        "with",
        "from",
    }
)

_EMPTY_CATALOG: dict = {"system": [], "tone": [], "setting": [], "_meta": {"defaults": {}}}


def load_catalog(path: str) -> dict:
    try:
        with open(path) as f:
            data = json.load(f)
        for key in ("system", "tone", "setting"):
            if key not in data:
                data[key] = []
        if "_meta" not in data:
            data["_meta"] = {"defaults": {}}
        return data
    except (FileNotFoundError, json.JSONDecodeError):
        log.warning("Failed to load TTRPG catalog from %s", path)
        return {"system": [], "tone": [], "setting": [], "_meta": {"defaults": {}}}


def build_alias_index(catalog: dict, category: str | None = None) -> dict[str, str]:
    index: dict[str, str] = {}
    categories = (category,) if category else ("system", "tone", "setting")
    for cat in categories:
        for entry in catalog.get(cat, []):
            if not isinstance(entry, dict):
                continue
            canonical = entry["name"]
            key = canonical.strip().lower()
            if key not in index:
                index[key] = canonical
            for alias in entry.get("aliases", []):
                akey = alias.strip().lower()
                if akey not in index:
                    index[akey] = canonical
    return index


def get_catalog_names(catalog: dict, category: str) -> list[str]:
    return [e["name"] for e in catalog.get(category, []) if isinstance(e, dict) and "name" in e]


def get_default_names(catalog: dict, category: str) -> list[str]:
    return list(catalog.get("_meta", {}).get("defaults", {}).get(category, []))


def find_tag_match(
    input_name: str,
    existing_tags: list[str],
    catalog_entries: list[str],
    catalog_aliases: dict[str, str],
) -> tuple[str | None, float]:
    normalized = input_name.strip().lower()
    if not normalized or len(normalized) < MIN_INPUT_LENGTH:
        return None, 0

    if normalized in STOPWORDS:
        return None, 0

    if normalized in catalog_aliases:
        return catalog_aliases[normalized], 100

    all_candidates = list(dict.fromkeys(existing_tags + catalog_entries))
    if all_candidates:
        result = process.extractOne(
            input_name,
            all_candidates,
            scorer=fuzz.WRatio,
            score_cutoff=SUGGEST_THRESHOLD,
            processor=utils.default_process,
        )
        if result:
            return result[0], result[1]

    return None, 0
