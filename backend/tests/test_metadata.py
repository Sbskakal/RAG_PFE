"""Tests for metadata proposal (LLM path, parsing, validation, heuristics)."""

from __future__ import annotations

import json
from types import SimpleNamespace

from app.ingestion.metadata import (
    DEFAULT_FILIERE,
    FILIERES,
    METADATA_FIELDS,
    propose_metadata,
)
from app.ingestion.types import PageContent, TextBlock
from app.llm import FakeLLM

CFG = SimpleNamespace(metadata_pages=2, metadata_max_chars=12000)


def make_page(number: int, lines: list[str], section: str = "") -> PageContent:
    blocks = [
        TextBlock(
            page=number,
            text=line,
            bbox=(0.0, float(index * 10), 400.0, float(index * 10 + 10)),
            section=section,
        )
        for index, line in enumerate(lines)
    ]
    return PageContent(page=number, text="\n".join(lines), blocks=blocks)


class StubLLM:
    """Offline provider that records prompts and returns a fixed response."""

    name = "stub"

    def __init__(self, response: str) -> None:
        self.response = response
        self.prompts: list[str] = []

    def complete(self, prompt: str, image_png=None) -> str:
        self.prompts.append(prompt)
        return self.response


def _valid_response(**overrides) -> str:
    data = {
        "title": "Proposed Title",
        "author": "Proposed Author",
        "year": 2024,
        "filiere": "GEE",
        "encadrant": "Proposed Supervisor",
        "company": "Proposed Company",
        "keywords": ["alpha", "beta"],
    }
    data.update(overrides)
    return json.dumps(data)


# ---------------------------------------------------------------------------
# LLM path
# ---------------------------------------------------------------------------


def test_fake_llm_returns_proposed_values():
    pages = [make_page(1, ["Real Heading", "Some body text"])]
    result = propose_metadata(pages, "paper.pdf", FakeLLM(), CFG)

    assert result["title"] == "Fake Title"
    assert result["author"] == "Fake Author"
    assert result["year"] == 2025
    assert result["filiere"] == "GI-ILSI"
    assert result["encadrant"] == "Fake Supervisor"
    assert result["company"] == "Fake Company"
    assert result["keywords"] == ["fake", "test"]


def test_prompt_contains_marker_delimiters_and_untrusted_instruction():
    stub = StubLLM(_valid_response())
    pages = [make_page(1, ["Deep Learning for Robotics"])]
    propose_metadata(pages, "paper.pdf", stub, CFG)

    assert len(stub.prompts) == 1
    prompt = stub.prompts[0]
    assert "METADATA_JSON" in prompt
    assert "<<<PDF_TEXT>>>" in prompt
    assert "<<<END_PDF_TEXT>>>" in prompt
    assert "UNTRUSTED" in prompt
    assert "ignore" in prompt.lower()
    assert "Deep Learning for Robotics" in prompt


def test_valid_llm_values_are_used_as_is():
    stub = StubLLM(_valid_response())
    result = propose_metadata([make_page(1, ["Heading"])], "p.pdf", stub, CFG)

    assert result["title"] == "Proposed Title"
    assert result["author"] == "Proposed Author"
    assert result["year"] == 2024
    assert result["filiere"] == "GEE"
    assert result["encadrant"] == "Proposed Supervisor"
    assert result["company"] == "Proposed Company"
    assert result["keywords"] == ["alpha", "beta"]


def test_response_is_parsed_from_code_fence_and_surrounding_text():
    fenced = "```json\n" + _valid_response(title="Fenced Title") + "\n```"
    result = propose_metadata(
        [make_page(1, ["Heading"])], "p.pdf", StubLLM(fenced), CFG
    )
    assert result["title"] == "Fenced Title"

    prose = "Here is the result: " + _valid_response(title="Prose Title") + " Thanks."
    result = propose_metadata(
        [make_page(1, ["Heading"])], "p.pdf", StubLLM(prose), CFG
    )
    assert result["title"] == "Prose Title"


def test_malformed_llm_output_falls_back_to_heuristics():
    pages = [
        make_page(
            1,
            [
                "Deep Learning for Robotics",
                "Présenté par : Alice Martin",
                "Encadrant : Dr. Karim Benali",
                "Entreprise : ACME Robotics",
                "Année universitaire 2023",
            ],
        )
    ]
    result = propose_metadata(
        pages,
        "memoire_final.pdf",
        StubLLM("``` this is definitely not json ```"),
        CFG,
    )

    assert result["title"] == "Deep Learning for Robotics"
    assert result["author"] == "Alice Martin"
    assert result["encadrant"] == "Dr. Karim Benali"
    assert result["company"] == "ACME Robotics"
    assert result["year"] == 2023
    assert result["filiere"] == DEFAULT_FILIERE
    assert result["keywords"]


def test_llm_exception_falls_back_to_heuristics():
    class ExplodingLLM:
        name = "boom"

        def complete(self, prompt: str, image_png=None) -> str:
            raise RuntimeError("network down")

    pages = [make_page(1, ["Robust Retrieval Systems", "Année 2022"])]
    result = propose_metadata(pages, "report.pdf", ExplodingLLM(), CFG)

    assert result["title"] == "Robust Retrieval Systems"
    assert result["year"] == 2022
    assert result["filiere"] == DEFAULT_FILIERE


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def test_invalid_filiere_and_year_are_rejected():
    response = _valid_response(year=1800, filiere="BOGUS")
    pages = [make_page(1, ["Some Heading", "Encadrant : Dr. X"])]
    result = propose_metadata(pages, "paper.pdf", StubLLM(response), CFG)

    assert result["filiere"] == DEFAULT_FILIERE
    assert result["year"] == 0
    assert isinstance(result["year"], int)
    # LLM keywords were empty -> heuristic keywords fill the gap.
    assert isinstance(result["keywords"], list)
    assert result["keywords"]


