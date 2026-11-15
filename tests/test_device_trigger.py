"""Tests for Evon Smart Home device triggers."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from custom_components.evon.device_trigger import (
    TRIGGER_TYPE_BUTTON_DOUBLE,
    TRIGGER_TYPE_BUTTON_LONG,
    TRIGGER_TYPE_BUTTON_SINGLE,
    TRIGGER_TYPE_DOORBELL,
    TRIGGER_TYPES,
)
from tests.conftest import requires_ha_test_framework


class TestDeviceTriggerConstants:
    """Test device trigger constants."""

    def test_trigger_type_doorbell(self):
        """Test doorbell trigger type constant."""
        assert TRIGGER_TYPE_DOORBELL == "doorbell"

    def test_trigger_types_set(self):
        """Test trigger types set contains all trigger types."""
        assert "doorbell" in TRIGGER_TYPES
        assert TRIGGER_TYPE_BUTTON_SINGLE in TRIGGER_TYPES
        assert TRIGGER_TYPE_BUTTON_DOUBLE in TRIGGER_TYPES
        assert TRIGGER_TYPE_BUTTON_LONG in TRIGGER_TYPES
        assert len(TRIGGER_TYPES) == 4


class TestFindInstanceInData:
    """`_find_instance_in_data` must not read `DeviceEntry.config_entries`.

    HA 2026.10 deprecates the attribute (removal 2027.10); the lookup goes
    through the integration's own `hass.data[DOMAIN]` entries instead.
    """

    def _device(self, instance_id: str, config_entry_id: str = "entry_1"):
        from unittest.mock import MagicMock, PropertyMock

        device = MagicMock()
        device.identifiers = {("evon", instance_id)}
        device.config_entry_id = config_entry_id
        type(device).config_entries = PropertyMock(side_effect=AssertionError("deprecated attribute read"))
        return device

    def _hass(self, entity_type: str, instance_id: str):
        from unittest.mock import MagicMock

        coordinator = MagicMock()
        coordinator.data = {entity_type: [{"id": instance_id}]}
        hass = MagicMock()
        hass.data = {"evon": {"entry_1": {"coordinator": coordinator}}}
        return hass

    def test_finds_instance_without_reading_config_entries(self):
        from custom_components.evon.device_trigger import _find_instance_in_data

        hass = self._hass("button_events", "SC1_M01.Switch1")
        assert _find_instance_in_data(hass, self._device("SC1_M01.Switch1"), "button_events") == "SC1_M01.Switch1"

    def test_returns_none_when_instance_not_in_entity_type(self):
        from custom_components.evon.device_trigger import _find_instance_in_data

        hass = self._hass("intercoms", "Intercom1")
        assert _find_instance_in_data(hass, self._device("SC1_M01.Switch1"), "intercoms") is None

    def test_only_consults_the_devices_own_config_entry(self):
        """Two controllers can share an instance id; the lookup must use the device's entry (config_entry_id)."""
        from custom_components.evon.device_trigger import _find_instance_in_data

        hass = self._hass("button_events", "SC1_M01.Switch1")  # only entry_1 is loaded
        device_of_other_entry = self._device("SC1_M01.Switch1", config_entry_id="entry_2")
        assert _find_instance_in_data(hass, device_of_other_entry, "button_events") is None

    def test_returns_none_without_evon_identifier(self):
        from unittest.mock import MagicMock

        from custom_components.evon.device_trigger import _find_instance_in_data

        device = MagicMock()
        device.identifiers = {("other_domain", "SC1_M01.Switch1")}
        device.config_entry_id = "entry_1"
        assert _find_instance_in_data(self._hass("button_events", "SC1_M01.Switch1"), device, "button_events") is None

    def test_returns_none_without_config_entry_id(self):
        from custom_components.evon.device_trigger import _find_instance_in_data

        device = self._device("SC1_M01.Switch1", config_entry_id=None)
        assert _find_instance_in_data(self._hass("button_events", "SC1_M01.Switch1"), device, "button_events") is None

    def test_returns_none_when_entry_not_loaded(self):
        from custom_components.evon.device_trigger import _find_instance_in_data

        hass = self._hass("button_events", "SC1_M01.Switch1")
        hass.data["evon"]["entry_1"]["coordinator"].data = None
        assert _find_instance_in_data(hass, self._device("SC1_M01.Switch1"), "button_events") is None


