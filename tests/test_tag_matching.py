import pytest

from bot.utils.tag_matching import (
    MATCH_THRESHOLD,
    MIN_INPUT_LENGTH,
    STOPWORDS,
    SUGGEST_THRESHOLD,
    build_alias_index,
    find_tag_match,
    get_catalog_names,
    get_default_names,
    load_catalog,
)

CATALOG_PATH = "bot/data/ttrpg_catalog.json"


def test_load_catalog_returns_three_categories():
    cat = load_catalog(CATALOG_PATH)
    assert "system" in cat
    assert "tone" in cat
    assert "setting" in cat
    assert len(cat["system"]) > 100


def test_load_catalog_missing_file_returns_empty():
    cat = load_catalog("/nonexistent/path.json")
    assert cat["system"] == []
    assert cat["tone"] == []
    assert cat["setting"] == []


def test_build_alias_index_maps_dnd():
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat)
    assert index["dnd"] == "D&D 5e"
    assert index["pf2e"] == "Pathfinder 2e"
    assert index["coc"] == "Call of Cthulhu"
    assert index["d&d 5e"] == "D&D 5e"


def test_get_catalog_names():
    cat = load_catalog(CATALOG_PATH)
    names = get_catalog_names(cat, "system")
    assert "D&D 5e" in names
    assert "Pathfinder 2e" in names


def test_get_default_names():
    cat = load_catalog(CATALOG_PATH)
    defaults = get_default_names(cat, "system")
    assert "D&D 5e" in defaults
    assert len(defaults) == 10


def test_find_tag_match_exact_alias():
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat)
    names = get_catalog_names(cat, "system")
    name, score = find_tag_match("dnd", [], names, index)
    assert name == "D&D 5e"
    assert score == 100


def test_find_tag_match_typo():
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat)
    names = get_catalog_names(cat, "system")
    name, score = find_tag_match("Pathfidner 2e", [], names, index)
    assert name == "Pathfinder 2e"
    assert score >= SUGGEST_THRESHOLD


def test_find_tag_match_case_insensitive():
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat)
    names = get_catalog_names(cat, "tone")
    name, score = find_tag_match("GRIMDARK", [], names, index)
    assert name == "Grimdark"


def test_find_tag_match_no_match_returns_none():
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat)
    names = get_catalog_names(cat, "system")
    name, score = find_tag_match("Twilight 2000", [], names, index)
    assert name is None
    assert score == 0


def test_find_tag_match_stopword_rejected():
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat)
    names = get_catalog_names(cat, "system")
    name, score = find_tag_match("the", [], names, index)
    assert name is None


def test_find_tag_match_short_input_rejected():
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat)
    names = get_catalog_names(cat, "system")
    name, score = find_tag_match("AW", [], names, index)
    assert name is None


def test_find_tag_match_empty_input():
    name, score = find_tag_match("", [], [], {})
    assert name is None


def test_find_tag_match_existing_guild_tag_preferred():
    name, score = find_tag_match("My Custom System", ["My Custom System"], [], {})
    assert name == "My Custom System"
    assert score >= MATCH_THRESHOLD
