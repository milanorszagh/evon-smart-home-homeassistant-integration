"""Tests for the WebSocket client."""

import asyncio
import json
import logging
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest

from custom_components.evon.api import EvonWsError, EvonWsNotConnectedError
from custom_components.evon.ws_client import (
    EvonWsClient,
)
from custom_components.evon.ws_control import (
    get_ws_control_mapping,
)
from custom_components.evon.ws_mappings import (
    build_subscription_list,
    get_entity_type,
    get_subscribe_properties,
    ws_to_coordinator_data,
)


class TestWsMappings:
    """Tests for ws_mappings module."""

    def test_class_to_type_lights(self):
        """Test light class mappings."""
        assert get_entity_type("SmartCOM.Light.LightDim") == "lights"
        assert get_entity_type("SmartCOM.Light.Light") == "lights"
        assert get_entity_type("Base.bLight") == "lights"

    def test_class_to_type_blinds(self):
        """Test blind class mappings."""
        assert get_entity_type("SmartCOM.Blind.Blind") == "blinds"
        assert get_entity_type("Base.bBlind") == "blinds"

    def test_class_to_type_climates(self):
        """Test climate class mappings."""
        assert get_entity_type("SmartCOM.Clima.ClimateControl") == "climates"
        assert get_entity_type("Heating.ClimateControlUniversal") == "climates"

    def test_class_to_type_home_states(self):
        """Test home state class mappings."""
        assert get_entity_type("System.HomeState") == "home_states"

    def test_class_to_type_bathroom_radiators(self):
        """Test bathroom radiator class mappings."""
        assert get_entity_type("Heating.BathroomRadiator") == "bathroom_radiators"

    def test_class_to_type_smart_meters(self):
        """Test smart meter class mappings."""
        assert get_entity_type("Energy.SmartMeter") == "smart_meters"

    def test_class_to_type_smart_meter_variations(self):
        """Test smart meter class variations (Modbus, 300, etc.)."""
        # SmartMeter has several hardware variants
        assert get_entity_type("Energy.SmartMeterModbus") == "smart_meters"
        assert get_entity_type("Energy.SmartMeter300") == "smart_meters"

    def test_class_to_type_air_quality(self):
        """Test air quality class mappings."""
        assert get_entity_type("System.Location.AirQuality") == "air_quality"

    def test_class_to_type_valves(self):
        """Test valve class mappings."""
        assert get_entity_type("SmartCOM.Clima.Valve") == "valves"

    def test_class_to_type_unknown(self):
        """Test unknown class returns None."""
        assert get_entity_type("Unknown.Class") is None
        assert get_entity_type("") is None

    def test_get_subscribe_properties_lights(self):
        """Test light subscribe properties."""
        props = get_subscribe_properties("lights")
        assert "IsOn" in props
        assert "ScaledBrightness" in props

    def test_get_subscribe_properties_blinds(self):
        """Test blind subscribe properties."""
        props = get_subscribe_properties("blinds")
        assert "Position" in props
        assert "Angle" in props

    def test_get_subscribe_properties_climates(self):
        """Test climate subscribe properties."""
        props = get_subscribe_properties("climates")
        assert "SetTemperature" in props
        assert "ActualTemperature" in props
        assert "ModeSaved" in props

    def test_get_subscribe_properties_unknown(self):
        """Test unknown entity type returns empty list."""
        assert get_subscribe_properties("unknown") == []

    def test_ws_to_coordinator_data_lights(self):
        """Test light property conversion."""
        ws_props = {"IsOn": True, "ScaledBrightness": 75}
        coord = ws_to_coordinator_data("lights", ws_props)
        assert coord == {"is_on": True, "brightness": 75}

    def test_ws_to_coordinator_data_blinds(self):
        """Test blind property conversion."""
        ws_props = {"Position": 50, "Angle": 30}
        coord = ws_to_coordinator_data("blinds", ws_props)
        assert coord == {"position": 50, "angle": 30}

    def test_ws_to_coordinator_data_climates(self):
        """Test climate property conversion."""
        ws_props = {"SetTemperature": 22.5, "ActualTemperature": 21.0, "ModeSaved": 4}
        coord = ws_to_coordinator_data("climates", ws_props)
        assert coord == {"target_temperature": 22.5, "current_temperature": 21.0, "mode_saved": 4}

    def test_ws_to_coordinator_data_home_states(self):
        """Test home state property conversion."""
        ws_props = {"Active": True}
        coord = ws_to_coordinator_data("home_states", ws_props)
        assert coord == {"active": True}

    def test_ws_to_coordinator_data_bathroom_radiators(self):
        """Test bathroom radiator property conversion."""
        ws_props = {"Output": True, "NextSwitchPoint": 1800}
        coord = ws_to_coordinator_data("bathroom_radiators", ws_props)
        assert coord == {"is_on": True, "time_remaining": 1800}

    def test_ws_to_coordinator_data_smart_meters(self):
        """Test smart meter property conversion."""
        ws_props = {
            "IL1": 5.2,
            "IL2": 4.8,
            "IL3": 5.0,
            "UL1N": 230.5,
            "UL2N": 231.0,
            "UL3N": 229.8,
            "Frequency": 50.02,
            "P1": 1200.0,
            "P2": 1100.0,
            "P3": 1150.0,
        }
        coord = ws_to_coordinator_data("smart_meters", ws_props)
        assert coord["current_l1"] == 5.2
        assert coord["current_l2"] == 4.8
        assert coord["current_l3"] == 5.0
        assert coord["voltage_l1"] == 230.5
        assert coord["voltage_l2"] == 231.0
        assert coord["voltage_l3"] == 229.8
        assert coord["frequency"] == 50.02
        assert coord["power_l1"] == 1200.0
        assert coord["power_l2"] == 1100.0
        assert coord["power_l3"] == 1150.0
        # Total power computed from P1+P2+P3
        assert coord["power"] == 3450.0

    def test_ws_to_coordinator_data_smart_meters_partial_power(self):
        """Test smart meter power computation with existing data."""
        # Simulate update with only P1 changed, using existing data for P2/P3
        ws_props = {"P1": 1500.0}
        existing_data = {"power_l1": 1200.0, "power_l2": 1100.0, "power_l3": 1150.0}
        coord = ws_to_coordinator_data("smart_meters", ws_props, existing_data)
        assert coord["power_l1"] == 1500.0
        # Total power uses new P1 + existing P2 + existing P3
        assert coord["power"] == 1500.0 + 1100.0 + 1150.0

    def test_ws_to_coordinator_data_air_quality(self):
        """Test air quality property conversion."""
        ws_props = {"Humidity": 45.5, "ActualTemperature": 22.3, "CO2Value": 650}
        coord = ws_to_coordinator_data("air_quality", ws_props)
        assert coord == {"humidity": 45.5, "temperature": 22.3, "co2": 650}

    def test_ws_to_coordinator_data_valves(self):
        """Test valve property conversion."""
        ws_props = {"ActValue": True}
        coord = ws_to_coordinator_data("valves", ws_props)
        assert coord == {"is_open": True}

    def test_ws_to_coordinator_data_unknown_property(self):
        """Test unknown property is ignored."""
        ws_props = {"IsOn": True, "UnknownProp": "value"}
        coord = ws_to_coordinator_data("lights", ws_props)
        assert coord == {"is_on": True}

    def test_build_subscription_list(self):
        """Test building subscription list from instances."""
        instances = [
            {"ID": "Light1", "ClassName": "SmartCOM.Light.LightDim", "Name": "Named"},
            {"ID": "Blind1", "ClassName": "SmartCOM.Blind.Blind", "Name": "Named"},
            {"ID": "Climate1", "ClassName": "SmartCOM.Clima.ClimateControl", "Name": "Named"},
            {"ID": "Unknown1", "ClassName": "Unknown.Class", "Name": "Named"},
        ]
        subs = build_subscription_list(instances)

        assert len(subs) == 3  # Unknown class should be excluded
        assert subs[0]["Instanceid"] == "Light1"
        assert "IsOn" in subs[0]["Properties"]
        assert subs[1]["Instanceid"] == "Blind1"
        assert "Position" in subs[1]["Properties"]
        assert subs[2]["Instanceid"] == "Climate1"
        assert "SetTemperature" in subs[2]["Properties"]

    def test_build_subscription_list_empty(self):
        """Test building subscription list with no instances."""
        assert build_subscription_list([]) == []

    def test_build_subscription_list_missing_fields(self):
        """Test building subscription list with missing fields."""
        instances = [
            {"ID": "Light1"},  # Missing ClassName
            {"ClassName": "SmartCOM.Light.LightDim"},  # Missing ID
            {"ID": "", "ClassName": "SmartCOM.Light.LightDim"},  # Empty ID
        ]
        subs = build_subscription_list(instances)
        assert len(subs) == 0


class TestWsClientValuesChanged:
    """Tests for WebSocket client ValuesChanged handling."""

    def test_handle_values_changed_groups_by_instance(self):
        """Test that ValuesChanged events are grouped by instance ID."""
        callback_calls = []

        def callback(instance_id, properties):
            callback_calls.append((instance_id, properties))

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
            on_values_changed=callback,
        )

        # Simulate a ValuesChanged event
        args = [
            {
                "table": {
                    "Light1.IsOn": {"value": {"Value": True}},
                    "Light1.ScaledBrightness": {"value": {"Value": 75}},
                    "Blind1.Position": {"value": {"Value": 50}},
                }
            }
        ]
        client._handle_values_changed(args)

        assert len(callback_calls) == 2
        # Find the calls by instance
        light_call = next((c for c in callback_calls if c[0] == "Light1"), None)
        blind_call = next((c for c in callback_calls if c[0] == "Blind1"), None)

        assert light_call is not None
        assert light_call[1] == {"IsOn": True, "ScaledBrightness": 75}

        assert blind_call is not None
        assert blind_call[1] == {"Position": 50}

    def test_handle_values_changed_empty_table(self):
        """Test handling empty table."""
        callback = MagicMock()
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
            on_values_changed=callback,
        )

        client._handle_values_changed([{"table": {}}])
        callback.assert_not_called()

    def test_handle_values_changed_no_callback(self):
        """Test handling without callback configured."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
            on_values_changed=None,
        )

        # Should not raise
        client._handle_values_changed([{"table": {"Light1.IsOn": {"value": {"Value": True}}}}])

    def test_handle_values_changed_dotted_instance_id(self):
        """Test handling instance IDs with dots."""
        callback_calls = []

        def callback(instance_id, properties):
            callback_calls.append((instance_id, properties))

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
            on_values_changed=callback,
        )

        # Instance ID with dots: "Floor1.Room2.Light3"
        args = [
            {
                "table": {
                    "Floor1.Room2.Light3.IsOn": {"value": {"Value": True}},
                }
            }
        ]
        client._handle_values_changed(args)

        assert len(callback_calls) == 1
        assert callback_calls[0][0] == "Floor1.Room2.Light3"
        assert callback_calls[0][1] == {"IsOn": True}


class TestWsClientMessageHandling:
    """Tests for WebSocket client message handling."""

    async def test_handle_message_callback(self):
        """Test handling Callback message type."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
        )

        # Set up a pending request
        future = asyncio.get_event_loop().create_future()
        client._pending_requests[1] = future

        # Simulate Callback message
        message = json.dumps(["Callback", {"sequenceId": 1, "args": ["result_value"]}])
        client._handle_message(message)

        assert future.done()
        assert future.result() == "result_value"
        assert 1 not in client._pending_requests

    def test_handle_message_event_values_changed(self):
        """Test handling Event message with ValuesChanged."""
        callback = MagicMock()
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
            on_values_changed=callback,
        )

        message = json.dumps(
            ["Event", {"methodName": "ValuesChanged", "args": [{"table": {"Light1.IsOn": {"value": {"Value": True}}}}]}]
        )
        client._handle_message(message)

        callback.assert_called_once()

    def test_handle_message_connected(self):
        """Test handling Connected message type."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
        )

        message = json.dumps(["Connected", {}, {}])
        # Should not raise
        client._handle_message(message)

    def test_handle_message_invalid_json(self):
        """Test handling invalid JSON."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
        )

        # Should not raise, just log error
        client._handle_message("not valid json")


class TestWsClientProperties:
    """Tests for WebSocket client properties and initialization."""

    def test_host_conversion_http(self):
        """Test HTTP to WS conversion."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
        )
        assert client._ws_host == "ws://192.168.1.100"

    def test_host_conversion_https(self):
        """Test HTTPS to WSS conversion."""
        client = EvonWsClient(
            host="https://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
        )
        assert client._ws_host == "wss://192.168.1.100"

    def test_host_trailing_slash_removed(self):
        """Test trailing slash is removed from host."""
        client = EvonWsClient(
            host="http://192.168.1.100/",
            username="test",
            password="test",
            session=MagicMock(),
        )
        assert client._host == "http://192.168.1.100"

    def test_is_connected_false_initially(self):
        """Test is_connected is False initially."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
        )
        assert client.is_connected is False

    async def test_subscribe_instances_stores_subscriptions(self):
        """Test that subscriptions are stored for reconnection."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
        )

        subscriptions = [
            {"Instanceid": "Light1", "Properties": ["IsOn"]},
        ]

        # Not connected, so subscribe just stores them
        await client.subscribe_instances(subscriptions)

        assert client._subscriptions == subscriptions

    def test_remote_connection_initialization(self):
        """Test remote WebSocket client initialization."""
        client = EvonWsClient(
            host="",  # Empty for remote connections
            username="test@example.com",
            password="testpass",
            session=MagicMock(),
            is_remote=True,
            engine_id="ABC123",
        )

        # Remote connections use the remote host
        assert client._host == "https://my.evon-smarthome.com"
        assert client._ws_host == "wss://my.evon-smarthome.com/"
        assert client._is_remote is True
        assert client._engine_id == "ABC123"

    def test_local_connection_initialization(self):
        """Test local WebSocket client initialization (default)."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
            session=MagicMock(),
        )

        # Local connections derive from host
        assert client._host == "http://192.168.1.100"
        assert client._ws_host == "ws://192.168.1.100"
        assert client._is_remote is False
        assert client._engine_id is None


