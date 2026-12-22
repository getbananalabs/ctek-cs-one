"""Tests of the translations."""

import json
from pathlib import Path
from typing import Any

FOLDER = Path(__file__).parent.parent / "custom_components/ctek_cs_one/translations"


def paths(node: Any, prefix: str = "") -> set[str]:
    if not isinstance(node, dict):
        return {prefix}
    return {path for key, sub in node.items() for path in paths(sub, f"{prefix}/{key}")}


def test_languages_have_the_same_texts() -> None:
    english, *others = (
        paths(json.loads((FOLDER / f"{language}.json").read_text(encoding="utf-8")))
        for language in ("en", "cs")
    )
    assert all(other == english for other in others)
