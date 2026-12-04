import json

import pytest

from bot.utils.tag_matching import build_alias_index, load_catalog

CATALOG_PATH = "bot/data/ttrpg_catalog.json"


def test_catalog_json_valid():
    cat = load_catalog(CATALOG_PATH)
    assert len(cat["system"]) > 100
    assert len(cat["tone"]) > 30
    assert len(cat["setting"]) > 50


def test_catalog_no_duplicate_aliases():
    cat = load_catalog(CATALOG_PATH)
    for category in ["system", "tone", "setting"]:
        seen: dict[str, str] = {}
        for entry in cat[category]:
            if not isinstance(entry, dict):
                continue
            canonical = entry["name"]
            key = canonical.strip().lower()
            if key in seen:
                pytest.fail(
                    f"Duplicate canonical in {category}: '{canonical}' vs '{seen[key]}'"
                )
            seen[key] = canonical
            for alias in entry.get("aliases", []):
                akey = alias.strip().lower()
                if akey in seen:
                    pytest.fail(
                        f"Duplicate alias in {category}: '{alias}' ({canonical}) vs '{seen[akey]}'"
                    )
                seen[akey] = canonical


def test_catalog_defaults_exist_in_entries():
    with open(CATALOG_PATH) as f:
        raw = json.load(f)
    defaults = raw["_meta"]["defaults"]
    for category in ["system", "tone", "setting"]:
        entry_names = {e["name"] for e in raw[category] if isinstance(e, dict)}
        for name in defaults[category]:
            assert name in entry_names, f"Default '{name}' not found in {category} entries"


def test_catalog_all_entries_have_name():
    with open(CATALOG_PATH) as f:
        raw = json.load(f)
    for category in ["system", "tone", "setting"]:
        for i, entry in enumerate(raw[category]):
            assert isinstance(entry, dict), f"{category}[{i}] is not a dict"
            assert "name" in entry, f"{category}[{i}] missing 'name'"
            assert entry["name"].strip(), f"{category}[{i}] has empty name"


def test_alias_index_builds_without_error():
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat)
    assert len(index) > 200