class TestWsClientSubscriptionResilience:
    """Regression tests for subscription/resubscription resilience (RV-L3/L4)."""

    def _make_client(self):
        return EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
        )

    async def test_unsubscribe_while_disconnected_prunes_stored_subs(self):
        """Unsubscribe issued while offline must still drop the stored subscription.

        Regression: the not-connected early return happened before pruning
        self._subscriptions, so the instance was silently re-subscribed on the
        next reconnect.
        """
        client = self._make_client()
        client._subscriptions = [
            {"Instanceid": "Light1", "Properties": ["IsOn"]},
            {"Instanceid": "Light2", "Properties": ["IsOn"]},
        ]
        assert client.is_connected is False

        await client.unsubscribe_instances(["Light1"])

        ids = [s["Instanceid"] for s in client._subscriptions]
        assert "Light1" not in ids
        assert "Light2" in ids

    async def test_do_subscribe_returns_success_bool(self):
        """_do_subscribe reports success/failure so callers can react."""
        client = self._make_client()

        client._send_request = AsyncMock(return_value=None)
        assert await client._do_subscribe([{"Instanceid": "L", "Properties": []}]) is True

        client._send_request = AsyncMock(side_effect=Exception("timeout"))
        assert await client._do_subscribe([{"Instanceid": "L", "Properties": []}]) is False

    async def test_values_before_the_subscribe_reply_are_initial_values(self):
        """RegisterValuesChanged(getInitialValues=True): the controller pushes the current
        values before it answers (journal 2026-11-15 03:50:21); those are marked (COORD-2)."""
        seen = []
        client = self._make_client()
        client._on_values_changed = lambda iid, props: seen.append((iid, client.receiving_initial_values))
        table = {"table": {"SC1_M01.Input1.IsOn": {"value": {"Value": False}}}}

        async def reply_after_snapshot(*_args, **_kwargs):
            client._handle_values_changed([table])

        client._send_request = AsyncMock(side_effect=reply_after_snapshot)
        assert client.receiving_initial_values is False
        await client._do_subscribe([{"Instanceid": "SC1_M01.Input1", "Properties": ["IsOn"]}])
        client._handle_values_changed([table])

        assert seen == [("SC1_M01.Input1", True), ("SC1_M01.Input1", False)]

    async def test_failed_subscribe_clears_the_initial_values_flag(self):
        client = self._make_client()
        client._send_request = AsyncMock(side_effect=Exception("timeout"))

        await client._do_subscribe([{"Instanceid": "L", "Properties": []}])

        assert client.receiving_initial_values is False

    async def test_resubscribe_retries_after_failure(self):
        """A failed resubscribe is retried rather than leaving the client deaf."""
        client = self._make_client()
        client._subscriptions = [{"Instanceid": "Light1", "Properties": ["IsOn"]}]

        results = [False, True]
        calls = []

        async def fake_do_subscribe(subs):
            calls.append(subs)
            return results[len(calls) - 1]

        client._do_subscribe = fake_do_subscribe

        with patch("asyncio.sleep", new=AsyncMock()):
            await client._resubscribe()

        assert len(calls) == 2  # retried once after the first failure


class TestWsClientNonTextFrameLogging:
    """Non-TEXT frames (CLOSE=int, ERROR=exception) must not raise inside the
    log call and mask the real close reason (RV-L5)."""

    def _make_client(self):
        return EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
        )

    async def test_wait_for_connected_close_frame_logs_clean_reason(self, caplog):
        client = self._make_client()
        close_msg = MagicMock()
        close_msg.type = aiohttp.WSMsgType.CLOSE
        close_msg.data = 1006  # close code — an int, not sliceable
        ws = MagicMock()
        ws.closed = False
        ws.receive = AsyncMock(return_value=close_msg)
        client._ws = ws
        client.disconnect = AsyncMock()

        with caplog.at_level(logging.ERROR):
            await client._wait_for_connected()

        assert "closed before Connected" in caplog.text
        assert "Error waiting for Connected message" not in caplog.text

    async def test_handle_messages_close_frame_no_typeerror(self, caplog):
        client = self._make_client()
        close_msg = MagicMock()
        close_msg.type = aiohttp.WSMsgType.CLOSED
        close_msg.data = 1000  # close code — an int, not len()-able
        ws = MagicMock()
        ws.closed = False
        ws.receive = AsyncMock(return_value=close_msg)
        client._ws = ws
        client.disconnect = AsyncMock()

        with caplog.at_level(logging.ERROR):
            await client._handle_messages()

        assert "Unexpected error handling WebSocket message" not in caplog.text
        client.disconnect.assert_awaited()

    @pytest.mark.parametrize(
        "frame_type",
        [aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSING],
    )
    async def test_handle_messages_close_type_frames_disconnect(self, frame_type):
        """Server-initiated CLOSE/CLOSING frames must trigger a disconnect.

        aiohttp's autoclose path hands CLOSE to the caller; without a
        disconnect, pending requests hang until their own timeouts and the
        status sensor never observes the drop (#11).
        """
        client = self._make_client()
        close_msg = MagicMock()
        close_msg.type = frame_type
        close_msg.data = 1000  # close code
        ws = MagicMock()
        ws.closed = False
        ws.receive = AsyncMock(return_value=close_msg)
        client._ws = ws
        client.disconnect = AsyncMock()

        await client._handle_messages()

        client.disconnect.assert_awaited()


