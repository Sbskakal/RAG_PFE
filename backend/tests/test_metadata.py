"""Unit tests for metadata validation and merge helpers."""

from app.rag.metadata import (
    DEFAULT_FILIERE,
    FILIERES,
    finalize,
    merge_existing,
    normalize_keywords,
    valid_filiere,
    valid_year,
)


def test_finalize_validates_and_defaults():
    result = finalize(
        {
            "title": "  Detection de defauts  ",
            "author": "A. Eleve",
            "year": "2024",
            "filiere": "gi ilsI",
            "encadrant": "Pr. Hosni",
            "keywords": ["vision", "YOLO", "vision"],
        }
    )
    assert result["title"] == "Detection de defauts"
    assert result["year"] == 2024
    assert result["filiere"] == "GI-ILSI"
    assert result["keywords"] == ["vision", "YOLO"]


def test_finalize_rejects_invalid_values():
    result = finalize({"year": 1800, "filiere": "UNKNOWN"})
    assert result["year"] == 0
    assert result["filiere"] == DEFAULT_FILIERE


def test_merge_existing_only_fills_empty_fields():
    merged = merge_existing(
        {"title": "LLM title", "author": "", "year": 0, "keywords": []},
        {
            "name": "Admin title",
            "author": "Admin author",
            "year": 2020,
            "filiere": "GIP",
            "keywords": "vision, yolo",
        },
    )
    assert merged["title"] == "LLM title"
    assert merged["author"] == "Admin author"
    assert merged["year"] == 2020
    assert merged["filiere"] == "GIP"
    assert merged["keywords"] == ["vision", "yolo"]


def test_keyword_normalization_is_deduplicated_and_bounded():
    keywords = normalize_keywords("a, A; b, c", limit=2)
    assert keywords == ["a", "b"]


def test_filiere_and_year_validation():
    assert valid_filiere("gi-ilSI") == "GI-ILSI"
    assert valid_filiere("not-a-track") == ""
    assert valid_year("published in 2019") == 2019
    assert valid_year(1000) == 0
    assert set(FILIERES).issuperset({"GIP", "GI-ILSI", "GM-CISM"})