class TestGetTriggersForDevice:
    """async_get_triggers assembles doorbell + button triggers from coordinator data."""

    @pytest.mark.asyncio
    async def test_intercom_and_button_device_gets_all_four_triggers(self):
        from unittest.mock import MagicMock, patch

        from custom_components.evon.device_trigger import async_get_triggers

        device = MagicMock()
        device.identifiers = {("evon", "Intercom1")}
        device.config_entry_id = "entry_1"
        coordinator = MagicMock()
        coordinator.data = {"intercoms": [{"id": "Intercom1"}], "button_events": [{"id": "Intercom1"}]}
        hass = MagicMock()
        hass.data = {"evon": {"entry_1": {"coordinator": coordinator}}}
        registry = MagicMock()
        registry.async_get = MagicMock(return_value=device)

        with patch("custom_components.evon.device_trigger.dr.async_get", return_value=registry):
            triggers = await async_get_triggers(hass, "device-123")

        assert [t["type"] for t in triggers] == [
            TRIGGER_TYPE_DOORBELL,
            TRIGGER_TYPE_BUTTON_SINGLE,
            TRIGGER_TYPE_BUTTON_DOUBLE,
            TRIGGER_TYPE_BUTTON_LONG,
        ]
        assert all(t["domain"] == "evon" and t["device_id"] == "device-123" for t in triggers)

    @pytest.mark.asyncio
    async def test_unknown_device_has_no_triggers(self):
        from unittest.mock import MagicMock, patch

        from custom_components.evon.device_trigger import async_get_triggers

        registry = MagicMock()
        registry.async_get = MagicMock(return_value=None)
        with patch("custom_components.evon.device_trigger.dr.async_get", return_value=registry):
            assert await async_get_triggers(MagicMock(), "missing") == []