class TestWsClientSetValue:
    """Tests for WebSocket client set_value method."""

    @pytest.mark.asyncio
    async def test_set_value_not_connected(self):
        """Test set_value returns False when not connected."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
        )

        result = await client.set_value("Light1", "IsOn", True)
        assert result is False

    @pytest.mark.asyncio
    async def test_set_value_success(self):
        """Test set_value returns True on success."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
        )
        # Mock connected state
        client._connected = True
        client._ws = MagicMock()
        client._ws.closed = False
        client._ws.send_str = AsyncMock()

        # Mock the response
        async def mock_send_request(method, args, request_timeout=10.0):
            return None

        client._send_request = AsyncMock(return_value=None)

        result = await client.set_value("Light1", "IsOn", True)
        assert result is True
        client._send_request.assert_called_once_with(
            "SetValue",
            ["Light1.IsOn", True],
        )

    @pytest.mark.asyncio
    async def test_set_value_failure(self):
        """Test set_value returns False on exception."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
        )
        client._connected = True
        client._ws = MagicMock()
        client._ws.closed = False
        client._send_request = AsyncMock(side_effect=Exception("timeout"))

        result = await client.set_value("Light1", "IsOn", True)
        assert result is False


class TestWsClientCallMethod:
    """Tests for WebSocket client call_method method."""

    @pytest.mark.asyncio
    async def test_call_method_not_connected(self):
        """Test call_method returns False when not connected."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
        )

        result = await client.call_method("Blind1", "Open")
        assert result is False

    @pytest.mark.asyncio
    async def test_call_method_success(self):
        """Test call_method returns True on success.

        Uses the Evon web app format: [instanceId.methodName, params]
        """
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
        )
        client._connected = True
        client._ws = MagicMock()
        client._ws.closed = False
        client._send_request = AsyncMock(return_value=None)

        result = await client.call_method("Blind1", "Open", [])
        assert result is True
        # Format: [instanceId.methodName, params]
        client._send_request.assert_called_once_with(
            "CallMethod",
            ["Blind1.Open", []],
        )

    @pytest.mark.asyncio
    async def test_call_method_with_params(self):
        """Test call_method with parameters.

        Uses the Evon web app format: [instanceId.methodName, params]
        """
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
        )
        client._connected = True
        client._ws = MagicMock()
        client._ws.closed = False
        client._send_request = AsyncMock(return_value=None)

        result = await client.call_method("Climate1", "WriteCurrentSetTemperature", [22.5])
        assert result is True
        # Format: [instanceId.methodName, params]
        client._send_request.assert_called_once_with(
            "CallMethod",
            ["Climate1.WriteCurrentSetTemperature", [22.5]],
        )

    @pytest.mark.asyncio
    async def test_call_method_failure(self):
        """Test call_method returns False on exception."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
        )
        client._connected = True
        client._ws = MagicMock()
        client._ws.closed = False
        client._send_request = AsyncMock(side_effect=Exception("timeout"))

        result = await client.call_method("Blind1", "Open")
        assert result is False


class TestWsControlMappings:
    """Tests for ws_control module."""

    def test_light_mappings_turn_on_uses_ws(self):
        """Test light turn on uses WebSocket CallMethod SwitchOn."""
        # Use SwitchOn for explicit on - Switch([bool]) is inconsistent on some devices
        mapping = get_ws_control_mapping("SmartCOM.Light.LightDim", "SwitchOn")
        assert mapping is not None
        assert mapping.method_name == "SwitchOn"
        assert mapping.get_value(None) is None  # No params needed

    def test_light_mappings_turn_off_uses_ws(self):
        """Test light turn off uses WebSocket CallMethod SwitchOff."""
        # Use SwitchOff for explicit off - Switch([bool]) is inconsistent on some devices
        mapping = get_ws_control_mapping("SmartCOM.Light.Light", "SwitchOff")
        assert mapping is not None
        assert mapping.method_name == "SwitchOff"
        assert mapping.get_value(None) is None  # No params needed

    def test_light_mappings_brightness(self):
        """Test light brightness mapping uses WebSocket CallMethod BrightnessSetScaled."""
        mapping = get_ws_control_mapping("SmartCOM.Light.LightDim", "BrightnessSetScaled")
        assert mapping is not None
        assert mapping.method_name == "BrightnessSetScaled"
        assert mapping.get_value([75]) == [75, 0]  # [brightness, transition_time]

    def test_blind_mappings_open_close_stop(self):
        """Test blind Open/Close/Stop use WebSocket CallMethod.

        Discovered: WebSocket CallMethod works with format [instanceId.method, params].
        """
        mapping = get_ws_control_mapping("SmartCOM.Blind.Blind", "Open")
        assert mapping is not None
        assert mapping.method_name == "Open"

        mapping = get_ws_control_mapping("SmartCOM.Blind.Blind", "Close")
        assert mapping is not None
        assert mapping.method_name == "Close"

        mapping = get_ws_control_mapping("SmartCOM.Blind.Blind", "Stop")
        assert mapping is not None
        assert mapping.method_name == "Stop"

    def test_blind_position_uses_http(self):
        """Test blind position control uses HTTP fallback.

        SetPosition uses HTTP because MoveToPosition needs both angle+position.
        """
        assert get_ws_control_mapping("SmartCOM.Blind.Blind", "SetPosition") is None
        assert get_ws_control_mapping("SmartCOM.Blind.Blind", "SetAngle") is None

    def test_climate_mappings_preset_methods(self):
        """Test climate preset mappings use CallMethod with fire-and-forget.

        Presets use CallMethod instead of SetValue because SetValue only updates UI:
        - WriteDayMode -> comfort
        - WriteNightMode -> eco
        - WriteFreezeMode -> away
        """
        # Test comfort preset (WriteDayMode)
        mapping = get_ws_control_mapping("SmartCOM.Clima.ClimateControl", "WriteDayMode")
        assert mapping is not None
        assert mapping.property_name is None  # Uses CallMethod, not SetValue
        assert mapping.method_name == "WriteDayMode"
        assert mapping.fire_and_forget is True  # No MethodReturn response

        # Test eco preset (WriteNightMode)
        mapping = get_ws_control_mapping("SmartCOM.Clima.ClimateControl", "WriteNightMode")
        assert mapping is not None
        assert mapping.method_name == "WriteNightMode"
        assert mapping.fire_and_forget is True

        # Test away preset (WriteFreezeMode)
        mapping = get_ws_control_mapping("SmartCOM.Clima.ClimateControl", "WriteFreezeMode")
        assert mapping is not None
        assert mapping.method_name == "WriteFreezeMode"
        assert mapping.fire_and_forget is True

    def test_climate_mappings_temperature(self):
        """Test climate temperature mapping uses CallMethod."""
        mapping = get_ws_control_mapping("SmartCOM.Clima.ClimateControl", "WriteCurrentSetTemperature")
        assert mapping is not None
        # Must use CallMethod, not SetValue - SetValue only updates UI!
        assert mapping.property_name is None
        assert mapping.method_name == "WriteCurrentSetTemperature"
        assert mapping.get_value([22.5]) == [22.5]

    def test_climate_universal_mappings(self):
        """Test Heating.ClimateControlUniversal uses same mappings."""
        # Test that ClimateControlUniversal has same mappings as ClimateControl
        mapping = get_ws_control_mapping("Heating.ClimateControlUniversal", "WriteDayMode")
        assert mapping is not None
        assert mapping.method_name == "WriteDayMode"
        assert mapping.fire_and_forget is True

        mapping = get_ws_control_mapping("Heating.ClimateControlUniversal", "WriteCurrentSetTemperature")
        assert mapping is not None
        assert mapping.method_name == "WriteCurrentSetTemperature"

    def test_switch_mappings_removed(self):
        """Test Base.bSwitch removed as dead code — no real devices use it."""
        assert get_ws_control_mapping("Base.bSwitch", "SwitchOn") is None
        assert get_ws_control_mapping("Base.bSwitch", "SwitchOff") is None

    def test_physical_button_no_control_mapping(self):
        """Test physical buttons (SmartCOM.Switch) have no control mapping."""
        mapping = get_ws_control_mapping("SmartCOM.Switch", "SwitchOn")
        assert mapping is None

    def test_home_state_mappings_activate(self):
        """Test home state activate mapping."""
        mapping = get_ws_control_mapping("System.HomeState", "Activate")
        assert mapping is not None
        assert mapping.property_name is None
        assert mapping.method_name == "Activate"

    def test_bathroom_radiator_mappings_switch(self):
        """Test bathroom radiator switch (toggle) mapping."""
        mapping = get_ws_control_mapping("Heating.BathroomRadiator", "Switch")
        assert mapping is not None
        assert mapping.property_name is None
        assert mapping.method_name == "Switch"

    def test_bathroom_radiator_mappings_switch_one_time(self):
        """Test bathroom radiator SwitchOneTime (explicit turn on) mapping.

        Verified working January 2025 - turns on for configured duration.
        """
        mapping = get_ws_control_mapping("Heating.BathroomRadiator", "SwitchOneTime")
        assert mapping is not None
        assert mapping.property_name is None
        assert mapping.method_name == "SwitchOneTime"

    def test_scene_mappings_execute(self):
        """Test scene execute mapping."""
        mapping = get_ws_control_mapping("System.SceneApp", "Execute")
        assert mapping is not None
        assert mapping.property_name is None
        assert mapping.method_name == "Execute"

    def test_unknown_class_returns_none(self):
        """Test unknown class returns None."""
        assert get_ws_control_mapping("Unknown.Class", "AmznTurnOn") is None

    def test_unknown_method_returns_none(self):
        """Test unknown method returns None."""
        assert get_ws_control_mapping("SmartCOM.Light.Light", "UnknownMethod") is None

    def test_base_blight_mappings_on_uses_ws(self):
        """Test Base.bLight on/off uses WebSocket CallMethod SwitchOn."""
        mapping = get_ws_control_mapping("Base.bLight", "SwitchOn")
        assert mapping is not None
        assert mapping.method_name == "SwitchOn"
        assert mapping.get_value(None) is None  # No params needed

    def test_base_blight_mappings_brightness(self):
        """Test Base.bLight brightness uses WebSocket CallMethod BrightnessSetScaled."""
        mapping = get_ws_control_mapping("Base.bLight", "BrightnessSetScaled")
        assert mapping is not None
        assert mapping.method_name == "BrightnessSetScaled"

    def test_base_bblind_open_close_uses_ws(self):
        """Test Base.bBlind Open/Close/Stop use WebSocket."""
        mapping = get_ws_control_mapping("Base.bBlind", "Open")
        assert mapping is not None
        assert mapping.method_name == "Open"
        # Position still uses HTTP
        assert get_ws_control_mapping("Base.bBlind", "SetPosition") is None

    def test_base_ehblind_open_close_uses_ws(self):
        """Test Base.ehBlind Open/Close/Stop use WebSocket."""
        mapping = get_ws_control_mapping("Base.ehBlind", "Close")
        assert mapping is not None
        assert mapping.method_name == "Close"
        # Position still uses HTTP
        assert get_ws_control_mapping("Base.ehBlind", "SetPosition") is None

    def test_base_bswitch_removed(self):
        """Test Base.bSwitch removed as dead code — no real devices use it."""
        assert get_ws_control_mapping("Base.bSwitch", "SwitchOn") is None
        assert get_ws_control_mapping("Base.bSwitch", "SwitchOff") is None


class TestWebSocketControlFindings:
    """Document WebSocket control findings and traps discovered during testing.

    These tests serve as documentation of what works and what doesn't when
    controlling Evon devices via WebSocket. They are based on real-world
    testing in January 2025.

    KEY FINDINGS:
    1. The Evon webapp uses CallMethod (not SetValue) for device control
    2. CallMethod format MUST be [instanceId.methodName, params] - the method
       is appended to the instance ID with a dot
    3. Light control uses SwitchOn/SwitchOff (explicit) and BrightnessSetScaled
       - Switch([bool]) exists but is INCONSISTENT on some devices!
    4. Blind control uses MoveToPosition([angle, position]) - angle comes FIRST
    5. Base.bSwitch was dead code — removed (SmartCOM.Light.Light is on the light platform)

    TRAPS TO AVOID:
    1. Using old CallMethod format [instanceId, methodName, params] - doesn't work
    2. Using SetValue on blind Position - updates UI but hardware doesn't move
    3. Using AmznTurnOn/AmznTurnOff via CallMethod for lights - doesn't work
    4. Using WebSocket for switches - returns success but hardware doesn't respond
    5. Using Switch([true/false]) - inconsistent, may toggle instead of set state
    """

    def test_light_correct_method_switch_on_off(self):
        """CORRECT: Light on/off uses CallMethod SwitchOn/SwitchOff (no params).

        The Evon webapp exposes both Switch([bool]) and SwitchOn/SwitchOff.
        USE SwitchOn/SwitchOff - they are explicit and don't toggle.

        Example WebSocket calls:
        {"methodName":"CallWithReturn","request":{"args":["SC1_M01.Light3.SwitchOn",[]],"methodName":"CallMethod","sequenceId":85}}
        {"methodName":"CallWithReturn","request":{"args":["SC1_M01.Light3.SwitchOff",[]],"methodName":"CallMethod","sequenceId":86}}

        TRAP: Switch([true/false]) exists but behaves inconsistently on some
        devices - it may toggle instead of setting the desired state.
        """
        mapping = get_ws_control_mapping("SmartCOM.Light.LightDim", "SwitchOn")
        assert mapping is not None
        assert mapping.method_name == "SwitchOn"
        assert mapping.property_name is None  # Uses CallMethod, not SetValue
        assert mapping.get_value(None) is None  # No params needed

        mapping = get_ws_control_mapping("SmartCOM.Light.LightDim", "SwitchOff")
        assert mapping.method_name == "SwitchOff"
        assert mapping.get_value(None) is None  # No params needed

    def test_light_correct_method_brightness(self):
        """CORRECT: Light brightness uses CallMethod BrightnessSetScaled([brightness, transition]).

        The Evon webapp sends:
        {"methodName":"CallWithReturn","request":{"args":["SC1_M01.Light3.BrightnessSetScaled",[56,0]],"methodName":"CallMethod","sequenceId":93}}

        Parameters: [brightness (0-100), transition_time_ms (0 for instant)]
        """
        mapping = get_ws_control_mapping("SmartCOM.Light.LightDim", "BrightnessSetScaled")
        assert mapping is not None
        assert mapping.method_name == "BrightnessSetScaled"
        assert mapping.property_name is None  # Uses CallMethod, not SetValue
        # get_value returns [brightness, transition_time=0]
        assert mapping.get_value([50]) == [50, 0]
        assert mapping.get_value([100]) == [100, 0]
        assert mapping.get_value([0]) == [0, 0]

    def test_blind_correct_method_open_close_stop(self):
        """CORRECT: Blind open/close/stop use CallMethod Open/Close/Stop([]).

        The Evon webapp sends:
        {"methodName":"CallWithReturn","request":{"args":["SC1_M09.Blind2.Close",[]],"methodName":"CallMethod","sequenceId":67}}
        """
        for method in ["Open", "Close", "Stop"]:
            mapping = get_ws_control_mapping("SmartCOM.Blind.Blind", method)
            assert mapping is not None, f"Missing mapping for {method}"
            assert mapping.method_name == method
            assert mapping.property_name is None  # Uses CallMethod

    def test_blind_correct_method_move_to_position(self):
        """CORRECT: Blind position+tilt uses CallMethod MoveToPosition([angle, position]).

        The Evon webapp sends:
        {"methodName":"CallWithReturn","request":{"args":["SC1_M09.Blind2.MoveToPosition",[100,52]],"methodName":"CallMethod","sequenceId":50}}

        IMPORTANT: Parameters are [angle, position] - ANGLE COMES FIRST!
        - angle: tilt/slat angle (0-100)
        - position: closure (0=open, 100=closed)

        The integration caches angle and position separately so that:
        - Position changes use MoveToPosition([cached_angle, new_position])
        - Tilt changes use MoveToPosition([new_angle, cached_position])
        """
        # SetPosition and SetAngle have no direct mapping - they are
        # handled specially in api._try_ws_control() using MoveToPosition
        assert get_ws_control_mapping("SmartCOM.Blind.Blind", "SetPosition") is None
        assert get_ws_control_mapping("SmartCOM.Blind.Blind", "SetAngle") is None

    def test_switch_dead_code_removed(self):
        """Base.bSwitch was dead code and has been removed from control mappings.

        SmartCOM.Light.Light is the actual class for relay outputs (light platform).
        Physical buttons (SmartCOM.Switch) are event-only and have no control mappings.
        """
        # Base.bSwitch removed — no real devices use it
        assert get_ws_control_mapping("Base.bSwitch", "SwitchOn") is None
        assert get_ws_control_mapping("Base.bSwitch", "SwitchOff") is None
        # SmartCOM.Switch.Switch is not a relay - no control mappings
        assert get_ws_control_mapping("SmartCOM.Switch.Switch", "SwitchOn") is None
        assert get_ws_control_mapping("SmartCOM.Switch.Switch", "SwitchOff") is None

    def test_callmethod_format_must_include_method_in_instance_id(self):
        """TRAP: CallMethod format must be [instanceId.methodName, params].

        WRONG format (doesn't trigger hardware):
        {"args":["SC1_M09.Blind2", "Open", []], "methodName":"CallMethod"}

        CORRECT format (works):
        {"args":["SC1_M09.Blind2.Open", []], "methodName":"CallMethod"}

        The method name is appended to the instance ID with a dot, and params
        is the second element of the args array.
        """
        client, sock = _connected_client()

        async def run():
            task = asyncio.create_task(client.call_method("SC1_M09.Blind2", "Open"))
            await asyncio.sleep(0)
            frame = json.loads(sock.send_str.await_args.args[0])
            _reply(client, frame["request"]["sequenceId"], None)
            assert await task is True
            return frame

        frame = asyncio.run(run())
        assert frame["methodName"] == "CallWithReturn"
        assert frame["request"]["methodName"] == "CallMethod"
        assert frame["request"]["args"] == ["SC1_M09.Blind2.Open", []]

    def test_setvalue_on_blind_position_does_not_work(self):
        """TRAP: SetValue on blind Position updates UI but hardware doesn't move.

        When using SetValue on Position property:
        1. The value updates in the Evon app immediately
        2. The hardware does NOT move
        3. After a few seconds, the value reverts to the actual position

        Must use CallMethod MoveToPosition([angle, position]) instead.
        """
        # No SetValue mapping for blind position - this is intentional
        mapping = get_ws_control_mapping("SmartCOM.Blind.Blind", "SetPosition")
        assert mapping is None or mapping.property_name is None

    def test_light_amzn_methods_via_callmethod_do_not_work(self):
        """TRAP: CallMethod AmznTurnOn/AmznTurnOff for lights doesn't work.

        WRONG (doesn't trigger hardware):
        {"args":["SC1_M01.Light3.AmznTurnOn", []], "methodName":"CallMethod"}

        WRONG (inconsistent, may toggle):
        {"args":["SC1_M01.Light3.Switch", [true]], "methodName":"CallMethod"}

        CORRECT (explicit, works reliably):
        {"args":["SC1_M01.Light3.SwitchOn", []], "methodName":"CallMethod"}
        {"args":["SC1_M01.Light3.SwitchOff", []], "methodName":"CallMethod"}
        """
        # Canonical names are now SwitchOn/SwitchOff directly
        mapping = get_ws_control_mapping("SmartCOM.Light.LightDim", "SwitchOn")
        assert mapping.method_name == "SwitchOn"
        assert mapping.method_name != "AmznTurnOn"
        assert mapping.method_name != "Switch"

    def test_trap_switch_bool_is_inconsistent(self):
        """TRAP: Switch([true/false]) is inconsistent on some devices.

        While Switch([true]) and Switch([false]) exist in the Evon API, they
        behave inconsistently:
        - On some devices, Switch([true]) always turns on
        - On other devices, Switch([true]) toggles the state

        This was discovered when a combined light (Evon relay + Govee) would
        turn off on every other brightness change. The relay was receiving
        Switch([true]) which toggled instead of setting state.

        SOLUTION: Always use SwitchOn/SwitchOff for explicit on/off control.
        """
        mapping = get_ws_control_mapping("SmartCOM.Light.Light", "SwitchOn")
        assert mapping.method_name == "SwitchOn"  # Not "Switch"

        mapping = get_ws_control_mapping("SmartCOM.Light.Light", "SwitchOff")
        assert mapping.method_name == "SwitchOff"  # Not "Switch"


class TestApiBlindCaching:
    """Tests for blind angle/position caching used for WebSocket control."""

    async def test_update_and_get_blind_angle(self):
        """Test blind angle caching."""
        from custom_components.evon.api import EvonApi

        api = EvonApi(host="http://test", username="user", password="pass")
        assert api.get_blind_angle("Blind1") is None

        api.update_blind_angle("Blind1", 45)
        assert api.get_blind_angle("Blind1") == 45

        api.update_blind_angle("Blind1", 90)
        assert api.get_blind_angle("Blind1") == 90

    async def test_update_and_get_blind_position(self):
        """Test blind position caching."""
        from custom_components.evon.api import EvonApi

        api = EvonApi(host="http://test", username="user", password="pass")
        assert api.get_blind_position("Blind1") is None

        api.update_blind_position("Blind1", 50)
        assert api.get_blind_position("Blind1") == 50

        api.update_blind_position("Blind1", 100)
        assert api.get_blind_position("Blind1") == 100

    async def test_multiple_blinds_cached_independently(self):
        """Test that multiple blinds have independent caches."""
        from custom_components.evon.api import EvonApi

        api = EvonApi(host="http://test", username="user", password="pass")

        api.update_blind_angle("Blind1", 30)
        api.update_blind_angle("Blind2", 60)
        api.update_blind_position("Blind1", 20)
        api.update_blind_position("Blind2", 80)

        assert api.get_blind_angle("Blind1") == 30
        assert api.get_blind_angle("Blind2") == 60
        assert api.get_blind_position("Blind1") == 20
        assert api.get_blind_position("Blind2") == 80


class TestClimateWebSocketControl:
    """Tests for climate WebSocket control - verified working February 2026.

    All climate controls work via WebSocket with CallMethod (fire-and-forget):
    - Temperature: CallMethod WriteCurrentSetTemperature([temp])
    - Presets: CallMethod WriteDayMode/WriteNightMode/WriteFreezeMode([])
    - Season mode: SetValue Base.ehThermostat.IsCool = bool

    IMPORTANT: SetValue on ModeSaved/MainState/SetTemperature only updates UI, NOT the thermostat!
    Always use CallMethod for actual control.
    """

    def test_climate_temperature_uses_callmethod(self):
        """VERIFIED: Climate temperature uses CallMethod WriteCurrentSetTemperature.

        IMPORTANT: SetValue on SetTemperature only updates UI, not the actual thermostat!
        Must use CallMethod WriteCurrentSetTemperature to actually change the target temperature.

        Example WebSocket call:
        {"methodName":"CallWithReturn","request":{"args":["SC1_M05.Thermostat1.WriteCurrentSetTemperature",[23.5]],"methodName":"CallMethod","sequenceId":N}}
        """
        mapping = get_ws_control_mapping("SmartCOM.Clima.ClimateControl", "WriteCurrentSetTemperature")
        assert mapping is not None
        assert mapping.property_name is None  # Uses CallMethod, not SetValue!
        assert mapping.method_name == "WriteCurrentSetTemperature"
        assert mapping.fire_and_forget is True  # No MethodReturn response
        assert mapping.get_value([23.5]) == [23.5]
        assert mapping.get_value([21]) == [21]

    def test_climate_preset_uses_callmethod(self):
        """VERIFIED: Climate presets use CallMethod with fire-and-forget.

        Presets use CallMethod instead of SetValue because SetValue only updates UI:
        - WriteDayMode -> comfort (recalls comfort temperature)
        - WriteNightMode -> eco (recalls eco temperature)
        - WriteFreezeMode -> away (recalls away temperature)

        Example WebSocket call for comfort mode:
        {"methodName":"CallWithReturn","request":{"args":["SC1_M05.Thermostat1.WriteDayMode",[]],"methodName":"CallMethod","sequenceId":N}}

        Note: These methods don't send a MethodReturn response (fire-and-forget).
        """
        # Test WriteDayMode (comfort)
        mapping = get_ws_control_mapping("SmartCOM.Clima.ClimateControl", "WriteDayMode")
        assert mapping is not None
        assert mapping.property_name is None  # Uses CallMethod, not SetValue
        assert mapping.method_name == "WriteDayMode"
        assert mapping.fire_and_forget is True

        # Test WriteNightMode (eco)
        mapping = get_ws_control_mapping("SmartCOM.Clima.ClimateControl", "WriteNightMode")
        assert mapping is not None
        assert mapping.method_name == "WriteNightMode"
        assert mapping.fire_and_forget is True

        # Test WriteFreezeMode (away)
        mapping = get_ws_control_mapping("SmartCOM.Clima.ClimateControl", "WriteFreezeMode")
        assert mapping is not None
        assert mapping.method_name == "WriteFreezeMode"
        assert mapping.fire_and_forget is True

    def test_climate_universal_has_same_mappings(self):
        """Test Heating.ClimateControlUniversal uses same mappings as ClimateControl."""
        for method in ["WriteDayMode", "WriteNightMode", "WriteFreezeMode", "WriteCurrentSetTemperature"]:
            mapping1 = get_ws_control_mapping("SmartCOM.Clima.ClimateControl", method)
            mapping2 = get_ws_control_mapping("Heating.ClimateControlUniversal", method)
            assert mapping1 is not None, f"ClimateControl missing mapping for {method}"
            assert mapping2 is not None, f"ClimateControlUniversal missing mapping for {method}"
            assert mapping1.method_name == mapping2.method_name
            assert mapping1.fire_and_forget == mapping2.fire_and_forget

    def test_modesaved_values_by_season(self):
        """Document and verify ModeSaved values for each preset and season.

        The Evon system handles season mode internally. The API methods
        (set_climate_comfort_mode, set_climate_energy_saving_mode,
        set_climate_freeze_protection_mode) use a single WriteDayMode /
        WriteNightMode / WriteFreezeMode call regardless of season.

        ModeSaved values observed from the Evon controller:
        - Heating: away=2, eco=3, comfort=4
        - Cooling: away=5, eco=6, comfort=7
        """
        # The production tables climate.py reads ModeSaved/MainState through.
        from custom_components.evon.const import EVON_PRESET_COOLING, EVON_PRESET_HEATING

        assert EVON_PRESET_HEATING == {2: "away", 3: "eco", 4: "comfort"}
        assert EVON_PRESET_COOLING == {5: "away", 6: "eco", 7: "comfort"}

    def test_global_preset_methods_on_base_thermostat(self):
        """Document global preset methods on Base.ehThermostat.

        The Evon webapp uses these methods to change presets for ALL thermostats:
        - Base.ehThermostat.AllDayMode([]) - all to comfort
        - Base.ehThermostat.AllNightMode([]) - all to eco
        - Base.ehThermostat.AllFreezeMode([]) - all to away

        They have no WS mapping, so EvonApi.all_climate_* send them over HTTP.
        """
        from custom_components.evon.api import EvonApi

        api = EvonApi(host="http://192.168.1.100", username="u", password="p")
        api._request = AsyncMock(return_value={})
        mock_ws = MagicMock()
        mock_ws.is_connected = True
        mock_ws.call_method = AsyncMock(return_value=False)
        api.set_ws_client(mock_ws)

        async def run():
            await api.all_climate_comfort()
            await api.all_climate_eco()
            await api.all_climate_away()

        asyncio.run(run())
        assert [c.args[:2] for c in api._request.await_args_list] == [
            ("POST", "/instances/Base.ehThermostat/AllDayMode"),
            ("POST", "/instances/Base.ehThermostat/AllNightMode"),
            ("POST", "/instances/Base.ehThermostat/AllFreezeMode"),
        ]


class TestNewFeatures:
    """Tests for new features: Security Doors, Intercoms, Light/Blind Groups, Color Temp, Humidity."""

    def test_class_to_type_security_doors(self):
        """Test security door class mappings."""
        assert get_entity_type("Security.Door") == "security_doors"

    def test_class_to_type_intercoms(self):
        """Test intercom class mappings."""
        assert get_entity_type("Security.Intercom.2N.Intercom2N") == "intercoms"

    def test_class_to_type_light_group(self):
        """Test light group class mappings."""
        assert get_entity_type("SmartCOM.Light.LightGroup") == "lights"

    def test_class_to_type_blind_group(self):
        """Test blind group class mappings."""
        assert get_entity_type("SmartCOM.Blind.BlindGroup") == "blinds"

    def test_class_to_type_rgbw_light(self):
        """Test RGBW light class mappings."""
        assert get_entity_type("SmartCOM.Light.DynamicRGBWLight") == "lights"

    def test_get_subscribe_properties_security_doors(self):
        """Test security door subscribe properties."""
        props = get_subscribe_properties("security_doors")
        assert "IsOpen" in props
        assert "DoorIsOpen" in props
        assert "CallInProgress" in props

    def test_get_subscribe_properties_intercoms(self):
        """Test intercom subscribe properties."""
        props = get_subscribe_properties("intercoms")
        assert "DoorBellTriggered" in props
        assert "DoorOpenTriggered" in props
        assert "IsDoorOpen" in props
        assert "ConnectionToIntercomHasBeenLost" in props

    def test_get_subscribe_properties_lights_color_temp(self):
        """Test light subscribe properties include color temp."""
        props = get_subscribe_properties("lights")
        assert "IsOn" in props
        assert "ScaledBrightness" in props
        assert "ColorTemp" in props
        assert "MinColorTemperature" in props
        assert "MaxColorTemperature" in props

    def test_get_subscribe_properties_climates_humidity(self):
        """Test climate subscribe properties include humidity."""
        props = get_subscribe_properties("climates")
        assert "Humidity" in props

    def test_ws_to_coordinator_data_security_doors(self):
        """Test security door property conversion.

        Both IsOpen and DoorIsOpen map to the same 'is_open' coordinator key.
        IsOpen is used by newer Evon firmware; DoorIsOpen by older firmware.
        When both arrive in the same update, the last one wins (dict iteration order).
        """
        # Both properties map to 'is_open' — last write wins (DoorIsOpen is processed after IsOpen)
        ws_props = {"IsOpen": True, "DoorIsOpen": False, "CallInProgress": True}
        coord = ws_to_coordinator_data("security_doors", ws_props)
        assert coord == {"is_open": False, "call_in_progress": True}

        # Single-property updates work correctly for each firmware variant
        assert ws_to_coordinator_data("security_doors", {"IsOpen": True}) == {"is_open": True}
        assert ws_to_coordinator_data("security_doors", {"DoorIsOpen": True}) == {"is_open": True}

    def test_ws_to_coordinator_data_intercoms(self):
        """Test intercom property conversion."""
        ws_props = {
            "DoorBellTriggered": True,
            "DoorOpenTriggered": False,
            "IsDoorOpen": True,
            "ConnectionToIntercomHasBeenLost": False,
        }
        coord = ws_to_coordinator_data("intercoms", ws_props)
        assert coord == {
            "doorbell_triggered": True,
            "door_open_triggered": False,
            "is_door_open": True,
            "connection_lost": False,
        }

    def test_ws_to_coordinator_data_climates_humidity(self):
        """Test climate humidity property conversion."""
        ws_props = {"SetTemperature": 22.5, "Humidity": 45.5}
        coord = ws_to_coordinator_data("climates", ws_props)
        assert coord["target_temperature"] == 22.5
        assert coord["humidity"] == 45.5

    def test_ws_to_coordinator_data_lights_color_temp(self):
        """Test light color temp property conversion."""
        ws_props = {"IsOn": True, "ColorTemp": 4000, "MinColorTemperature": 2700, "MaxColorTemperature": 6500}
        coord = ws_to_coordinator_data("lights", ws_props)
        assert coord["is_on"] is True
        assert coord["color_temp"] == 4000
        assert coord["min_color_temp"] == 2700
        assert coord["max_color_temp"] == 6500

    def test_light_group_control_mappings(self):
        """Test light group has same control mappings as lights."""
        mapping = get_ws_control_mapping("SmartCOM.Light.LightGroup", "SwitchOn")
        assert mapping is not None
        assert mapping.method_name == "SwitchOn"

    def test_blind_group_control_mappings(self):
        """Test blind group has same control mappings as blinds."""
        mapping = get_ws_control_mapping("SmartCOM.Blind.BlindGroup", "Open")
        assert mapping is not None
        assert mapping.method_name == "Open"

    def test_rgbw_light_color_temp_mapping(self):
        """Test RGBW light SetColorTemp mapping."""
        mapping = get_ws_control_mapping("SmartCOM.Light.DynamicRGBWLight", "SetColorTemp")
        assert mapping is not None
        assert mapping.property_name == "ColorTemp"
        assert mapping.get_value([4000]) == 4000

    def test_build_subscription_list_includes_new_types(self):
        """Test building subscription list with new device types."""
        instances = [
            {"ID": "Door1", "ClassName": "Security.Door", "Name": "Named"},
            {"ID": "Intercom1", "ClassName": "Security.Intercom.2N.Intercom2N", "Name": "Named"},
            {"ID": "LightGroup1", "ClassName": "SmartCOM.Light.LightGroup", "Name": "Named"},
            {"ID": "BlindGroup1", "ClassName": "SmartCOM.Blind.BlindGroup", "Name": "Named"},
        ]
        subs = build_subscription_list(instances)

        assert len(subs) == 4
        # Find subscriptions by instance ID
        door_sub = next((s for s in subs if s["Instanceid"] == "Door1"), None)
        intercom_sub = next((s for s in subs if s["Instanceid"] == "Intercom1"), None)
        light_group_sub = next((s for s in subs if s["Instanceid"] == "LightGroup1"), None)
        blind_group_sub = next((s for s in subs if s["Instanceid"] == "BlindGroup1"), None)

        assert door_sub is not None
        assert "IsOpen" in door_sub["Properties"]

        assert intercom_sub is not None
        assert "DoorBellTriggered" in intercom_sub["Properties"]

        assert light_group_sub is not None
        assert "IsOn" in light_group_sub["Properties"]

        assert blind_group_sub is not None
        assert "Position" in blind_group_sub["Properties"]

    def test_class_to_type_cameras(self):
        """Test camera class mappings."""
        assert get_entity_type("Security.Intercom.2N.Intercom2NCam") == "cameras"

    def test_get_subscribe_properties_cameras(self):
        """Test camera subscribe properties."""
        props = get_subscribe_properties("cameras")
        assert "Image" in props
        assert "ImageRequest" in props
        assert "Error" in props

    def test_ws_to_coordinator_data_cameras(self):
        """Test camera property conversion."""
        ws_props = {
            "Image": "/temp/Cam_img.jpg?rng=123",
            "ImageRequest": True,
            "Error": False,
        }
        coord = ws_to_coordinator_data("cameras", ws_props)
        assert coord == {
            "image_path": "/temp/Cam_img.jpg?rng=123",
            "image_request": True,
            "error": False,
        }

    def test_build_subscription_list_includes_cameras(self):
        """Test building subscription list includes cameras."""
        instances = [
            {"ID": "Intercom2N1000.Cam", "ClassName": "Security.Intercom.2N.Intercom2NCam", "Name": "Named"},
        ]
        subs = build_subscription_list(instances)

        assert len(subs) == 1
        cam_sub = subs[0]
        assert cam_sub["Instanceid"] == "Intercom2N1000.Cam"
        assert "Image" in cam_sub["Properties"]
        assert "ImageRequest" in cam_sub["Properties"]


class TestWsMappingsEdgeCases:
    """Edge case tests for ws_mappings module."""

    def test_ws_to_coordinator_data_security_doors_saved_pictures(self):
        """Test security door SavedPictures transformation."""
        ws_props = {
            "SavedPictures": [
                {"imageUrlClient": "/images/snap1.jpg", "datetime": 1706900000000},
                {"imageUrlClient": "/images/snap2.jpg", "datetime": 1706899000000},
            ]
        }
        coord = ws_to_coordinator_data("security_doors", ws_props)

        assert "saved_pictures" in coord
        assert len(coord["saved_pictures"]) == 2
        assert coord["saved_pictures"][0]["path"] == "/images/snap1.jpg"
        assert coord["saved_pictures"][0]["timestamp"] == 1706900000000

    def test_ws_to_coordinator_data_security_doors_empty_pictures(self):
        """Test security door with empty SavedPictures."""
        ws_props = {"SavedPictures": []}
        coord = ws_to_coordinator_data("security_doors", ws_props)

        assert coord["saved_pictures"] == []

    def test_ws_to_coordinator_data_security_doors_non_list_pictures(self):
        """Test security door with non-list SavedPictures normalizes to empty list."""
        ws_props = {"SavedPictures": "not a list"}
        coord = ws_to_coordinator_data("security_doors", ws_props)

        # Non-list values are normalized to an empty list by _transform_saved_pictures
        assert "saved_pictures" in coord
        assert coord["saved_pictures"] == []

    def test_ws_to_coordinator_data_smart_meter_power_none_phases(self):
        """Test smart meter power computation with None phase values."""
        ws_props = {"P1": None, "P2": 1000, "P3": 1000}
        # No existing data, so can't compute total
        coord = ws_to_coordinator_data("smart_meters", ws_props)

        # Should have individual phases but no total power
        assert "power_l2" in coord
        assert coord["power_l2"] == 1000
        assert "power" not in coord  # Can't compute without all phases

    def test_ws_to_coordinator_data_smart_meter_power_invalid_type(self):
        """Test smart meter power computation handles invalid types."""
        ws_props = {"P1": "not a number", "P2": 1000, "P3": 1000}
        coord = ws_to_coordinator_data("smart_meters", ws_props)

        # Should not raise, power should not be computed due to invalid type
        # The function uses contextlib.suppress(TypeError, ValueError)
        assert "power" not in coord or coord.get("power") is None

    def test_get_entity_type_climate_universal_prefix(self):
        """Test climate universal with Heating prefix (substring matching)."""
        # Standard Heating.ClimateControlUniversal class
        assert get_entity_type("Heating.ClimateControlUniversal") == "climates"
        # With additional suffix - substring match works
        assert get_entity_type("Heating.ClimateControlUniversal.V2") == "climates"
        # Note: SmartCOM.Clima.ClimateControlUniversal wouldn't match because
        # it uses substring match on "Heating.ClimateControlUniversal"

    def test_get_entity_type_smart_meter_variations(self):
        """Test various smart meter class name variations."""
        # Standard
        assert get_entity_type("Energy.SmartMeter") == "smart_meters"
        # With Modbus suffix
        assert get_entity_type("Energy.SmartMeterModbus") == "smart_meters"
        # With version suffix
        assert get_entity_type("Energy.SmartMeter300") == "smart_meters"

    def test_ws_to_coordinator_data_unknown_entity_type(self):
        """Test with unknown entity type returns empty dict."""
        ws_props = {"SomeProperty": "value"}
        coord = ws_to_coordinator_data("unknown_type", ws_props)

        assert coord == {}

    def test_get_subscribe_properties_unknown_type(self):
        """Test subscribe properties for unknown type returns empty list."""
        props = get_subscribe_properties("unknown_type")
        assert props == []


class TestWsMessageHandlingEdgeCases:
    """Tests for WebSocket message parsing edge cases."""

    def test_handle_message_malformed_json(self):
        """Test handling of malformed JSON message."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        # Should not raise, just log error
        client._handle_message("not valid json {")
        client._handle_message("")
        client._handle_message("null")

    def test_handle_message_empty_array(self):
        """Test handling of empty array message."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        # Empty array - should not crash
        client._handle_message("[]")

    def test_handle_message_missing_type(self):
        """Test handling of message without type field."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        # Array with data but will fail on msg[0] being a dict
        client._handle_message('[{"data": "test"}]')

    async def test_handle_callback_unknown_sequence_id(self):
        """Test callback with unknown sequence ID is ignored."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        # Add a pending request with different ID
        future = asyncio.get_event_loop().create_future()
        client._pending_requests[999] = future

        # Callback with different sequence ID - should be ignored
        msg = json.dumps(["Callback", {"sequenceId": 123, "args": ["result"]}])
        client._handle_message(msg)

        # Original future should still be pending
        assert not future.done()
        assert 999 in client._pending_requests

    async def test_handle_callback_sets_result(self):
        """Test callback correctly sets future result."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        future = asyncio.get_event_loop().create_future()
        client._pending_requests[42] = future

        msg = json.dumps(["Callback", {"sequenceId": 42, "args": ["success_result"]}])
        client._handle_message(msg)

        assert future.done()
        assert future.result() == "success_result"
        assert 42 not in client._pending_requests

    async def test_handle_callback_empty_args(self):
        """Test callback with empty args returns None."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        future = asyncio.get_event_loop().create_future()
        client._pending_requests[100] = future

        msg = json.dumps(["Callback", {"sequenceId": 100, "args": []}])
        client._handle_message(msg)

        assert future.done()
        assert future.result() is None

    async def test_handle_callback_no_args_key(self):
        """Test callback without args key returns None."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        future = asyncio.get_event_loop().create_future()
        client._pending_requests[200] = future

        msg = json.dumps(["Callback", {"sequenceId": 200}])
        client._handle_message(msg)

        assert future.done()
        assert future.result() is None

    async def test_handle_callback_already_done_future(self):
        """Test callback with already-done future doesn't crash."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        future = asyncio.get_event_loop().create_future()
        future.set_result("already_set")  # Pre-set the result
        client._pending_requests[300] = future

        # Should not crash even though future is already done
        msg = json.dumps(["Callback", {"sequenceId": 300, "args": ["new_result"]}])
        client._handle_message(msg)

        # Original result should remain
        assert future.result() == "already_set"

    def test_handle_event_values_changed(self):
        """Test ValuesChanged event triggers callback."""
        received_updates = []

        def on_values_changed(instance_id, properties):
            received_updates.append((instance_id, properties))

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
            on_values_changed=on_values_changed,
        )

        msg = json.dumps(
            [
                "Event",
                {
                    "methodName": "ValuesChanged",
                    "args": [
                        {
                            "table": {
                                "light_1.IsOn": {"value": {"Value": True}},
                                "light_1.ScaledBrightness": {"value": {"Value": 75}},
                            }
                        }
                    ],
                },
            ]
        )
        client._handle_message(msg)

        assert len(received_updates) == 1
        instance_id, props = received_updates[0]
        assert instance_id == "light_1"
        assert props == {"IsOn": True, "ScaledBrightness": 75}

    def test_handle_event_values_changed_multiple_instances(self):
        """Test ValuesChanged event with multiple instances."""
        received_updates = []

        def on_values_changed(instance_id, properties):
            received_updates.append((instance_id, properties))

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
            on_values_changed=on_values_changed,
        )

        msg = json.dumps(
            [
                "Event",
                {
                    "methodName": "ValuesChanged",
                    "args": [
                        {
                            "table": {
                                "light_1.IsOn": {"value": {"Value": True}},
                                "blind_2.Position": {"value": {"Value": 50}},
                                "climate_3.ActualTemperature": {"value": {"Value": 21.5}},
                            }
                        }
                    ],
                },
            ]
        )
        client._handle_message(msg)

        assert len(received_updates) == 3
        instance_ids = [u[0] for u in received_updates]
        assert set(instance_ids) == {"light_1", "blind_2", "climate_3"}

    def test_handle_event_values_changed_dotted_instance_id(self):
        """Test ValuesChanged with dotted instance ID (e.g., intercom.Cam)."""
        received_updates = []

        def on_values_changed(instance_id, properties):
            received_updates.append((instance_id, properties))

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
            on_values_changed=on_values_changed,
        )

        msg = json.dumps(
            [
                "Event",
                {
                    "methodName": "ValuesChanged",
                    "args": [
                        {
                            "table": {
                                "intercom_1.Cam.Image": {"value": {"Value": "/images/new.jpg"}},
                            }
                        }
                    ],
                },
            ]
        )
        client._handle_message(msg)

        assert len(received_updates) == 1
        instance_id, props = received_updates[0]
        assert instance_id == "intercom_1.Cam"
        assert props == {"Image": "/images/new.jpg"}

    def test_handle_event_values_changed_no_callback(self):
        """Test ValuesChanged without callback doesn't crash."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
            on_values_changed=None,
        )

        msg = json.dumps(
            [
                "Event",
                {
                    "methodName": "ValuesChanged",
                    "args": [{"table": {"light_1.IsOn": {"value": {"Value": True}}}}],
                },
            ]
        )
        # Should not crash
        client._handle_message(msg)

    def test_handle_event_values_changed_empty_table(self):
        """Test ValuesChanged with empty table."""
        received_updates = []

        def on_values_changed(instance_id, properties):
            received_updates.append((instance_id, properties))

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
            on_values_changed=on_values_changed,
        )

        msg = json.dumps(
            [
                "Event",
                {"methodName": "ValuesChanged", "args": [{"table": {}}]},
            ]
        )
        client._handle_message(msg)

        # No updates should be triggered
        assert len(received_updates) == 0

    def test_handle_event_values_changed_no_args(self):
        """Test ValuesChanged with missing args."""
        received_updates = []

        def on_values_changed(instance_id, properties):
            received_updates.append((instance_id, properties))

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
            on_values_changed=on_values_changed,
        )

        msg = json.dumps(
            [
                "Event",
                {"methodName": "ValuesChanged", "args": []},
            ]
        )
        client._handle_message(msg)

        assert len(received_updates) == 0

    def test_handle_event_other_method(self):
        """Test non-ValuesChanged events are ignored."""
        received_updates = []

        def on_values_changed(instance_id, properties):
            received_updates.append((instance_id, properties))

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
            on_values_changed=on_values_changed,
        )

        msg = json.dumps(
            [
                "Event",
                {"methodName": "SomeOtherEvent", "args": [{"data": "test"}]},
            ]
        )
        client._handle_message(msg)

        # No updates - only ValuesChanged should trigger callback
        assert len(received_updates) == 0

    def test_handle_connected_message(self):
        """Test Connected message is handled (no-op)."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        # Should not crash
        msg = json.dumps(["Connected", {"sessionId": "abc123"}])
        client._handle_message(msg)

    def test_callback_error_does_not_crash_client(self):
        """Test that error in callback doesn't crash message handling."""

        def bad_callback(instance_id, properties):
            raise ValueError("Intentional error in callback")

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
            on_values_changed=bad_callback,
        )

        msg = json.dumps(
            [
                "Event",
                {
                    "methodName": "ValuesChanged",
                    "args": [{"table": {"light_1.IsOn": {"value": {"Value": True}}}}],
                },
            ]
        )

        # Should not raise - error is logged but client continues
        client._handle_message(msg)


