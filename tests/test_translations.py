"""Tests of the translations."""

import ast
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


def abort_reasons(flow: ast.ClassDef) -> set[str]:
    """Return the reasons a flow can abort with."""
    reasons = set()
    for node in ast.walk(flow):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "attr", "")
        if name == "_abort_if_unique_id_configured":
            reasons.add("already_configured")
        if name == "async_update_and_abort":
            # Without a reason, Home Assistant uses its own message.
            assert any(keyword.arg == "reason" for keyword in node.keywords)
        for keyword in node.keywords:
            if keyword.arg == "reason":
                reasons |= {
                    constant.value
                    for constant in ast.walk(keyword.value)
                    if isinstance(constant, ast.Constant)
                    and isinstance(constant.value, str)
                }
    return reasons


def test_every_abort_reason_has_a_text() -> None:
    source = (FOLDER.parent / "config_flow.py").read_text(encoding="utf-8")
    flows = {
        node.name: node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.ClassDef)
    }
    sections = {
        "CtekConfigFlow": ("config",),
        "VehicleSubentryFlow": ("config_subentries", "vehicle"),
    }
    assert {name for name, flow in flows.items() if abort_reasons(flow)} <= set(
        sections
    )
    for language in ("en", "cs"):
        texts = json.loads((FOLDER / f"{language}.json").read_text(encoding="utf-8"))
        for name, path in sections.items():
            section = texts
            for key in path:
                section = section[key]
            reasons = abort_reasons(flows[name])
            assert reasons
            assert reasons <= set(section["abort"]), (language, name)
            assert all(section["abort"][reason].strip() for reason in reasons)


def test_every_subentry_flow_has_a_menu_text() -> None:
    texts = json.loads((FOLDER / "en.json").read_text(encoding="utf-8"))
    vehicle = texts["config_subentries"]["vehicle"]
    assert set(vehicle["initiate_flow"]) == {"user", "reconfigure"}
    assert set(vehicle["step"]) == {"user", "reconfigure"}
