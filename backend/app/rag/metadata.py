"""Metadata validation and merge helpers for ingested documents."""

from __future__ import annotations

import re

FILIERES: tuple[str, ...] = (
    "IATD",
    "GED",
    "CIVIL",
    "GEE",
    "GIP",
    "GI-ILSI",
    "GME",
    "GMP",
    "GMS",
    "GM-CISM",
)
DEFAULT_FILIERE = "GI-ILSI"
MIN_YEAR = 1900
MAX_YEAR = 2100

_YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")


def as_str(value) -> str:
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, (list, tuple)):
        value = value[0] if value else ""
    if isinstance(value, dict):
        return ""
    text = str(value).replace("\x00", " ")
    return re.sub(r"\s+", " ", text).strip()


def valid_year(value) -> int:
    if value is None or isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        year = int(value)
    else:
        text = str(value).strip()
        match = _YEAR_RE.search(text)
        if match:
            year = int(match.group(1))
        else:
            try:
                year = int(float(text))
            except (TypeError, ValueError):
                return 0
    return year if MIN_YEAR <= year <= MAX_YEAR else 0


def valid_filiere(value) -> str:
    text = as_str(value).upper()
    if not text:
        return ""
    compact = re.sub(r"\s+", " ", text)
    for candidate in (
        compact,
        compact.replace(" ", "-"),
        compact.replace("_", "-"),
        compact.replace("_", " "),
    ):
        if candidate in FILIERES:
            return candidate
    return ""


def normalize_keywords(value, limit: int = 12) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        items: list = re.split(r"[,;]", value)
    elif isinstance(value, (list, tuple, set)):
        items = []
        for item in value:
            if isinstance(item, str):
                items.extend(re.split(r"[,;]", item))
            elif item is not None and not isinstance(item, (dict, list, tuple, set)):
                items.append(str(item))
    else:
        items = [str(value)]

    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        text = as_str(item).strip(" .;,-")
        if not text:
            continue
        if len(text) > 40:
            text = " ".join(text.split()[:5])[:40].strip()
        if not text:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
        if len(out) >= limit:
            break
    return out


def merge_existing(proposal: dict, existing: dict | None) -> dict:
    """Fill only empty proposal fields from already-known metadata."""
    if not isinstance(existing, dict) or not existing:
        return proposal
    merged = dict(proposal)
    for field in ("title", "author", "encadrant", "company"):
        if not merged.get(field):
            merged[field] = as_str(existing.get(field))[:300]
    if not merged.get("filiere"):
        merged["filiere"] = valid_filiere(existing.get("filiere"))
    if not merged.get("year"):
        merged["year"] = valid_year(existing.get("year"))
    if not merged.get("keywords"):
        merged["keywords"] = normalize_keywords(existing.get("keywords"))
    return merged


def finalize(data: dict) -> dict:
    """Return validated metadata with safe defaults."""
    return {
        "title": as_str(data.get("title"))[:300],
        "author": as_str(data.get("author"))[:200],
        "year": valid_year(data.get("year")),
        "filiere": valid_filiere(data.get("filiere")) or DEFAULT_FILIERE,
        "encadrant": as_str(data.get("encadrant"))[:200],
        "company": as_str(data.get("company"))[:200],
        "keywords": normalize_keywords(data.get("keywords")),
    }