class TestWsClientConnectionState:
    """Tests for WebSocket client connection state management."""

    def test_is_connected_false_when_no_ws(self):
        """Test is_connected returns False when no WebSocket."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        assert client._ws is None
        assert client.is_connected is False

    def test_is_connected_false_when_ws_closed(self):
        """Test is_connected returns False when WebSocket is closed."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        mock_ws = MagicMock()
        mock_ws.closed = True
        client._ws = mock_ws
        client._connected = True

        assert client.is_connected is False

    def test_is_connected_false_when_not_connected_flag(self):
        """Test is_connected returns False when _connected is False."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        mock_ws = MagicMock()
        mock_ws.closed = False
        client._ws = mock_ws
        client._connected = False

        assert client.is_connected is False

    def test_is_connected_true_when_all_conditions_met(self):
        """Test is_connected returns True when properly connected."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        mock_ws = MagicMock()
        mock_ws.closed = False
        client._ws = mock_ws
        client._connected = True

        assert client.is_connected is True

    def test_connection_state_callback_called(self):
        """Test on_connection_state callback is available."""
        state_changes = []

        def on_connection_state(connected):
            state_changes.append(connected)

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
            on_connection_state=on_connection_state,
        )

        assert client._on_connection_state is not None

    def test_get_valid_session_with_factory(self):
        """Test _get_valid_session uses session factory when available."""
        mock_session = MagicMock()
        mock_session.closed = False

        def get_session():
            return mock_session

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
            get_session=get_session,
        )

        result = client._get_valid_session()
        assert result is mock_session

    def test_get_valid_session_falls_back_to_stored(self):
        """Test _get_valid_session falls back to stored session."""
        mock_session = MagicMock()
        mock_session.closed = False

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
            session=mock_session,
        )

        result = client._get_valid_session()
        assert result is mock_session

    def test_get_valid_session_raises_when_no_session(self):
        """Test _get_valid_session raises when no valid session."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        with pytest.raises(RuntimeError, match="Session is closed"):
            client._get_valid_session()

    def test_get_valid_session_raises_when_session_closed(self):
        """Test _get_valid_session raises when stored session is closed."""
        mock_session = MagicMock()
        mock_session.closed = True

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
            session=mock_session,
        )

        with pytest.raises(RuntimeError, match="Session is closed"):
            client._get_valid_session()

    def test_get_valid_session_raises_when_factory_returns_closed_session(self):
        """A factory that hands back a closed session (HA detaches its shared
        session at shutdown) must be reported as such, not as a missing factory."""
        closed_session = MagicMock()
        closed_session.closed = True

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
            session=closed_session,
            get_session=lambda: closed_session,
        )

        with pytest.raises(RuntimeError, match="session factory returned no open session"):
            client._get_valid_session()


class TestWsPendingRequestsLimit:
    """Tests for WebSocket pending requests limit."""

    @pytest.mark.asyncio
    async def test_too_many_pending_requests_raises_error(self):
        """Test that too many pending requests raises error."""
        from custom_components.evon.const import WS_MAX_PENDING_REQUESTS

        # Skip if homeassistant is mocked (exceptions are MagicMock)
        if not isinstance(EvonWsError, type):
            pytest.skip("Requires real homeassistant package")

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        # Set up as connected
        mock_ws = MagicMock()
        mock_ws.closed = False
        client._ws = mock_ws
        client._connected = True

        # Fill up pending requests
        for i in range(WS_MAX_PENDING_REQUESTS):
            future = asyncio.get_event_loop().create_future()
            client._pending_requests[i] = future

        # Next request should fail
        with pytest.raises(EvonWsError, match="Too many pending"):
            await client._send_request("TestMethod", [])

    @pytest.mark.asyncio
    async def test_send_request_when_not_connected(self):
        """Test send_request raises when not connected."""
        # Skip if homeassistant is mocked (exceptions are MagicMock)
        if not isinstance(EvonWsNotConnectedError, type):
            pytest.skip("Requires real homeassistant package")

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        with pytest.raises(EvonWsNotConnectedError):
            await client._send_request("TestMethod", [])


class TestWsReceiveTimeout:
    """Tests locking in the removal of the WS receive timeout.

    aiohttp's heartbeat (WS_HEARTBEAT_INTERVAL) is the connection watchdog;
    a timeout around receive() would tear down healthy-but-quiet systems.
    """

    @pytest.mark.asyncio
    async def test_handle_messages_timeout_error_disconnects(self):
        """TimeoutError raised by receive() is handled with a disconnect.

        Defensive-only coverage: with the receive timeout removed, no live
        aiohttp configuration raises TimeoutError out of this try block
        (pong failure surfaces as a WSMsgType.ERROR frame instead). The
        except branch is kept as a safety net, so pin its behavior.
        """
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        # Mock WebSocket whose receive() raises TimeoutError (cannot occur
        # with the current aiohttp configuration — defensive branch only)
        mock_ws = AsyncMock()
        mock_ws.closed = False
        mock_ws.receive = AsyncMock(side_effect=TimeoutError())
        client._ws = mock_ws
        client._connected = True

        # _handle_messages should catch TimeoutError and call disconnect
        disconnect_called = False
        original_disconnect = client.disconnect

        async def mock_disconnect():
            nonlocal disconnect_called
            disconnect_called = True
            await original_disconnect()

        client.disconnect = mock_disconnect

        await client._handle_messages()

        assert disconnect_called

    def test_handle_messages_receive_is_not_wrapped_in_timeout(self):
        """receive() must not be wrapped in asyncio.timeout.

        Pong frames never surface through receive(), so on a healthy but
        quiet system receive() legitimately stays silent indefinitely; a
        receive timeout would tear down and reconnect such systems every
        few minutes. Dead peers are detected by the aiohttp heartbeat.
        """
        from custom_components.evon import ws_client as ws_mod

        client, sock = _connected_client()
        sock.receive = AsyncMock(return_value=_frame(aiohttp.WSMsgType.TEXT, '["Connected"]'))
        with (
            patch.object(ws_mod.asyncio, "timeout", side_effect=AssertionError("receive wrapped in a timeout")),
            patch.object(ws_mod.asyncio, "wait_for", side_effect=AssertionError("receive wrapped in a timeout")),
        ):
            asyncio.run(client._handle_messages())
        sock.receive.assert_awaited_once()
        assert client.is_connected

    @pytest.mark.asyncio
    async def test_connect_passes_heartbeat_to_ws_connect(self):
        """connect() must arm the aiohttp heartbeat.

        With the receive timeout removed, the heartbeat is the sole
        dead-connection detector; dropping the kwarg would leave a
        half-open connection blocking receive() forever.
        """
        from custom_components.evon.const import WS_HEARTBEAT_INTERVAL

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )
        mock_session = MagicMock()
        mock_session.ws_connect = AsyncMock(return_value=AsyncMock())
        with (
            patch.object(client, "_login", AsyncMock(return_value="token")),
            patch.object(client, "_get_valid_session", return_value=mock_session),
        ):
            assert await client.connect()

        assert mock_session.ws_connect.call_args.kwargs["heartbeat"] == WS_HEARTBEAT_INTERVAL


class TestStaleRequestCleanup:
    """Tests for periodic stale WebSocket request cleanup."""

    async def test_cleanup_stale_requests_removes_old_entries(self):
        """Test that stale requests older than 2x timeout are cleaned up."""
        import time

        from custom_components.evon.const import WS_DEFAULT_REQUEST_TIMEOUT

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        loop = asyncio.get_event_loop()
        now = time.monotonic()

        # Add a stale request (created long ago)
        future_stale = loop.create_future()
        client._pending_requests[1] = future_stale
        client._pending_request_times[1] = now - (3 * WS_DEFAULT_REQUEST_TIMEOUT)

        # Add a fresh request (created just now)
        future_fresh = loop.create_future()
        client._pending_requests[2] = future_fresh
        client._pending_request_times[2] = now

        client._cleanup_stale_requests()

        # Stale request should be removed and failed
        assert 1 not in client._pending_requests
        assert 1 not in client._pending_request_times
        assert future_stale.done()
        assert future_stale.exception() is not None

        # Fresh request should remain
        assert 2 in client._pending_requests
        assert 2 in client._pending_request_times
        assert not future_fresh.done()

    def test_cleanup_stale_requests_no_op_when_empty(self):
        """Test cleanup does nothing with no pending requests."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        # Should not raise
        client._cleanup_stale_requests()
        assert len(client._pending_requests) == 0

    async def test_cleanup_stale_requests_fails_future_with_timeout(self):
        """NET-2: a stale request is failed with EvonWsTimeoutError, not cancelled — a
        cancel surfaces as CancelledError in the awaiting task, which `except Exception`
        handlers (e.g. _do_subscribe) do not catch, killing the caller silently."""
        import time

        from custom_components.evon.api import EvonWsTimeoutError
        from custom_components.evon.const import WS_DEFAULT_REQUEST_TIMEOUT

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        loop = asyncio.get_event_loop()
        now = time.monotonic()

        future = loop.create_future()
        client._pending_requests[42] = future
        client._pending_request_times[42] = now - (3 * WS_DEFAULT_REQUEST_TIMEOUT)

        client._cleanup_stale_requests()

        assert future.done()
        assert not future.cancelled()
        assert isinstance(future.exception(), EvonWsTimeoutError)

    @pytest.mark.asyncio
    async def test_slow_subscribe_survives_frames_and_stale_cleanup(self):
        """NET-2: a RegisterValuesChanged request may wait WS_SUBSCRIBE_REQUEST_TIMEOUT
        (30 s). The stale cleanup that runs after every received frame must use that
        request's own timeout, not 2 x the default (20 s), or it kills the subscribe."""
        from custom_components.evon import ws_client as ws_mod
        from custom_components.evon.const import WS_SUBSCRIBE_REQUEST_TIMEOUT

        client, sock = _connected_client()
        now = [1000.0]
        with patch.object(ws_mod.time, "monotonic", side_effect=lambda: now[0]):
            task = asyncio.create_task(client._do_subscribe([{"Instanceid": "L1", "Properties": ["IsOn"]}]))
            await asyncio.sleep(0)
            assert len(client._pending_requests) == 1
            # 25 s later a frame arrives (an event for another instance) -> cleanup runs.
            now[0] += WS_SUBSCRIBE_REQUEST_TIMEOUT - 5
            client._cleanup_stale_requests()
            assert len(client._pending_requests) == 1
            seq = next(iter(client._pending_requests))
            _reply(client, seq, None)
            assert await task is True

    @pytest.mark.asyncio
    async def test_resubscribe_retries_when_cleanup_fails_a_subscribe(self):
        """NET-2: even when the cleanup does fail a subscribe, _resubscribe must see an
        ordinary failure and retry, not die with CancelledError."""
        from custom_components.evon import ws_client as ws_mod

        client, _sock = _connected_client()
        client._subscriptions = [{"Instanceid": "L1", "Properties": ["IsOn"]}]
        now = [1000.0]
        with (
            patch.object(ws_mod.time, "monotonic", side_effect=lambda: now[0]),
            patch.object(ws_mod, "WS_RESUBSCRIBE_RETRY_DELAY", 0),
        ):
            task = asyncio.create_task(client._resubscribe())
            for _ in range(5):
                await asyncio.sleep(0)
            assert len(client._pending_requests) == 1
            now[0] += 1000  # way past any timeout
            client._cleanup_stale_requests()
            for _ in range(5):
                await asyncio.sleep(0)
            # retried: a new request is pending; answer it
            assert len(client._pending_requests) == 1
            _reply(client, next(iter(client._pending_requests)), None)
            await asyncio.wait_for(task, 1)
        assert not task.cancelled()

    async def test_pending_request_times_tracked_in_callback(self):
        """Test that _pending_request_times is cleaned up when callback arrives."""
        import time

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        loop = asyncio.get_event_loop()
        future = loop.create_future()
        client._pending_requests[10] = future
        client._pending_request_times[10] = time.monotonic()

        # Simulate callback arriving
        msg = json.dumps(["Callback", {"sequenceId": 10, "args": ["result"]}])
        client._handle_message(msg)

        assert 10 not in client._pending_requests
        assert 10 not in client._pending_request_times

    @pytest.mark.asyncio
    async def test_pending_request_times_cleared_on_disconnect(self):
        """disconnect() clears both pending maps and fails waiting requests with
        EvonWsConnectionLostError (sent, maybe executed), never with
        EvonWsNotConnectedError (which means "never sent", NET-1)."""
        from custom_components.evon.api import EvonWsConnectionLostError, EvonWsNotConnectedError

        if not isinstance(EvonWsNotConnectedError, type):
            pytest.skip("Requires real homeassistant package")

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        import time

        loop = asyncio.get_event_loop()
        future = loop.create_future()
        client._pending_requests[5] = future
        client._pending_request_times[5] = time.monotonic()

        await client.disconnect()

        assert len(client._pending_requests) == 0
        assert len(client._pending_request_times) == 0
        assert future.done()
        assert isinstance(future.exception(), EvonWsConnectionLostError)
        assert not isinstance(future.exception(), EvonWsNotConnectedError)


