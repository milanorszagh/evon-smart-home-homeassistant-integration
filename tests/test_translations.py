"""Translation consistency tests (no Home Assistant framework required).

hassfest only validates strings.json and translations/en.json; these tests keep
the other nine languages in lock-step and make sure values that reach the UI
through selectors or enum states are translatable.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import re

import pytest
import yaml

COMPONENT_DIR = Path(__file__).resolve().parent.parent / "custom_components" / "evon"
STRINGS = json.loads((COMPONENT_DIR / "strings.json").read_text(encoding="utf-8"))
TRANSLATION_FILES = sorted((COMPONENT_DIR / "translations").glob("*.json"))
TRANSLATIONS = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in TRANSLATION_FILES}
SERVICES = yaml.safe_load((COMPONENT_DIR / "services.yaml").read_text(encoding="utf-8"))


def _leaf_paths(node: dict, prefix: str = "") -> set[str]:
    paths: set[str] = set()
    for key, value in node.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            paths |= _leaf_paths(value, path)
        else:
            paths.add(path)
    return paths


def _select_fields() -> list[tuple[str, str, dict]]:
    """Return (service, field, selector) for every select selector with options."""
    found = []
    for service, definition in SERVICES.items():
        for field, spec in (definition.get("fields") or {}).items():
            select = (spec.get("selector") or {}).get("select")
            if select and select.get("options"):
                found.append((service, field, select))
    assert found, "expected at least one select selector in services.yaml"
    return found


def test_translation_files_cover_all_languages():
    assert set(TRANSLATIONS) == {"cs", "de", "en", "es", "fr", "it", "pl", "pt", "sk", "sl"}


def test_en_matches_strings():
    assert TRANSLATIONS["en"] == STRINGS


@pytest.mark.parametrize("lang", sorted(TRANSLATIONS))
def test_every_language_has_exactly_the_strings_keys(lang):
    expected = _leaf_paths(STRINGS)
    actual = _leaf_paths(TRANSLATIONS[lang])
    assert actual == expected, f"{lang}: missing={sorted(expected - actual)} extra={sorted(actual - expected)}"


@pytest.mark.parametrize(("service", "field", "select"), _select_fields())
def test_service_select_options_are_translatable(service, field, select):
    """Select selectors with fixed options must carry a translation_key, and
    every language must label every option (otherwise the UI shows raw values)."""
    key = select.get("translation_key")
    assert key, f"{service}.{field}: select selector has no translation_key"
    for lang, data in TRANSLATIONS.items():
        labels = data.get("selector", {}).get(key, {}).get("options", {})
        assert set(labels) == set(select["options"]), f"{lang}: selector.{key}.options mismatch"


@pytest.mark.parametrize(
    ("selector_key", "entity_key"),
    [("home_state", "home_state"), ("season_mode", "season_mode")],
)
def test_service_option_labels_match_select_entity_states(selector_key, entity_key):
    """The action dropdown and the select entity must use the same wording."""
    for lang, data in TRANSLATIONS.items():
        option_labels = data["selector"][selector_key]["options"]
        state_labels = data["entity"]["select"][entity_key]["state"]
        assert option_labels == state_labels, f"{lang}: selector.{selector_key} vs entity.select.{entity_key}.state"


def test_websocket_status_sensor_states_are_translated():
    for lang, data in TRANSLATIONS.items():
        states = data["entity"]["sensor"]["websocket_status"].get("state", {})
        assert set(states) == {"connected", "disconnected", "disabled"}, f"{lang}: websocket_status states"
        assert all(value.strip() for value in states.values()), f"{lang}: empty websocket_status state label"


def _leaf_values(node: dict, prefix: str = "") -> dict[str, str]:
    values: dict[str, str] = {}
    for key, value in node.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            values |= _leaf_values(value, path)
        else:
            values[path] = value
    return values


_PLACEHOLDER = re.compile(r"\{([a-z_][a-z0-9_]*)\}")


@pytest.mark.parametrize("lang", sorted(TRANSLATIONS))
def test_every_language_uses_the_same_placeholders(lang):
    """HA fills {placeholders} by name: a translated, dropped or invented one
    shows up literally (or loses the value) in that language only (I18N-50)."""
    expected = {path: set(_PLACEHOLDER.findall(text)) for path, text in _leaf_values(STRINGS).items()}
    mismatches = {
        path: (sorted(expected.get(path, set())), sorted(set(_PLACEHOLDER.findall(text))))
        for path, text in _leaf_values(TRANSLATIONS[lang]).items()
        if set(_PLACEHOLDER.findall(text)) != expected.get(path, set())
    }
    assert not mismatches, f"{lang}: placeholder mismatch (strings.json, {lang}) {mismatches}"


# --- Python sources ↔ strings.json (I18N-1, I18N-2, I18N-4) -----------------------

_SOURCES = {path.name: ast.parse(path.read_text(encoding="utf-8")) for path in COMPONENT_DIR.glob("*.py")}
_ENTITY_PLATFORMS = ("binary_sensor", "button", "event", "image", "select", "sensor", "switch")
# Internal safety checks that never reach a user in normal operation.
_ALLOWED_PLAIN_MESSAGES = {
    "Recording path escapes media directory",
    "Frames path escapes media directory",
}


def _call_name(call: ast.Call) -> str:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Call) and _call_name(func) == "type":
        return "type(err)"  # re-raise preserving the exception class
    return ""


def _keyword(call: ast.Call, name: str) -> ast.expr | None:
    return next((kw.value for kw in call.keywords if kw.arg == name), None)


def _exception_calls() -> list[tuple[str, ast.Call]]:
    found = []
    for filename, tree in _SOURCES.items():
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _keyword(node, "translation_domain") is not None:
                name = _call_name(node)
                if name.endswith("Error") or name == "type(err)":
                    found.append((filename, node))
    return found


def test_translated_exceptions_exist_with_matching_placeholders():
    """Every translated exception key the integration raises is in strings.json,
    with exactly the placeholders the raise site passes (I18N-4)."""
    calls = _exception_calls()
    assert len(calls) >= 11, "expected the translated raise sites to be found"
    messages = STRINGS["exceptions"]
    for filename, call in calls:
        key_node = _keyword(call, "translation_key")
        assert isinstance(key_node, ast.Constant), f"{filename}:{call.lineno}: translation_key must be a literal"
        key = key_node.value
        assert key in messages, f"{filename}:{call.lineno}: exceptions.{key} missing in strings.json"
        placeholders_node = _keyword(call, "translation_placeholders")
        passed = (
            {k.value for k in placeholders_node.keys if isinstance(k, ast.Constant)}
            if isinstance(placeholders_node, ast.Dict)
            else set()
        )
        assert passed == set(_PLACEHOLDER.findall(messages[key]["message"])), f"{filename}:{call.lineno}: {key}"


def test_every_exception_string_is_used():
    used = {_keyword(call, "translation_key").value for _, call in _exception_calls()}
    assert set(STRINGS["exceptions"]) == used


def test_no_plain_english_user_facing_errors():
    """HomeAssistantError/ServiceValidationError reach the UI: they must use a
    translation key, not a hard-coded English message (I18N-4)."""
    offenders = []
    for filename, tree in _SOURCES.items():
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call)):
                continue
            if _call_name(node.exc) not in ("HomeAssistantError", "ServiceValidationError"):
                continue
            if not node.exc.args:
                continue
            first = node.exc.args[0]
            if isinstance(first, ast.Constant) and first.value in _ALLOWED_PLAIN_MESSAGES:
                continue
            offenders.append(f"{filename}:{node.lineno}")
    assert not offenders, offenders


def _entity_translation_keys(platform: str) -> list[tuple[int, str]]:
    keys = []
    for node in ast.walk(_SOURCES[f"{platform}.py"]):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "_attr_translation_key" for t in node.targets
        ):
            keys.append((node.lineno, node.value.value))
        elif isinstance(node, ast.Call) and _call_name(node).endswith("EntityDescription"):
            assert _keyword(node, "name") is None, f"{platform}.py:{node.lineno}: hard-coded entity name"
            key_node = _keyword(node, "translation_key")
            assert isinstance(key_node, ast.Constant), f"{platform}.py:{node.lineno}: translation_key missing"
            keys.append((node.lineno, key_node.value))
    return keys


@pytest.mark.parametrize("platform", _ENTITY_PLATFORMS)
def test_entity_translation_keys_exist(platform):
    """Entity names come from strings.json, never from a hard-coded English name (I18N-1/2)."""
    keys = _entity_translation_keys(platform)
    assert keys
    for lineno, key in keys:
        assert "name" in STRINGS["entity"][platform].get(key, {}), f"{platform}.py:{lineno}: entity.{platform}.{key}"


def _entity_classes() -> dict[str, tuple[list[str], set[str]]]:
    """Map every class in the component to (base names, class-level _attr_* names set to True or a key)."""
    classes = {}
    for tree in _SOURCES.values():
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            bases = [ast.unparse(b).split("[")[0].rsplit(".", 1)[-1] for b in node.bases]
            attrs = {
                target.id
                for stmt in node.body
                if isinstance(stmt, ast.Assign)
                and not (isinstance(stmt.value, ast.Constant) and stmt.value.value is False)
                for target in stmt.targets
                if isinstance(target, ast.Name)
            }
            classes[node.name] = (bases, attrs)
    return classes


def test_translated_entities_use_has_entity_name():
    """A translation_key only names the entity with has_entity_name=True.

    The WebSocket status/latency sensors set a translation_key but not the flag, so HA
    showed only the device name ("Evon Smart Home") for both.
    """
    classes = _entity_classes()

    def has_flag(name: str) -> bool:
        bases, attrs = classes.get(name, ([], set()))
        return "_attr_has_entity_name" in attrs or any(has_flag(base) for base in bases)

    offenders = [
        name for name, (_, attrs) in classes.items() if "_attr_translation_key" in attrs and not has_flag(name)
    ]
    assert not offenders, f"translation_key without has_entity_name: {offenders}"


def test_smart_meter_and_air_quality_sensors_are_translated():
    """The 13 smart-meter/air-quality sensors used to carry English names (I18N-1)."""
    keys = {key for _, key in _entity_translation_keys("sensor")}
    assert {
        "power",
        "energy",
        "energy_24h",
        "voltage_l1",
        "voltage_l2",
        "voltage_l3",
        "current_l1",
        "current_l2",
        "current_l3",
        "frequency",
        "feed_in_energy",
        "co2",
        "humidity",
    } <= keys


def test_snapshot_device_name_is_translated():
    """The doorbell snapshot device uses device.door_snapshots with {door} (I18N-2)."""
    calls = [
        node
        for node in ast.walk(_SOURCES["image.py"])
        if isinstance(node, ast.Call) and _call_name(node) == "DeviceInfo"
    ]
    assert calls
    for call in calls:
        assert _keyword(call, "name") is None
        assert _keyword(call, "translation_key").value == "door_snapshots"
        placeholders = _keyword(call, "translation_placeholders")
        assert [k.value for k in placeholders.keys] == ["door"]
    assert _PLACEHOLDER.findall(STRINGS["device"]["door_snapshots"]["name"]) == ["door"]
    assert _PLACEHOLDER.findall(STRINGS["entity"]["image"]["snapshot"]["name"]) == ["index"]