@requires_ha_test_framework
class TestDeviceTriggerIntegration:
    """Integration tests for device triggers."""

    @pytest.mark.asyncio
    async def test_get_triggers_no_device(self, hass):
        """Test getting triggers for non-existent device."""
        from custom_components.evon.device_trigger import async_get_triggers

        triggers = await async_get_triggers(hass, "non_existent_device_id")
        assert triggers == []

    @pytest.mark.asyncio
    async def test_get_triggers_non_intercom_device(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test getting triggers for a non-intercom device returns empty list."""
        from homeassistant.helpers import device_registry as dr

        from custom_components.evon.device_trigger import async_get_triggers

        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        # Get a light device (not an intercom)
        device_registry = dr.async_get(hass)
        # HA 2026.10 forbids mapping-style access to `device_registry.devices`
        # from non-integration code; use the registry helper instead.
        devices = dr.async_entries_for_config_entry(device_registry, mock_config_entry_v2.entry_id)

        # Find the light device
        light_device = None
        for device in devices:
            for identifier in device.identifiers:
                if identifier[0] == "evon" and "light" in identifier[1]:
                    light_device = device
                    break

        if light_device:
            triggers = await async_get_triggers(hass, light_device.id)
            # Light devices shouldn't have doorbell triggers
            assert not any(t.get("type") == "doorbell" for t in triggers)

    @pytest.mark.asyncio
    async def test_get_trigger_capabilities(self, hass):
        """Test getting trigger capabilities returns empty dict."""
        from custom_components.evon.device_trigger import async_get_trigger_capabilities

        capabilities = await async_get_trigger_capabilities(hass, {})
        assert capabilities == {}

    @pytest.mark.asyncio
    async def test_attach_trigger_no_device(self, hass):
        """Test attaching trigger for non-existent device returns no-op."""
        from homeassistant.const import CONF_DEVICE_ID

        from custom_components.evon.device_trigger import async_attach_trigger

        config = {CONF_DEVICE_ID: "non_existent_device_id"}
        action = AsyncMock()
        trigger_info = {"trigger_id": "test"}

        unsubscribe = await async_attach_trigger(hass, config, action, trigger_info)

        # Should return a no-op function
        assert callable(unsubscribe)
        # Calling it should not raise
        unsubscribe()


@requires_ha_test_framework
class TestAttachTrigger:
    """async_attach_trigger through real automations (TQ-SETUP-8)."""

    @pytest.fixture
    async def loaded(self, hass, mock_config_entry_v2, mock_evon_api_class):
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()
        return mock_config_entry_v2

    @staticmethod
    async def _setup_automation(hass, device_id, trigger_type):
        from homeassistant.setup import async_setup_component
        from pytest_homeassistant.common import async_mock_service

        calls = async_mock_service(hass, "test", "automation")
        assert await async_setup_component(
            hass,
            "automation",
            {
                "automation": [
                    {
                        "trigger": {
                            "platform": "device",
                            "domain": "evon",
                            "device_id": device_id,
                            "type": trigger_type,
                        },
                        "action": {"service": "test.automation", "data": {"type": trigger_type}},
                    }
                ]
            },
        )
        await hass.async_block_till_done()
        return calls

    @staticmethod
    def _device_id(hass, entry, instance_id):
        from homeassistant.helpers import device_registry as dr

        device = dr.async_get(hass).async_get_device_by_identifier(("evon", instance_id), entry.entry_id)
        assert device is not None
        return device.id

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("trigger_type", "press_type"),
        [
            (TRIGGER_TYPE_BUTTON_SINGLE, "single_press"),
            (TRIGGER_TYPE_BUTTON_DOUBLE, "double_press"),
            (TRIGGER_TYPE_BUTTON_LONG, "long_press"),
        ],
    )
    async def test_button_trigger_fires_only_for_its_press_type(self, hass, loaded, trigger_type, press_type):
        calls = await self._setup_automation(hass, self._device_id(hass, loaded, "switch_1"), trigger_type)
        coordinator = hass.data["evon"][loaded.entry_id]["coordinator"]
        entity_data = {"name": "Hallway Button"}

        for other in {"single_press", "double_press", "long_press"} - {press_type}:
            coordinator._fire_button_event("switch_1", entity_data, other)
        await hass.async_block_till_done()
        assert calls == []

        coordinator._fire_button_event("switch_1", entity_data, press_type)
        await hass.async_block_till_done()
        assert len(calls) == 1
        assert calls[0].data["type"] == trigger_type

    @pytest.mark.asyncio
    async def test_button_trigger_ignores_other_buttons(self, hass, loaded):
        calls = await self._setup_automation(
            hass, self._device_id(hass, loaded, "switch_1"), TRIGGER_TYPE_BUTTON_SINGLE
        )
        coordinator = hass.data["evon"][loaded.entry_id]["coordinator"]

        coordinator._fire_button_event("other_button", {"name": "Other"}, "single_press")
        await hass.async_block_till_done()

        assert calls == []

    @pytest.mark.asyncio
    async def test_doorbell_trigger(self, hass, loaded):
        calls = await self._setup_automation(hass, self._device_id(hass, loaded, "intercom_1"), TRIGGER_TYPE_DOORBELL)

        # The coordinator fires this event when the intercom's DoorBellTriggered goes True
        hass.bus.async_fire("evon_doorbell", {"device_id": "other_intercom", "name": "Back Door"})
        await hass.async_block_till_done()
        assert calls == []

        hass.bus.async_fire("evon_doorbell", {"device_id": "intercom_1", "name": "Main Intercom"})
        await hass.async_block_till_done()
        assert len(calls) == 1