class TestEnergyStatsFailureEscalation:
    """Tests for energy statistics consecutive failure escalation."""

    def test_energy_stats_failure_counter_in_source(self):
        """Test that the failure counter is initialized in coordinator __init__."""
        from pathlib import Path

        src = Path(__file__).parent.parent / "custom_components" / "evon" / "coordinator" / "__init__.py"
        content = src.read_text()
        assert "_energy_stats_consecutive_failures = 0" in content
        assert "ENERGY_STATS_FAILURE_LOG_THRESHOLD" in content

    def test_energy_stats_failure_threshold_constant(self):
        """Test ENERGY_STATS_FAILURE_LOG_THRESHOLD is set correctly."""
        from custom_components.evon.const import ENERGY_STATS_FAILURE_LOG_THRESHOLD

        assert ENERGY_STATS_FAILURE_LOG_THRESHOLD == 3


class TestPeriodicStaleCleanup:
    """Tests for the periodic stale request cleanup task."""

    def test_cleanup_task_attribute_exists(self):
        """Test that _cleanup_task attribute is initialized to None."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )
        assert client._cleanup_task is None

    @pytest.mark.asyncio
    async def test_periodic_cleanup_calls_cleanup(self):
        """Test that _periodic_stale_cleanup calls _cleanup_stale_requests."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )
        client._running = True

        cleanup_count = 0
        original_cleanup = client._cleanup_stale_requests

        def mock_cleanup():
            nonlocal cleanup_count
            cleanup_count += 1
            original_cleanup()
            # Stop after first cleanup to avoid infinite loop
            client._running = False

        client._cleanup_stale_requests = mock_cleanup

        # Patch the sleep interval to be very short
        import custom_components.evon.ws_client as ws_module

        original_interval = ws_module._STALE_CLEANUP_INTERVAL
        ws_module._STALE_CLEANUP_INTERVAL = 0.01
        try:
            await client._periodic_stale_cleanup()
        finally:
            ws_module._STALE_CLEANUP_INTERVAL = original_interval

        assert cleanup_count == 1

    @pytest.mark.asyncio
    async def test_stop_cancels_cleanup_task(self):
        """Test that stop() cancels the cleanup task."""
        if not isinstance(EvonWsNotConnectedError, type):
            pytest.skip("Requires real homeassistant package")

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        # Create a mock cleanup task
        async def long_running():
            await asyncio.sleep(100)

        client._cleanup_task = asyncio.create_task(long_running())
        client._running = True

        await client.stop()

        assert client._cleanup_task is None

    @pytest.mark.asyncio
    async def test_disconnect_cancels_cleanup_task(self):
        """Test that disconnect() cancels the cleanup task."""
        if not isinstance(EvonWsNotConnectedError, type):
            pytest.skip("Requires real homeassistant package")

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        # Create a mock cleanup task
        async def long_running():
            await asyncio.sleep(100)

        client._cleanup_task = asyncio.create_task(long_running())

        await client.disconnect()

        assert client._cleanup_task is None

    def test_stale_cleanup_interval_constant(self):
        """Test _STALE_CLEANUP_INTERVAL is set to 15 seconds."""
        from custom_components.evon.ws_client import _STALE_CLEANUP_INTERVAL

        assert _STALE_CLEANUP_INTERVAL == 15.0