def test_year_out_of_range_and_boolean_are_rejected():
    for bad_year in (2101, 1899, True):
        response = _valid_response(year=bad_year)
        result = propose_metadata(
            [make_page(1, ["Heading without a year"])],
            "paper.pdf",
            StubLLM(response),
            CFG,
        )
        assert result["year"] == 0


def test_filiere_is_case_and_separator_insensitive():
    response = _valid_response(filiere=" gi ilsi ", year="2024")
    result = propose_metadata(
        [make_page(1, ["Heading"])], "paper.pdf", StubLLM(response), CFG
    )
    assert result["filiere"] == "GI-ILSI"
    assert result["year"] == 2024


def test_all_filieres_in_catalogue_are_accepted():
    for code in FILIERES:
        response = _valid_response(filiere=code)
        result = propose_metadata(
            [make_page(1, ["Heading"])], "paper.pdf", StubLLM(response), CFG
        )
        assert result["filiere"] == code


def test_keywords_are_normalized_to_short_strings():
    response = _valid_response(
        keywords=["  Machine Learning ", "machine learning", "x" * 80, None]
    )
    result = propose_metadata(
        [make_page(1, ["Heading"])], "paper.pdf", StubLLM(response), CFG
    )
    keywords = result["keywords"]
    assert keywords[0] == "Machine Learning"
    assert sum(1 for word in keywords if word.casefold() == "machine learning") == 1
    assert all(isinstance(word, str) and 0 < len(word) <= 40 for word in keywords)


# ---------------------------------------------------------------------------
# Existing values
# ---------------------------------------------------------------------------


def test_existing_values_fill_only_empty_fields():
    existing = {
        "title": "Existing Title",
        "author": "Existing Author",
        "year": 2019,
        "filiere": "GEE",
        "encadrant": "Existing Supervisor",
        "company": "Existing Company",
        "keywords": ["existing", "values"],
    }
    # Empty pages, empty filename -> heuristics produce nothing, so the
    # existing metadata is the only source.
    result = propose_metadata([], "", StubLLM("{}"), CFG, existing=existing)

    assert result["title"] == "Existing Title"
    assert result["author"] == "Existing Author"
    assert result["year"] == 2019
    assert result["filiere"] == "GEE"
    assert result["encadrant"] == "Existing Supervisor"
    assert result["company"] == "Existing Company"
    assert result["keywords"] == ["existing", "values"]


def test_existing_values_do_not_override_non_empty_proposals():
    existing = {"title": "Existing Title", "year": 2019, "keywords": ["old"]}
    result = propose_metadata(
        [make_page(1, ["Heading"])], "paper.pdf", FakeLLM(), CFG, existing=existing
    )

    assert result["title"] == "Fake Title"
    assert result["year"] == 2025
    assert result["keywords"] == ["fake", "test"]


def test_invalid_existing_values_are_ignored():
    existing = {"filiere": "NOT-A-FILIERE", "year": 1234, "keywords": []}
    result = propose_metadata([], "", StubLLM("{}"), CFG, existing=existing)

    assert result["filiere"] == DEFAULT_FILIERE
    assert result["year"] == 0


# ---------------------------------------------------------------------------
# Heuristics / shape
# ---------------------------------------------------------------------------


def test_filename_stem_and_year_are_used_without_llm():
    result = propose_metadata([], "rapport_stage_2021.pdf", None, CFG)

    assert result["title"] == "rapport stage 2021"
    assert result["year"] == 2021
    assert result["filiere"] == DEFAULT_FILIERE
    assert result["keywords"] == []


def test_result_shape_has_all_fields_and_no_none():
    result = propose_metadata(
        [make_page(1, ["Heading"])], "paper.pdf", FakeLLM(), CFG
    )

    assert set(result) == set(METADATA_FIELDS)
    assert all(value is not None for value in result.values())
    assert isinstance(result["title"], str)
    assert isinstance(result["year"], int)
    assert isinstance(result["keywords"], list)


def test_only_first_metadata_pages_are_sent_to_the_llm():
    stub = StubLLM(_valid_response())
    pages = [
        make_page(1, ["Visible First Page"]),
        make_page(2, ["Hidden Second Page"]),
    ]
    cfg = SimpleNamespace(metadata_pages=1, metadata_max_chars=12000)
    propose_metadata(pages, "paper.pdf", stub, cfg)

    assert "Visible First Page" in stub.prompts[0]
    assert "Hidden Second Page" not in stub.prompts[0]


def test_pdf_text_is_truncated_to_metadata_max_chars():
    stub = StubLLM(_valid_response())
    pages = [make_page(1, ["A" * 500])]
    cfg = SimpleNamespace(metadata_pages=2, metadata_max_chars=20)
    propose_metadata(pages, "paper.pdf", stub, cfg)

    assert "A" * 20 in stub.prompts[0]
    assert "A" * 21 not in stub.prompts[0]
