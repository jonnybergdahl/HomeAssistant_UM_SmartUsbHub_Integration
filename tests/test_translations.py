"""Tests that the translation files stay in step."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

import pytest

COMPONENT = Path(__file__).parent.parent / "custom_components" / "um_smart_usb_hub"
ENGLISH = COMPONENT / "translations" / "en.json"
OTHERS = sorted(set(ENGLISH.parent.glob("*.json")) - {ENGLISH})


def _placeholders(node: dict[str, Any], path: str = "") -> dict[str, list[str]]:
    """Map the path of every text to the placeholders in it."""
    result: dict[str, list[str]] = {}
    for key, value in node.items():
        if isinstance(value, dict):
            result |= _placeholders(value, f"{path}/{key}")
        else:
            result[f"{path}/{key}"] = sorted(re.findall(r"{\w+}", value))
    return result


def test_strings_match_english() -> None:
    strings = json.loads((COMPONENT / "strings.json").read_text(encoding="utf-8"))
    assert strings == json.loads(ENGLISH.read_text(encoding="utf-8"))


@pytest.mark.parametrize("file", OTHERS, ids=lambda file: file.stem)
def test_same_keys_and_placeholders(file: Path) -> None:
    english = _placeholders(json.loads(ENGLISH.read_text(encoding="utf-8")))
    assert _placeholders(json.loads(file.read_text(encoding="utf-8"))) == english