class TestSequenceIdValidation:
    """Tests for sequenceId type validation in _handle_message."""

    async def test_string_sequence_id_ignored(self):
        """Test that string sequenceId is rejected."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
        )

        # Set up a pending request with int key
        future = asyncio.get_event_loop().create_future()
        client._pending_requests[1] = future

        # Send callback with string sequenceId (should be ignored)
        message = json.dumps(["Callback", {"sequenceId": "1", "args": ["result"]}])
        client._handle_message(message)

        # Future should NOT be resolved since "1" != 1
        assert not future.done()
        assert 1 in client._pending_requests

    async def test_none_sequence_id_ignored(self):
        """Test that None sequenceId is rejected."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
        )

        future = asyncio.get_event_loop().create_future()
        client._pending_requests[1] = future

        message = json.dumps(["Callback", {"args": ["result"]}])
        client._handle_message(message)

        assert not future.done()

    async def test_float_sequence_id_ignored(self):
        """Test that float sequenceId is rejected."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
        )

        future = asyncio.get_event_loop().create_future()
        client._pending_requests[1] = future

        message = json.dumps(["Callback", {"sequenceId": 1.5, "args": ["result"]}])
        client._handle_message(message)

        assert not future.done()

    async def test_valid_int_sequence_id_accepted(self):
        """Test that valid int sequenceId is still accepted."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="test",
            password="test",
            session=MagicMock(),
        )

        future = asyncio.get_event_loop().create_future()
        client._pending_requests[42] = future

        message = json.dumps(["Callback", {"sequenceId": 42, "args": ["result_value"]}])
        client._handle_message(message)

        assert future.done()
        assert future.result() == "result_value"


