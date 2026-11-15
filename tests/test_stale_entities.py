"""Tests for _async_cleanup_stale_entities in __init__.py."""

from __future__ import annotations

import pytest

from tests.conftest import requires_ha_test_framework


@requires_ha_test_framework
class TestStaleEntityCleanup:
    """Integration tests for stale entity cleanup."""

    @pytest.mark.asyncio
    async def test_stale_entity_removed(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test that entities not in API response are removed from the registry."""
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        # Manually add a stale entity to the entity registry that does NOT exist
        # in the coordinator data (simulating a device that was removed from Evon)
        from homeassistant.helpers import entity_registry as er

        ent_reg = er.async_get(hass)
        stale_entry = ent_reg.async_get_or_create(
            domain="light",
            platform="evon",
            unique_id="evon_light_STALE.Device1",
            config_entry=mock_config_entry_v2,
        )

        # Verify it was created
        assert ent_reg.async_get(stale_entry.entity_id) is not None

        # Re-run stale cleanup
        from custom_components.evon import _async_cleanup_stale_entities

        coordinator = hass.data["evon"][mock_config_entry_v2.entry_id]["coordinator"]
        await _async_cleanup_stale_entities(hass, mock_config_entry_v2, coordinator)

        # The stale entity should be removed
        assert ent_reg.async_get(stale_entry.entity_id) is None

    @pytest.mark.asyncio
    async def test_valid_entities_preserved(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test that entities present in API response are NOT removed."""
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        from homeassistant.helpers import entity_registry as er

        ent_reg = er.async_get(hass)

        # Count entities belonging to this config entry before cleanup
        entities_before = er.async_entries_for_config_entry(ent_reg, mock_config_entry_v2.entry_id)
        count_before = len(entities_before)

        # Run cleanup again — should not remove any valid entities
        from custom_components.evon import _async_cleanup_stale_entities

        coordinator = hass.data["evon"][mock_config_entry_v2.entry_id]["coordinator"]
        await _async_cleanup_stale_entities(hass, mock_config_entry_v2, coordinator)

        entities_after = er.async_entries_for_config_entry(ent_reg, mock_config_entry_v2.entry_id)
        assert len(entities_after) == count_before

    @pytest.mark.asyncio
    async def test_empty_coordinator_data_skips_cleanup(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test that cleanup is skipped when coordinator data is empty."""
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        from homeassistant.helpers import entity_registry as er

        ent_reg = er.async_get(hass)

        # Add a stale entity
        stale_entry = ent_reg.async_get_or_create(
            domain="light",
            platform="evon",
            unique_id="evon_light_STALE.Device2",
            config_entry=mock_config_entry_v2,
        )

        # Run cleanup with empty coordinator data — should NOT remove anything
        from custom_components.evon import _async_cleanup_stale_entities

        coordinator = hass.data["evon"][mock_config_entry_v2.entry_id]["coordinator"]
        original_data = coordinator.data
        coordinator.data = {}
        await _async_cleanup_stale_entities(hass, mock_config_entry_v2, coordinator)

        # The stale entity should still exist because cleanup was skipped
        assert ent_reg.async_get(stale_entry.entity_id) is not None

        # Restore
        coordinator.data = original_data

    @pytest.mark.asyncio
    async def test_none_coordinator_data_skips_cleanup(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test that cleanup is skipped when coordinator data is None."""
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        from homeassistant.helpers import entity_registry as er

        ent_reg = er.async_get(hass)

        stale_entry = ent_reg.async_get_or_create(
            domain="light",
            platform="evon",
            unique_id="evon_light_STALE.Device3",
            config_entry=mock_config_entry_v2,
        )

        from custom_components.evon import _async_cleanup_stale_entities

        coordinator = hass.data["evon"][mock_config_entry_v2.entry_id]["coordinator"]
        original_data = coordinator.data
        coordinator.data = None
        await _async_cleanup_stale_entities(hass, mock_config_entry_v2, coordinator)

        # Should still exist
        assert ent_reg.async_get(stale_entry.entity_id) is not None

        coordinator.data = original_data

    @pytest.mark.asyncio
    async def test_special_entities_not_removed(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test that special entities (home_state, season_mode, websocket) are never removed."""
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        from homeassistant.helpers import entity_registry as er

        ent_reg = er.async_get(hass)
        entry_id = mock_config_entry_v2.entry_id

        # Create special entities that should never be cleaned up
        special_entry = ent_reg.async_get_or_create(
            domain="select",
            platform="evon",
            unique_id=f"evon_home_state_{entry_id}",
            config_entry=mock_config_entry_v2,
        )

        from custom_components.evon import _async_cleanup_stale_entities

        coordinator = hass.data["evon"][entry_id]["coordinator"]
        await _async_cleanup_stale_entities(hass, mock_config_entry_v2, coordinator)

        # Special entity should be preserved
        assert ent_reg.async_get(special_entry.entity_id) is not None


@requires_ha_test_framework
class TestWsSensorUniqueIdMigration:
    """Tests for WS diagnostic sensor unique ID migration in async_setup_entry."""

    @pytest.mark.asyncio
    async def test_ws_sensor_unique_ids_migrated_on_setup(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test that WS diagnostic sensor unique IDs are migrated to new format on setup."""
        from homeassistant.helpers import entity_registry as er

        from custom_components.evon.const import DOMAIN

        mock_config_entry_v2.add_to_hass(hass)
        ent_reg = er.async_get(hass)
        entry_id = mock_config_entry_v2.entry_id

        # Pre-populate with OLD unique IDs (format: {entry_id}_websocket_status)
        ent_reg.async_get_or_create(
            domain="sensor",
            platform=DOMAIN,
            unique_id=f"{entry_id}_websocket_status",
            config_entry=mock_config_entry_v2,
        )
        ent_reg.async_get_or_create(
            domain="sensor",
            platform=DOMAIN,
            unique_id=f"{entry_id}_websocket_latency",
            config_entry=mock_config_entry_v2,
        )

        # Verify old IDs exist before setup
        assert ent_reg.async_get_entity_id("sensor", DOMAIN, f"{entry_id}_websocket_status") is not None
        assert ent_reg.async_get_entity_id("sensor", DOMAIN, f"{entry_id}_websocket_latency") is not None

        await hass.config_entries.async_setup(entry_id)
        await hass.async_block_till_done()

        # Old IDs should be gone, new IDs present (format: evon_websocket_status_{entry_id})
        assert ent_reg.async_get_entity_id("sensor", DOMAIN, f"{entry_id}_websocket_status") is None
        assert ent_reg.async_get_entity_id("sensor", DOMAIN, f"{entry_id}_websocket_latency") is None
        assert ent_reg.async_get_entity_id("sensor", DOMAIN, f"evon_websocket_status_{entry_id}") is not None
        assert ent_reg.async_get_entity_id("sensor", DOMAIN, f"evon_websocket_latency_{entry_id}") is not None


@requires_ha_test_framework
class TestStaleCleanupRepairs:
    """Relay migration and the repair issues created by the cleanup (TQ-SETUP-13, gap 9)."""

    @pytest.fixture
    async def loaded(self, hass, mock_config_entry_v2, mock_evon_api_class):
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()
        return mock_config_entry_v2

    @pytest.mark.asyncio
    async def test_relay_switch_migrated_to_light_with_repair_issue(self, hass, loaded):
        from homeassistant.helpers import entity_registry as er, issue_registry as ir

        from custom_components.evon import _async_cleanup_stale_entities

        ent_reg = er.async_get(hass)
        # v1.19 relay output on the switch platform; light_2 is now a light
        old = ent_reg.async_get_or_create("switch", "evon", "evon_switch_light_2", config_entry=loaded)

        coordinator = hass.data["evon"][loaded.entry_id]["coordinator"]
        await _async_cleanup_stale_entities(hass, loaded, coordinator)

        assert ent_reg.async_get(old.entity_id) is None
        issue = ir.async_get(hass).async_get_issue("evon", f"relay_migrated_to_light_{loaded.entry_id}")
        assert issue is not None
        assert issue.translation_placeholders["count"] == "1"
        assert old.entity_id in issue.translation_placeholders["entities"]
        # A migration is not a stale removal
        assert ir.async_get(hass).async_get_issue("evon", f"stale_entities_cleaned_{loaded.entry_id}") is None

    @pytest.mark.asyncio
    async def test_stale_removal_creates_issue_with_count(self, hass, loaded):
        from homeassistant.helpers import entity_registry as er, issue_registry as ir

        from custom_components.evon import _async_cleanup_stale_entities

        ent_reg = er.async_get(hass)
        for i in range(2):
            ent_reg.async_get_or_create("light", "evon", f"evon_light_Gone.Light{i}", config_entry=loaded)

        coordinator = hass.data["evon"][loaded.entry_id]["coordinator"]
        await _async_cleanup_stale_entities(hass, loaded, coordinator)

        issue = ir.async_get(hass).async_get_issue("evon", f"stale_entities_cleaned_{loaded.entry_id}")
        assert issue is not None
        assert issue.is_fixable
        assert issue.translation_placeholders["count"] == "2"

    @pytest.mark.asyncio
    async def test_setup_after_partial_poll_failure_keeps_missing_entities(
        self, hass, mock_config_entry_v2, mock_evon_api_class
    ):
        """An instance missing because its detail GET failed must not be deleted as stale."""
        from unittest.mock import PropertyMock, patch

        from homeassistant.helpers import entity_registry as er

        from custom_components.evon.coordinator import EvonDataUpdateCoordinator

        mock_config_entry_v2.add_to_hass(hass)
        ent_reg = er.async_get(hass)
        kept = ent_reg.async_get_or_create(
            "light", "evon", "evon_light_Missing.Light", config_entry=mock_config_entry_v2
        )

        with patch.object(
            EvonDataUpdateCoordinator, "last_poll_had_partial_failures", new_callable=PropertyMock, return_value=True
        ):
            await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
            await hass.async_block_till_done()

        assert ent_reg.async_get(kept.entity_id) is not None


@requires_ha_test_framework
class TestRemoveConfigEntryDevice:
    """SETUP-10: users may delete orphaned devices, never live ones."""

    @pytest.fixture
    async def loaded(self, hass, mock_config_entry_v2, mock_evon_api_class):
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()
        return mock_config_entry_v2

    @pytest.mark.asyncio
    async def test_orphaned_device_can_be_removed(self, hass, loaded):
        from homeassistant.helpers import device_registry as dr

        from custom_components.evon import async_remove_config_entry_device

        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=loaded.entry_id, identifiers={("evon", "Gone.Light1")}, name="Gone"
        )

        assert await async_remove_config_entry_device(hass, loaded, device) is True

    @pytest.mark.asyncio
    async def test_device_of_reported_instance_cannot_be_removed(self, hass, loaded):
        from homeassistant.helpers import device_registry as dr

        from custom_components.evon import async_remove_config_entry_device

        device = dr.async_get(hass).async_get_device_by_identifier(("evon", "light_1"), loaded.entry_id)
        assert device is not None

        assert await async_remove_config_entry_device(hass, loaded, device) is False

    @pytest.mark.asyncio
    async def test_hub_cannot_be_removed(self, hass, loaded):
        from homeassistant.helpers import device_registry as dr

        from custom_components.evon import async_remove_config_entry_device

        hub = dr.async_get(hass).async_get_device_by_identifier(("evon", loaded.entry_id), loaded.entry_id)
        assert hub is not None

        assert await async_remove_config_entry_device(hass, loaded, hub) is False

    @pytest.mark.asyncio
    async def test_device_with_live_entity_cannot_be_removed(self, hass, loaded):
        """Entry-scoped devices (home state select, season mode) have no instance ID but live entities."""
        from homeassistant.helpers import device_registry as dr

        from custom_components.evon import async_remove_config_entry_device

        device = dr.async_get(hass).async_get_device_by_identifier(
            ("evon", f"{loaded.entry_id}_home_state"), loaded.entry_id
        )
        assert device is not None

        assert await async_remove_config_entry_device(hass, loaded, device) is False

    @pytest.mark.asyncio
    async def test_refused_while_entry_not_loaded(self, hass, loaded):
        """Without coordinator data nothing can be judged orphaned."""
        from homeassistant.helpers import device_registry as dr

        from custom_components.evon import async_remove_config_entry_device

        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=loaded.entry_id, identifiers={("evon", "Gone.Light1")}, name="Gone"
        )
        await hass.config_entries.async_unload(loaded.entry_id)
        await hass.async_block_till_done()

        assert await async_remove_config_entry_device(hass, loaded, device) is False
