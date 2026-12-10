"""Duplicate semantic models: the normalised full name (issue #162). Pure; no database.

A duplicate is two or more semantic models whose names match after trimming, folding case, collapsing
runs of spaces and removing copy suffixes such as " (1)", " - Copy" and " - Copy (2)". The whole name
must match: "Sales Report" and "Sales Reporting" are not duplicates. Models are counted, not names.
"""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

#: A trailing " (1)", " - Copy", " - Copy (2)", " Copy" or " (Copy)", case-insensitive.
_COPY_SUFFIX = re.compile(r"(?:\s*-\s*copy(?:\s*\(\d+\))?|\s+copy(?:\s*\(\d+\))?|\s*\(copy\)|\s*\(\d{1,3}\))\s*$",
                          re.IGNORECASE)


def normalise_model_name(name: str | None) -> str:
    """The comparison key of a model name ("" when it has none)."""
    text = " ".join((name or "").split()).casefold()
    while True:
        stripped = _COPY_SUFFIX.sub("", text).strip()
        if stripped == text:
            return text
        text = stripped


def duplicate_models(models: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The models that share a normalised name with at least one other model.

    Each result is the input row plus ``normalised_name`` and ``group_size``. A model with an empty
    normalised name is never a duplicate. Sorted by normalised name, then name, then ID.
    """
    groups: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for m in models:
        key = normalise_model_name(m.get("name"))
        if key:
            groups[key].append(m)
    out = [{**m, "normalised_name": key, "group_size": len(rows)}
           for key, rows in groups.items() if len(rows) > 1 for m in rows]
    out.sort(key=lambda r: (r["normalised_name"], (r.get("name") or "").casefold(), str(r.get("id"))))
    return out