class TestFireAndForgetErrorHandling:
    """Tests for fire-and-forget send error wrapping."""

    @pytest.mark.asyncio
    async def test_send_fire_and_forget_wraps_send_error(self):
        """Test that send_str errors are wrapped in EvonWsNotConnectedError."""
        if not isinstance(EvonWsNotConnectedError, type):
            pytest.skip("Requires real homeassistant package")

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        # Set up as connected
        mock_ws = MagicMock()
        mock_ws.closed = False
        mock_ws.send_str = AsyncMock(side_effect=ConnectionResetError("Connection lost"))
        client._ws = mock_ws
        client._connected = True

        with pytest.raises(EvonWsNotConnectedError, match="Failed to send fire-and-forget"):
            await client._send_fire_and_forget("TestMethod", [])

    @pytest.mark.asyncio
    async def test_send_fire_and_forget_success(self):
        """Test that fire-and-forget succeeds normally."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        mock_ws = MagicMock()
        mock_ws.closed = False
        mock_ws.send_str = AsyncMock()
        client._ws = mock_ws
        client._connected = True

        # Should not raise
        await client._send_fire_and_forget("TestMethod", ["arg1"])

        mock_ws.send_str.assert_called_once()

    @pytest.mark.asyncio
    async def test_send_fire_and_forget_not_connected(self):
        """Test that fire-and-forget raises when not connected."""
        if not isinstance(EvonWsNotConnectedError, type):
            pytest.skip("Requires real homeassistant package")

        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )

        with pytest.raises(EvonWsNotConnectedError):
            await client._send_fire_and_forget("TestMethod", [])


def _login_session(status=200, headers=None, raises=None):
    response = MagicMock()
    response.status = status
    response.headers = headers or {}
    context = MagicMock()
    if raises is not None:
        context.__aenter__ = AsyncMock(side_effect=raises)
    else:
        context.__aenter__ = AsyncMock(return_value=response)
    context.__aexit__ = AsyncMock(return_value=False)
    session = MagicMock()
    session.closed = False
    session.post = MagicMock(return_value=context)
    return session


class TestWsLogin:
    """The WebSocket's own HTTP login (decides whether the WS ever connects)."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("status", "headers", "expected"),
        [
            (200, {"x-elocs-token": "tok"}, "tok"),
            (302, {"x-elocs-token": "tok", "Location": "/"}, "tok"),  # redirect WITH token is a success
            (302, {"Location": "/login.html"}, None),  # bad credentials
            (302, {"Location": "/somewhere"}, None),  # redirect without token
            (500, {"x-elocs-token": "tok"}, None),  # non-200
            (200, {}, None),  # no token
        ],
        ids=["ok", "302-with-token", "302-to-login", "302-no-token", "500", "200-no-token"],
    )
    async def test_login_outcomes(self, status, headers, expected):
        client = EvonWsClient(host="http://192.168.1.100", username="u", password="p")
        session = _login_session(status, headers)
        client._session = session
        assert await client._login() == expected
        kwargs = session.post.call_args.kwargs
        assert kwargs["allow_redirects"] is False
        from custom_components.evon.const import DEFAULT_LOGIN_TIMEOUT

        assert kwargs["timeout"].total == DEFAULT_LOGIN_TIMEOUT

    @pytest.mark.asyncio
    async def test_login_client_error_returns_none(self):
        client = EvonWsClient(host="http://192.168.1.100", username="u", password="p")
        client._session = _login_session(raises=aiohttp.ClientError("refused"))
        assert await client._login() is None

    @pytest.mark.asyncio
    async def test_connect_without_token_returns_false(self):
        client = EvonWsClient(host="http://192.168.1.100", username="u", password="p")
        client._session = _login_session(302, {"Location": "/login.html"})
        assert await client.connect() is False
        client._session.ws_connect.assert_not_called()

    @pytest.mark.asyncio
    async def test_connect_after_stop_returns_false_without_login(self):
        client = EvonWsClient(host="http://192.168.1.100", username="u", password="p")
        client._session = _login_session(200, {"x-elocs-token": "tok"})
        await client.stop()
        assert await client.connect() is False
        client._session.post.assert_not_called()


class TestWsConnectTimeout:
    @pytest.mark.asyncio
    async def test_hanging_ws_connect_gives_up(self):
        """NET-17: a half-open TCP connect must not stall the reconnect loop for the
        session default (300 s); connect() gives up after WS_CONNECT_TIMEOUT."""
        from custom_components.evon import ws_client as ws_mod

        client = EvonWsClient(host="http://192.168.1.100", username="u", password="p")
        session = _login_session(200, {"x-elocs-token": "tok"})

        async def hang(*_a, **_k):
            await asyncio.sleep(10)

        session.ws_connect = MagicMock(side_effect=hang)
        client._session = session
        with patch.object(ws_mod, "WS_CONNECT_TIMEOUT", 0.05):
            assert await asyncio.wait_for(client.connect(), 2) is False
        assert isinstance(session.ws_connect.call_args.kwargs["timeout"], aiohttp.ClientWSTimeout)

    @pytest.mark.asyncio
    async def test_connect_failure_logs_a_warning_without_traceback(self, caplog):
        """NET-18: a failed reconnect (every few seconds during an outage) is a WARNING
        without traceback; the traceback stays at DEBUG."""
        client = EvonWsClient(host="http://192.168.1.100", username="u", password="p")
        session = _login_session(200, {"x-elocs-token": "tok"})
        session.ws_connect = AsyncMock(side_effect=aiohttp.ClientConnectionError("refused"))
        client._session = session
        with caplog.at_level(logging.INFO, logger="custom_components.evon.ws_client"):
            assert await client.connect() is False
        records = [r for r in caplog.records if r.name == "custom_components.evon.ws_client"]
        assert not [r for r in records if r.levelno >= logging.ERROR]
        warnings = [r for r in records if r.levelno == logging.WARNING]
        assert warnings and all(r.exc_info is None for r in warnings)


class TestResubscribeCopy:
    @pytest.mark.asyncio
    async def test_resubscribe_sends_a_snapshot_of_the_subscriptions(self):
        """A concurrent unsubscribe (which rebinds/prunes _subscriptions) must not
        change the list already handed to the subscribe request."""
        client = EvonWsClient(host="http://192.168.1.100", username="u", password="p")
        client._subscriptions = [{"Instanceid": "L1", "Properties": ["IsOn"]}]
        seen = []

        async def do_subscribe(subs):
            seen.append(subs)
            return True

        client._do_subscribe = do_subscribe
        await client._resubscribe()
        assert seen[0] == [{"Instanceid": "L1", "Properties": ["IsOn"]}]
        assert seen[0] is not client._subscriptions


class TestUnsubscribeConnected:
    @pytest.mark.asyncio
    async def test_unsubscribe_sends_register_false(self):
        client, _sock = _connected_client()
        client._subscriptions = [{"Instanceid": "L1", "Properties": ["IsOn"]}, {"Instanceid": "L2", "Properties": []}]
        client._send_request = AsyncMock(return_value=None)
        await client.unsubscribe_instances(["L1"])
        client._send_request.assert_awaited_once_with(
            "RegisterValuesChanged", [False, [{"Instanceid": "L1", "Properties": []}], False, False]
        )
        assert [s["Instanceid"] for s in client._subscriptions] == ["L2"]

    @pytest.mark.asyncio
    async def test_unsubscribe_failure_is_logged_not_raised(self, caplog):
        from custom_components.evon.api import EvonWsTimeoutError

        client, _sock = _connected_client()
        client._send_request = AsyncMock(side_effect=EvonWsTimeoutError("t"))
        with caplog.at_level(logging.ERROR):
            await client.unsubscribe_instances(["L1"])
        assert "Failed to unsubscribe" in caplog.text


class TestWsClientMetrics:
    """Tests for WebSocket client metrics tracking."""

    def test_initial_metrics(self):
        """New client should have zero metrics."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )
        assert client.reconnect_count == 0
        assert client.messages_received == 0
        assert client.requests_sent == 0
        assert client.last_error is None
        assert client.avg_response_time_ms is None
        assert client.connection_uptime == 0.0

    @pytest.mark.asyncio
    async def test_reconnect_count_and_uptime_through_run_loop(self):
        """The first handshake is a connect, every later one a reconnect (driven through
        the real _run_loop and handshake, not by setting the counters)."""
        client = EvonWsClient(host="http://192.168.1.100", username="user", password="pass")
        connects = 0

        async def fake_connect():
            nonlocal connects
            connects += 1
            sock = MagicMock()
            sock.closed = False
            sock.close = AsyncMock()
            frames = [_frame(aiohttp.WSMsgType.TEXT, '["Connected"]'), _frame(aiohttp.WSMsgType.CLOSE, 1000)]
            if connects >= 3:
                client._running = False
            sock.receive = AsyncMock(side_effect=frames)
            client._ws = sock
            return True

        client.connect = fake_connect
        with patch("custom_components.evon.ws_client.asyncio.sleep", AsyncMock()):
            client._running = True
            await asyncio.wait_for(client._run_loop(), 2)
        if client._cleanup_task:
            client._cleanup_task.cancel()

        assert connects == 3
        assert client.reconnect_count == 2
        assert client._connected_at > 0

    def test_avg_response_time_none_when_empty(self):
        """avg_response_time_ms should be None when no responses tracked."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )
        assert client.avg_response_time_ms is None

    def test_avg_response_time_calculated(self):
        """avg_response_time_ms should be mean of response times."""
        client = EvonWsClient(
            host="http://192.168.1.100",
            username="user",
            password="pass",
        )
        client._response_times.extend([10.0, 20.0, 30.0])
        assert client.avg_response_time_ms == pytest.approx(20.0)


