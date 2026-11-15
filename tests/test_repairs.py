"""Tests for the Evon repair fix flows.

These pin the fact that the fix flow is reachable from repairs.py (HA discovers
fix flows only from <domain>/repairs.py) and maps the two fixable issue ids to
the confirm flow.
"""

from __future__ import annotations

import pytest

from custom_components.evon.const import (
    REPAIR_RELAY_MIGRATED,
    REPAIR_STALE_ENTITIES_CLEANED,
)
from custom_components.evon.repairs import (
    EvonStaleEntitiesRepairFlow,
    async_create_fix_flow,
)
from tests.conftest import requires_ha_test_framework


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "issue_id",
    [
        REPAIR_STALE_ENTITIES_CLEANED,
        REPAIR_RELAY_MIGRATED,
        f"{REPAIR_STALE_ENTITIES_CLEANED}_abc123",
        f"{REPAIR_RELAY_MIGRATED}_switch.foo",
    ],
)
async def test_create_fix_flow_returns_confirm_flow(issue_id):
    """Both fixable issue ids (and their per-entry suffixed forms) resolve to the flow."""
    flow = await async_create_fix_flow(None, issue_id, None)
    assert isinstance(flow, EvonStaleEntitiesRepairFlow)


@pytest.mark.asyncio
async def test_create_fix_flow_unknown_issue_raises():
    """An unknown issue id raises rather than returning a bogus flow."""
    with pytest.raises(ValueError, match="Unknown issue"):
        await async_create_fix_flow(None, "some_other_issue", None)


@requires_ha_test_framework
@pytest.mark.asyncio
@pytest.mark.parametrize("prefix", [REPAIR_STALE_ENTITIES_CLEANED, REPAIR_RELAY_MIGRATED])
async def test_fix_flow_end_to_end_deletes_issue(hass, hass_client, mock_config_entry_v2, mock_evon_api_class, prefix):
    """Clicking "Fix" shows the confirm step; submitting it resolves the issue (TQ-SETUP-12)."""
    from homeassistant.helpers import issue_registry as ir
    from homeassistant.setup import async_setup_component
    from pytest_homeassistant.components.repairs import process_repair_fix_flow, start_repair_fix_flow

    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    assert await async_setup_component(hass, "repairs", {})
    await hass.async_block_till_done()

    issue_id = f"{prefix}_{mock_config_entry_v2.entry_id}"
    ir.async_create_issue(
        hass,
        "evon",
        issue_id,
        config_entry_id=mock_config_entry_v2.entry_id,
        is_fixable=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key=prefix,
        translation_placeholders={"count": "1", "entities": "light.x"},
    )

    client = await hass_client()
    result = await start_repair_fix_flow(client, "evon", issue_id)
    assert result["type"] == "form"
    assert result["step_id"] == "confirm"

    result = await process_repair_fix_flow(client, result["flow_id"], json={})
    assert result["type"] == "create_entry"
    assert ir.async_get(hass).async_get_issue("evon", issue_id) is None


@requires_ha_test_framework
@pytest.mark.asyncio
async def test_remove_entry_deletes_its_legacy_issues_and_devices(hass, mock_config_entry_v2, mock_evon_api_class):
    """Issues created by versions before 1.25.0 carry no config_entry_id; async_remove_entry deletes them
    per entry (git history 09a4ddc/c91155d), leaving other entries' issues alone. HA removes the devices."""
    from homeassistant.helpers import device_registry as dr, issue_registry as ir

    from custom_components.evon.const import REPAIR_CONNECTION_FAILED, REPAIR_WEBSOCKET_DISCONNECTED

    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()
    entry_id = mock_config_entry_v2.entry_id
    assert dr.async_entries_for_config_entry(dr.async_get(hass), entry_id)

    prefixes = [
        REPAIR_CONNECTION_FAILED,
        REPAIR_WEBSOCKET_DISCONNECTED,
        REPAIR_STALE_ENTITIES_CLEANED,
        REPAIR_RELAY_MIGRATED,
    ]
    for prefix in prefixes:
        for owner in (entry_id, "other_entry"):
            ir.async_create_issue(
                hass,
                "evon",
                f"{prefix}_{owner}",
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key=prefix,
            )

    await hass.config_entries.async_remove(entry_id)
    await hass.async_block_till_done()

    issues = ir.async_get(hass)
    for prefix in prefixes:
        assert issues.async_get_issue("evon", f"{prefix}_{entry_id}") is None, prefix
        assert issues.async_get_issue("evon", f"{prefix}_other_entry") is not None, prefix
    assert dr.async_entries_for_config_entry(dr.async_get(hass), entry_id) == []
