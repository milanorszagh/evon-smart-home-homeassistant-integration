"""Unit tests for the base entity, against Home Assistant's real CoordinatorEntity."""

from __future__ import annotations

from unittest.mock import MagicMock

from homeassistant.helpers.typing import UNDEFINED

from tests.conftest import requires_ha_test_framework

pytestmark = requires_ha_test_framework


class TestBaseEntityLogic:
    """Tests for EvonEntity logic.

    No sys.modules patching: it had no effect once base_entity was imported, and
    deleting base_entity/const on teardown gave later imports a second EvonEntity
    class and _SNAPSHOT_UNSET sentinel (TQ-SETUP-10). The conftest stand-ins (or
    the real HA when installed) make the module importable.
    """

    def test_available_when_data_exists(self):
        """Test entity is available when coordinator has data."""
        from custom_components.evon.base_entity import EvonEntity

        coordinator = MagicMock()
        coordinator.last_update_success = True
        coordinator.data = {"lights": []}

        entry = MagicMock()
        entry.entry_id = "test_entry"

        entity = EvonEntity(coordinator, "light_1", "Test Light", "Living Room", entry)

        assert entity.available is True

    def test_unavailable_when_no_data(self):
        """Test entity is unavailable when coordinator has no data."""
        from custom_components.evon.base_entity import EvonEntity

        coordinator = MagicMock()
        coordinator.last_update_success = True
        coordinator.data = None

        entry = MagicMock()
        entry.entry_id = "test_entry"

        entity = EvonEntity(coordinator, "light_1", "Test Light", "", entry)

        assert entity.available is False

    def test_unavailable_when_update_failed(self):
        """Test entity is unavailable when last update failed."""
        from custom_components.evon.base_entity import EvonEntity

        coordinator = MagicMock()
        coordinator.last_update_success = False
        coordinator.data = {"lights": []}

        entry = MagicMock()
        entry.entry_id = "test_entry"

        entity = EvonEntity(coordinator, "light_1", "Test Light", "", entry)

        assert entity.available is False

    def test_unavailable_when_instance_missing_from_data(self):
        """MEDIA-10 / CTRL-10: an entity whose instance the coordinator does not
        report is unavailable instead of showing defaults (door closed, light off)."""
        from custom_components.evon.base_entity import EvonEntity

        coordinator = MagicMock()
        coordinator.last_update_success = True
        coordinator.data = {"lights": []}
        coordinator.get_entity_data.return_value = None

        entry = MagicMock()
        entry.entry_id = "test_entry"

        entity = EvonEntity(coordinator, "light_1", "Test Light", "", entry)
        entity._entity_type = "lights"

        assert entity.available is False
        coordinator.get_entity_data.return_value = {"id": "light_1"}
        assert entity.available is True

    def test_entity_without_entity_type_does_not_need_instance_data(self):
        """Hub-level entities (selects) read no per-instance data."""
        from custom_components.evon.base_entity import EvonEntity

        coordinator = MagicMock()
        coordinator.last_update_success = True
        coordinator.data = {"lights": []}
        coordinator.get_entity_data.return_value = None

        entry = MagicMock()
        entry.entry_id = "test_entry"

        entity = EvonEntity(coordinator, "home_state_x", "Home State", "", entry)

        assert entity.available is True

    def test_extra_state_attributes_basic(self):
        """Test basic extra state attributes."""
        from custom_components.evon.base_entity import EvonEntity

        coordinator = MagicMock()
        coordinator.last_update_success = True
        coordinator.data = {}
        # Remove _ws_connected attribute
        coordinator._ws_connected = MagicMock(side_effect=AttributeError)
        del coordinator._ws_connected

        entry = MagicMock()
        entry.entry_id = "test_entry"

        entity = EvonEntity(coordinator, "light_1", "Test Light", "", entry)
        attrs = entity.extra_state_attributes

        assert attrs["evon_id"] == "light_1"
        assert attrs["integration"] == "evon"
        assert "room" not in attrs

    def test_extra_state_attributes_with_room(self):
        """Test extra state attributes include room name."""
        from custom_components.evon.base_entity import EvonEntity

        coordinator = MagicMock()
        coordinator.last_update_success = True
        coordinator.data = {}
        del coordinator._ws_connected

        entry = MagicMock()
        entry.entry_id = "test_entry"

        entity = EvonEntity(coordinator, "blind_1", "Test Blind", "Living Room", entry)
        attrs = entity.extra_state_attributes

        assert attrs["room"] == "Living Room"

    def test_extra_state_attributes_with_websocket(self):
        """Test extra state attributes include websocket status."""
        from custom_components.evon.base_entity import EvonEntity

        coordinator = MagicMock()
        coordinator.last_update_success = True
        coordinator.data = {}
        coordinator.ws_connected = True

        entry = MagicMock()
        entry.entry_id = "test_entry"

        entity = EvonEntity(coordinator, "switch_1", "Test Switch", "", entry)
        attrs = entity.extra_state_attributes

        assert attrs["websocket_connected"] is True

    def test_build_device_info_basic(self):
        """Test building basic device info."""
        from custom_components.evon.base_entity import EvonEntity

        coordinator = MagicMock()
        coordinator.hub_device_id = "hub-device-registry-id"

        entry = MagicMock()
        entry.entry_id = "test_entry_123"

        entity = EvonEntity(coordinator, "climate_1", "Living Room Thermostat", "", entry)
        info = entity._build_device_info("Climate Control")

        assert info.identifiers == {("evon", "climate_1")}
        assert info.name == "Living Room Thermostat"
        assert info.manufacturer == "Evon"
        assert info.model == "Climate Control"
        # HA 2026.9 deprecates `via_device` (identifier tuple); the hub's registry id
        # is set on the coordinator by async_setup_entry and passed as `via_device_id`.
        # DeviceInfo is a dataclass in HA 2026.11+: read attributes, unset == UNDEFINED.
        assert info.via_device_id == "hub-device-registry-id"
        assert info.via_device is UNDEFINED
        assert info.suggested_area is UNDEFINED

    def test_build_device_info_omits_via_device_id_when_hub_unknown(self):
        """`via_device_id=None` would actively unlink the device; the key must be absent instead."""
        from custom_components.evon.base_entity import EvonEntity

        coordinator = MagicMock()
        coordinator.hub_device_id = None
        entry = MagicMock()
        entry.entry_id = "test_entry_123"

        info = EvonEntity(coordinator, "climate_1", "T", "", entry)._build_device_info("Climate Control")

        assert info.via_device_id is UNDEFINED
        assert info.via_device is UNDEFINED

    def test_build_device_info_with_room(self):
        """Test building device info with suggested area."""
        from custom_components.evon.base_entity import EvonEntity

        coordinator = MagicMock()

        entry = MagicMock()
        entry.entry_id = "test_entry_456"

        entity = EvonEntity(coordinator, "valve_1", "Bedroom Valve", "Bedroom", entry)
        info = entity._build_device_info("Climate Valve")

        assert info.suggested_area == "Bedroom"
        assert info.model == "Climate Valve"

    def test_has_entity_name_attribute(self):
        """Test that EvonEntity has _attr_has_entity_name set to True."""
        from custom_components.evon.base_entity import EvonEntity

        entity = EvonEntity(MagicMock(), "light_1", "Light", "", MagicMock())
        assert entity.has_entity_name is True

    def test_entity_stores_api(self):
        """Test that entity stores API reference."""
        from custom_components.evon.base_entity import EvonEntity

        coordinator = MagicMock()
        entry = MagicMock()
        mock_api = MagicMock()

        entity = EvonEntity(coordinator, "device_1", "Device", "", entry, api=mock_api)

        assert entity._api is mock_api

    def test_hub_link_omits_key_until_hub_registered(self):
        """hub_link() must omit via_device_id while the hub is unknown.

        An explicit via_device_id=None would unlink the device from the hub; an
        omitted key stays UNDEFINED in the DeviceInfo dataclass (HA 2026.11+).
        """
        from custom_components.evon.base_entity import hub_link

        coordinator = MagicMock()
        coordinator.hub_device_id = None
        assert hub_link(coordinator) == {}

        coordinator.hub_device_id = "hub123"
        assert hub_link(coordinator) == {"via_device_id": "hub123"}

    def test_build_device_info_links_hub_and_area(self):
        """_build_device_info passes via_device_id and suggested_area only when known."""
        from custom_components.evon.base_entity import EvonEntity

        coordinator = MagicMock()
        coordinator.hub_device_id = None
        entry = MagicMock()
        entity = EvonEntity(coordinator, "light_1", "Test Light", "", entry)

        info = entity._build_device_info("Dimmer")
        assert info.via_device_id is UNDEFINED
        assert info.suggested_area is UNDEFINED

        coordinator.hub_device_id = "hub123"
        entity._room_name = "Kitchen"
        info = entity._build_device_info("Dimmer")
        assert info.via_device_id == "hub123"
        assert info.suggested_area == "Kitchen"


class TestUnrecordedAttributes:
    """`websocket_connected` is added to every Evon entity's attributes. When the
    WebSocket flaps, recording it writes a new attribute row for every entity at
    once, so it is kept out of the recorder (SETUP-14). HA does not merge
    `_unrecorded_attributes` across the class hierarchy, so subclasses that add
    their own must keep the base set."""

    def test_websocket_connected_is_not_recorded(self):
        from custom_components.evon.light import EvonLight

        assert "websocket_connected" in EvonLight._Entity__combined_unrecorded_attributes

    def test_camera_keeps_base_and_own_unrecorded_attributes(self):
        from custom_components.evon.camera import EvonCamera

        combined = EvonCamera._Entity__combined_unrecorded_attributes
        assert {"websocket_connected", "image_last_updated", "recording_duration", "recording_frames"} <= combined