class TestRemoteRelayHostDerivedFromConstant:
    """Remote relay URLs must come from EVON_REMOTE_HOST (const.py), not literals.

    evon Smart Home is now Schrack Smart Building; if the relay ever moves off
    my.evon-smarthome.com it must be a one-line change in const.py.
    """

    def test_remote_urls_follow_evon_remote_host(self, monkeypatch):
        from custom_components.evon import ws_client as ws_module

        monkeypatch.setattr(ws_module, "EVON_REMOTE_HOST", "https://relay.example.test")
        client = EvonWsClient(
            host="",
            username="test@example.com",
            password="testpass",
            session=MagicMock(),
            is_remote=True,
            engine_id="ABC123",
        )
        assert client._host == "https://relay.example.test"
        assert client._ws_host == "wss://relay.example.test/"

    def test_no_relay_url_literals_in_ws_client(self):
        import ast
        import inspect
        from urllib.parse import urlsplit

        from custom_components.evon import ws_client as ws_module
        from custom_components.evon.const import EVON_REMOTE_HOST

        relay_host = urlsplit(EVON_REMOTE_HOST).hostname
        assert relay_host
        tree = ast.parse(inspect.getsource(ws_module))
        url_literals = [
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value.startswith(("http://", "https://", "ws://", "wss://"))
            and urlsplit(node.value).hostname == relay_host
        ]
        assert url_literals == []


class TestRemoteConnectionPaths:
    """The relay (remote) branches of connect() and _login()."""

    def _remote_client(self):
        return EvonWsClient(
            host="",
            username="user@example.com",
            password="pass",
            session=MagicMock(),
            is_remote=True,
            engine_id="ABC123",
        )

    @pytest.mark.asyncio
    async def test_connect_remote_uses_relay_url_origin_and_relay_cookie(self):
        from custom_components.evon.const import EVON_REMOTE_HOST

        client = self._remote_client()
        mock_session = MagicMock()
        mock_session.ws_connect = AsyncMock(return_value=AsyncMock())
        with (
            patch.object(client, "_login", AsyncMock(return_value="tok")),
            patch.object(client, "_get_valid_session", return_value=mock_session),
        ):
            assert await client.connect()

        args, kwargs = mock_session.ws_connect.call_args
        assert args[0] == EVON_REMOTE_HOST.replace("https://", "wss://") + "/"
        assert kwargs["headers"]["Origin"] == EVON_REMOTE_HOST
        assert "x-elocs-isrelay=true" in kwargs["headers"]["Cookie"]
        assert "token=tok" in kwargs["headers"]["Cookie"]

    @pytest.mark.asyncio
    async def test_login_remote_posts_to_relay_root_with_relay_headers(self):
        from custom_components.evon.const import EVON_REMOTE_HOST

        client = self._remote_client()
        response = MagicMock()
        response.status = 200
        response.headers = {"x-elocs-token": "tok"}
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=response)
        context.__aexit__ = AsyncMock(return_value=False)
        mock_session = MagicMock()
        mock_session.post = MagicMock(return_value=context)

        with patch.object(client, "_get_valid_session", return_value=mock_session):
            assert await client._login() == "tok"

        args, kwargs = mock_session.post.call_args
        assert args[0] == f"{EVON_REMOTE_HOST}/login"  # root login, not /{engine_id}/login
        assert kwargs["headers"]["x-elocs-relayid"] == "ABC123"
        assert kwargs["headers"]["x-elocs-sessionlogin"] == "true"
        assert kwargs["headers"]["X-Requested-With"] == "XMLHttpRequest"
        assert kwargs["allow_redirects"] is False


class TestCallMethodChecked:
    """call_method_checked sends like call_method but lets failures propagate, so a
    caller can tell 'never sent' from 'sent, no reply' (needed for the door opener)."""

    @pytest.mark.asyncio
    async def test_propagates_timeout(self):
        from custom_components.evon.api import EvonWsTimeoutError
        from custom_components.evon.ws_client import EvonWsClient

        client = EvonWsClient.__new__(EvonWsClient)
        client._send_request = AsyncMock(side_effect=EvonWsTimeoutError("Request timeout: CallMethod"))

        with pytest.raises(EvonWsTimeoutError):
            await client.call_method_checked("Intercom2N1000", "SwitchOnFor", ["2"])

        client._send_request.assert_awaited_once_with("CallMethod", ["Intercom2N1000.SwitchOnFor", ["2"]])


def _connected_client():
    """A real EvonWsClient wired to a mock socket that records sent frames."""
    client = EvonWsClient(host="http://192.168.1.100", username="user", password="pass")
    sock = MagicMock()
    sock.closed = False
    sock.close = AsyncMock()
    sock.send_str = AsyncMock()
    client._ws = sock
    client._connected = True
    return client, sock


def _reply(client, sequence_id, value):
    client._handle_message(json.dumps(["Callback", {"sequenceId": sequence_id, "args": [value]}]))


def _sent_frames(sock):
    return [json.loads(c.args[0]) for c in sock.send_str.await_args_list]


class TestSendRequestBody:
    """The real _send_request: framing, sequencing, reply matching and cleanup."""

    @pytest.mark.asyncio
    async def test_frame_shape_and_increasing_sequence_ids(self):
        client, sock = _connected_client()
        client._sequence_id = 7

        t1 = asyncio.create_task(client._send_request("CallMethod", ["X.Open", []]))
        t2 = asyncio.create_task(client._send_request("SetValue", ["X.IsCool", True]))
        await asyncio.sleep(0)
        assert _sent_frames(sock) == [
            {
                "methodName": "CallWithReturn",
                "request": {"args": ["X.Open", []], "methodName": "CallMethod", "sequenceId": 7},
            },
            {
                "methodName": "CallWithReturn",
                "request": {"args": ["X.IsCool", True], "methodName": "SetValue", "sequenceId": 8},
            },
        ]
        # Replies are matched by sequence id, not by order of arrival.
        _reply(client, 8, "b")
        _reply(client, 7, "a")
        assert await t1 == "a"
        assert await t2 == "b"
        assert client.requests_sent == 2
        assert client.avg_response_time_ms is not None
        assert client._pending_requests == {}
        assert client._pending_request_times == {}

    @pytest.mark.asyncio
    async def test_timeout_raises_and_clears_pending(self):
        from custom_components.evon.api import EvonWsTimeoutError

        client, sock = _connected_client()
        with pytest.raises(EvonWsTimeoutError, match="CallMethod"):
            await client._send_request("CallMethod", ["X.Open", []], request_timeout=0.01)
        sock.send_str.assert_awaited_once()
        assert client._pending_requests == {}
        assert client._pending_request_times == {}

    @pytest.mark.asyncio
    async def test_cancel_clears_pending(self):
        client, _sock = _connected_client()
        task = asyncio.create_task(client._send_request("CallMethod", ["X.Open", []]))
        await asyncio.sleep(0)
        assert len(client._pending_requests) == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert client._pending_requests == {}
        assert client._pending_request_times == {}

    @pytest.mark.asyncio
    async def test_closed_socket_is_not_connected_and_sends_nothing(self):
        client, sock = _connected_client()
        sock.closed = True
        with pytest.raises(EvonWsNotConnectedError):
            await client._send_request("CallMethod", ["X.Open", []])
        sock.send_str.assert_not_awaited()
        assert client._pending_requests == {}

    @pytest.mark.asyncio
    async def test_send_failure_is_reported_as_not_connected(self):
        """NET-10: when send_str itself raises, the frame never left, so the error must
        be EvonWsNotConnectedError (callers may then safely use HTTP) and nothing stays
        pending."""
        client, sock = _connected_client()
        sock.send_str.side_effect = aiohttp.ClientConnectionResetError("Cannot write to closing transport")
        with pytest.raises(EvonWsNotConnectedError):
            await client._send_request("CallMethod", ["X.Open", []])
        assert client._pending_requests == {}
        assert client._pending_request_times == {}


def _frame(msg_type, data=None):
    msg = MagicMock()
    msg.type = msg_type
    msg.data = data
    return msg


def _client_receiving(*frames, on_connection_state=None):
    client = EvonWsClient(
        host="http://192.168.1.100",
        username="user",
        password="pass",
        on_connection_state=on_connection_state,
    )
    sock = MagicMock()
    sock.closed = False
    sock.close = AsyncMock()
    sock.receive = AsyncMock(side_effect=list(frames))
    sock.exception = MagicMock(return_value=RuntimeError("boom"))
    client._ws = sock
    return client, sock


class TestWaitForConnectedReal:
    """The real Connected handshake (previously always mocked)."""

    @pytest.mark.asyncio
    async def test_connected_frame_marks_connected_and_notifies_once(self):
        states = []
        client, sock = _client_receiving(
            _frame(aiohttp.WSMsgType.TEXT, '["Connected"]'), on_connection_state=states.append
        )
        await client._wait_for_connected()
        assert client._connected is True
        assert client.is_connected
        assert client._connected_at > 0
        assert states == [True]
        sock.close.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_raising_state_callback_keeps_the_connection(self):
        """NET-9: a consumer bug in the state callback must not tear down a healthy
        connection (disconnect() guards the same callback)."""

        def bad_callback(_connected):
            raise ValueError("consumer bug")

        client, sock = _client_receiving(
            _frame(aiohttp.WSMsgType.TEXT, '["Connected"]'), on_connection_state=bad_callback
        )
        await client._wait_for_connected()
        assert client.is_connected
        sock.close.assert_not_awaited()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "frame",
        [
            _frame(aiohttp.WSMsgType.TEXT, '["Event", {}]'),
            _frame(aiohttp.WSMsgType.ERROR, None),
            _frame(aiohttp.WSMsgType.CLOSE, 1006),
        ],
        ids=["unexpected-first-frame", "error-frame", "close-frame"],
    )
    async def test_bad_first_frame_disconnects(self, frame):
        states = []
        client, sock = _client_receiving(frame, on_connection_state=states.append)
        await client._wait_for_connected()
        assert client._connected is False
        assert client._ws is None
        sock.close.assert_awaited_once()
        assert states == []  # never reported connected

    @pytest.mark.asyncio
    async def test_handshake_timeout_disconnects(self):
        client, sock = _client_receiving(TimeoutError())
        await client._wait_for_connected()
        assert client._connected is False
        assert client._ws is None
        sock.close.assert_awaited_once()


class TestHandleMessagesDispatch:
    """_handle_messages: TEXT frames are counted and dispatched, ERROR disconnects."""

    @pytest.mark.asyncio
    async def test_text_frame_is_counted_and_dispatched(self):
        received = []
        client, _sock = _client_receiving(
            _frame(
                aiohttp.WSMsgType.TEXT,
                json.dumps(
                    [
                        "Event",
                        {
                            "methodName": "ValuesChanged",
                            "args": [{"table": {"Light1.IsOn": {"value": {"Value": True}}}}],
                        },
                    ]
                ),
            )
        )
        client._connected = True
        client._on_values_changed = lambda iid, props: received.append((iid, props))
        await client._handle_messages()
        assert client.messages_received == 1
        assert received == [("Light1", {"IsOn": True})]
        assert client.is_connected

    @pytest.mark.asyncio
    async def test_error_frame_disconnects(self):
        states = []
        client, sock = _client_receiving(_frame(aiohttp.WSMsgType.ERROR, None), on_connection_state=states.append)
        client._connected = True
        await client._handle_messages()
        assert not client.is_connected
        sock.close.assert_awaited_once()
        assert states == [False]


class TestValuesChangedMalformedEntries:
    @pytest.mark.asyncio
    async def test_malformed_entry_does_not_drop_valid_updates(self):
        """NET-16: one bad entry (not a dict, or value null) must not lose the valid
        updates for other instances in the same ValuesChanged table."""
        received = {}
        client = EvonWsClient(host="http://192.168.1.100", username="u", password="p")
        client._on_values_changed = lambda iid, props: received.setdefault(iid, {}).update(props)
        client._handle_values_changed(
            [
                {
                    "table": {
                        "Bad1.IsOn": "not-a-dict",
                        "Bad2.IsOn": {"value": None},
                        "Light1.IsOn": {"value": {"Value": True}},
                        "Blind1.Position": {"value": {"Value": 40}},
                    }
                }
            ]
        )
        assert received["Light1"] == {"IsOn": True}
        assert received["Blind1"] == {"Position": 40}
        assert "Bad1" not in received


class TestSubscriptionListSkipsTemplates:
    def test_unnamed_instances_are_not_subscribed(self):
        """NET-11: unnamed instances are class templates (same rule as the poll's
        select_instances_for_detail_fetch); subscribing them only bloats the
        RegisterValuesChanged reply on a controller that works serially."""
        subs = build_subscription_list(
            [
                {"ID": "Light1", "ClassName": "SmartCOM.Light.LightDim", "Name": "Kitchen"},
                {"ID": "SmartCOM.Light.LightDim", "ClassName": "SmartCOM.Light.LightDim", "Name": ""},
                {"ID": "Light2", "ClassName": "SmartCOM.Light.LightDim"},
            ]
        )
        assert [s["Instanceid"] for s in subs] == ["Light1"]


class TestCallMethodFireAndForgetReal:
    @pytest.mark.asyncio
    async def test_fire_and_forget_sends_and_waits_for_nothing(self):
        """Climate presets send no MethodReturn: call_method(fire_and_forget=True)
        returns True as soon as the frame is written and leaves nothing pending."""
        client, sock = _connected_client()
        assert await client.call_method("Climate1", "WriteDayMode", [], fire_and_forget=True) is True
        frame = _sent_frames(sock)[0]
        assert frame["request"]["methodName"] == "CallMethod"
        assert frame["request"]["args"] == ["Climate1.WriteDayMode", []]
        assert client._pending_requests == {}

    @pytest.mark.asyncio
    async def test_fire_and_forget_send_failure_returns_false(self):
        client, sock = _connected_client()
        sock.send_str.side_effect = aiohttp.ClientConnectionResetError("closing")
        assert await client.call_method("Climate1", "WriteDayMode", [], fire_and_forget=True) is False
