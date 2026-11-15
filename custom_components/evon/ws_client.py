"""WebSocket client for Evon Smart Home real-time updates."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable
import contextlib
import json
import logging
import random
import time
from typing import Any

import aiohttp

from .api import (
    EvonWsConnectionLostError,
    EvonWsError,
    EvonWsNotConnectedError,
    EvonWsTimeoutError,
    encode_password,
)
from .const import (
    DEFAULT_LOGIN_TIMEOUT,
    DEFAULT_WS_RECONNECT_DELAY,
    EVON_REMOTE_HOST,
    WS_CLOSE_TIMEOUT,
    WS_CONNECT_TIMEOUT,
    WS_DEFAULT_REQUEST_TIMEOUT,
    WS_HEARTBEAT_INTERVAL,
    WS_LOG_MESSAGE_TRUNCATE,
    WS_MAX_PENDING_REQUESTS,
    WS_PROTOCOL,
    WS_RECONNECT_JITTER,
    WS_RECONNECT_MAX_DELAY,
    WS_RESUBSCRIBE_MAX_ATTEMPTS,
    WS_RESUBSCRIBE_RETRY_DELAY,
    WS_STABLE_CONNECTION_SECONDS,
    WS_SUBSCRIBE_REQUEST_TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)

# Interval for periodic stale request cleanup (seconds)
_STALE_CLEANUP_INTERVAL = 15.0

# WebSocket message types
WS_MSG_CONNECTED = "Connected"
WS_MSG_CALLBACK = "Callback"
WS_MSG_EVENT = "Event"


def _calculate_reconnect_delay(base_delay: float, max_delay: float) -> float:
    """Calculate reconnect delay with jitter.

    Args:
        base_delay: The base delay in seconds.
        max_delay: The maximum delay in seconds.

    Returns:
        The delay with random jitter applied (±25% of base).
    """
    # Apply jitter: randomly adjust delay by ±25%
    jitter = base_delay * WS_RECONNECT_JITTER * (2 * random.random() - 1)
    delay = base_delay + jitter
    # Clamp to valid range
    return max(1.0, min(delay, max_delay))


class EvonWsClient:
    """WebSocket client for real-time updates from Evon Smart Home."""

    def __init__(
        self,
        host: str,
        username: str,
        password: str,
        session: aiohttp.ClientSession | None = None,
        on_values_changed: Callable[[str, dict[str, Any]], None] | None = None,
        on_connection_state: Callable[[bool], None] | None = None,
        is_remote: bool = False,
        engine_id: str | None = None,
        get_session: Callable[[], aiohttp.ClientSession] | None = None,
    ) -> None:
        """Initialize the WebSocket client.

        Args:
            host: The Evon system URL (e.g., http://192.168.1.100) or remote host
            username: The username for authentication
            password: The password (plain text, will be encoded)
            session: The aiohttp client session (deprecated, use get_session)
            on_values_changed: Callback for ValuesChanged events (instance_id, properties)
            on_connection_state: Callback for connection state changes (connected: bool)
            is_remote: Whether this is a remote connection via my.evon-smarthome.com
            engine_id: The engine ID for remote connections
            get_session: Callback to get a fresh aiohttp session (preferred over session)
        """
        self._is_remote = is_remote
        self._engine_id = engine_id

        if is_remote:
            # Remote WebSocket connects to the relay (EVON_REMOTE_HOST, const.py)
            self._host = EVON_REMOTE_HOST
            self._ws_host = EVON_REMOTE_HOST.replace("https://", "wss://") + "/"
        else:
            # Local WebSocket
            self._host = host.rstrip("/")
            self._ws_host = self._host.replace("http://", "ws://").replace("https://", "wss://")

        self._username = username
        self._password: str | None = encode_password(username, password)
        self._session = session
        self._get_session = get_session
        self._on_values_changed = on_values_changed
        # Subscribe requests with getInitialValues=True still awaiting their reply.
        # The controller pushes the current values of every subscribed property
        # before it answers, so ValuesChanged events received meanwhile are a
        # snapshot, not changes (see receiving_initial_values).
        self._initial_value_requests = 0
        self._on_connection_state = on_connection_state

        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._token: str | None = None
        self._sequence_id = 1
        self._connected = False
        self._running = False
        self._reconnect_delay = DEFAULT_WS_RECONNECT_DELAY
        # Backoff in force before the last successful handshake, restored when that
        # connection drops again before WS_STABLE_CONNECTION_SECONDS (NET-3).
        self._backoff_before_connect: float = DEFAULT_WS_RECONNECT_DELAY
        self._message_task: asyncio.Task | None = None
        self._resubscribe_task: asyncio.Task | None = None
        self._cleanup_task: asyncio.Task | None = None
        self._pending_requests: dict[int, asyncio.Future] = {}
        self._pending_request_times: dict[int, float] = {}
        # Per-request timeout, so the stale cleanup never fails a request (e.g. a 30 s
        # subscribe) before its own timer would have.
        self._pending_request_timeouts: dict[int, float] = {}
        self._subscriptions: list[dict[str, Any]] = []

        # Connection quality metrics
        self._connected_at: float = 0.0
        self._reconnect_count: int = 0
        self._messages_received: int = 0
        self._requests_sent: int = 0
        self._last_error: str | None = None
        self._response_times: deque[float] = deque(maxlen=100)
        self._has_connected_once: bool = False

    @property
    def receiving_initial_values(self) -> bool:
        """Return True while a subscription's initial-value snapshot is arriving.

        Read synchronously from the on_values_changed callback: True means the
        values are the current state pushed for a (re)subscribe, not a change.
        """
        return self._initial_value_requests > 0

    @property
    def is_connected(self) -> bool:
        """Return whether the WebSocket is connected."""
        return self._connected and self._ws is not None and not self._ws.closed

    @property
    def reconnect_count(self) -> int:
        """Return total number of reconnections."""
        return self._reconnect_count

    @property
    def messages_received(self) -> int:
        """Return total WebSocket messages received."""
        return self._messages_received

    @property
    def requests_sent(self) -> int:
        """Return total WebSocket requests sent."""
        return self._requests_sent

    @property
    def last_error(self) -> str | None:
        """Return last error message."""
        return self._last_error

    @property
    def avg_response_time_ms(self) -> float | None:
        """Return average response time in milliseconds."""
        if not self._response_times:
            return None
        return sum(self._response_times) / len(self._response_times)

    @property
    def connection_uptime(self) -> float:
        """Return seconds since connection established."""
        if not self._connected or self._connected_at == 0.0:
            return 0.0
        return time.monotonic() - self._connected_at

    @property
    def pending_request_count(self) -> int:
        """Return number of pending WebSocket requests."""
        return len(self._pending_requests)

    def _get_valid_session(self) -> aiohttp.ClientSession:
        """Get a valid (non-closed) aiohttp session.

        Returns:
            A valid aiohttp session.

        Raises:
            RuntimeError: If no valid session is available.
        """
        # If we have a session factory, use it to get a fresh session if needed
        if self._get_session is not None:
            # Always get fresh session from callback if available
            session = self._get_session()
            if session is not None and not session.closed:
                self._session = session
                return session

        # Fall back to stored session
        if self._session is not None and not self._session.closed:
            return self._session

        if self._get_session is None:
            raise RuntimeError("Session is closed and no session factory available")
        raise RuntimeError(
            "Session is closed and the session factory returned no open session "
            "(Home Assistant's shared aiohttp session is closed, e.g. during shutdown)"
        )

    async def connect(self) -> bool:
        """Connect to the WebSocket server.

        Returns:
            True if connection successful, False otherwise.
        """
        if self.is_connected:
            return True

        if self._password is None:
            _LOGGER.error("Cannot connect: credentials cleared after stop()")
            return False

        # Reset sequence ID on each connection to avoid stale counters
        self._sequence_id = 1

        try:
            # Get authentication token via HTTP login
            self._token = await self._login()
            if not self._token:
                _LOGGER.error("Failed to obtain authentication token for WebSocket")
                return False

            # Connect to WebSocket
            _LOGGER.debug(
                "Connecting WebSocket to %s (remote=%s)",
                self._ws_host,
                self._is_remote,
            )

            # Build cookie based on connection type
            if self._is_remote:
                cookie = f"token={self._token}; x-elocs-isrelay=true; x-elocs-token_in_cookie_only=0"
                origin = EVON_REMOTE_HOST
            else:
                cookie = f"token={self._token}; x-elocs-isrelay=false; x-elocs-token_in_cookie_only=0"
                origin = self._host

            session = self._get_valid_session()
            # Bound the opening handshake: without it a half-open TCP connect falls
            # back to the session default (300 s) and stalls the reconnect loop.
            async with asyncio.timeout(WS_CONNECT_TIMEOUT):
                self._ws = await session.ws_connect(
                    self._ws_host,
                    protocols=[WS_PROTOCOL],
                    headers={
                        "Origin": origin,
                        "Cookie": cookie,
                    },
                    heartbeat=WS_HEARTBEAT_INTERVAL,
                    timeout=aiohttp.ClientWSTimeout(ws_close=WS_CLOSE_TIMEOUT),
                )

            _LOGGER.debug(
                "WebSocket connection established to %s, protocol=%s",
                self._ws_host,
                self._ws.protocol if self._ws else None,
            )
            return True

        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            # Routine during an outage (retried every few seconds): no traceback
            # at WARNING; it stays available at DEBUG.
            _LOGGER.warning("WebSocket connection failed: %r", err)
            _LOGGER.debug("WebSocket connection failure details", exc_info=True)
            return False
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.error("Unexpected error during WebSocket connection: %s", err, exc_info=True)
            return False

    async def _login(self) -> str | None:
        """Login via HTTP to get authentication token.

        Returns:
            The authentication token or None if login failed.
        """
        try:
            # Build headers based on connection type
            headers = {
                "x-elocs-username": self._username,
                "x-elocs-password": self._password,
            }

            if self._is_remote and self._engine_id:
                # Remote login requires additional headers
                headers["x-elocs-relayid"] = self._engine_id
                headers["x-elocs-sessionlogin"] = "true"
                headers["X-Requested-With"] = "XMLHttpRequest"
                login_url = f"{EVON_REMOTE_HOST}/login"
            else:
                login_url = f"{self._host}/login"

            session = self._get_valid_session()
            login_timeout = aiohttp.ClientTimeout(total=DEFAULT_LOGIN_TIMEOUT)
            async with session.post(
                login_url,
                headers=headers,
                allow_redirects=False,
                timeout=login_timeout,
            ) as response:
                _LOGGER.debug(
                    "WebSocket login response: status=%s",
                    response.status,
                )

                # Token can be in headers regardless of status code
                token = response.headers.get("x-elocs-token")

                if response.status == 302:
                    location = response.headers.get("Location", "")
                    if "login" in location.lower() and not token:
                        _LOGGER.error("WebSocket login failed: Invalid credentials")
                        return None
                    # Redirect with token is OK (common for successful login)
                    if token:
                        return token
                    _LOGGER.error("WebSocket login failed: Redirect without token")
                    return None

                if response.status != 200:
                    _LOGGER.error("WebSocket login failed: %s", response.status)
                    return None

                if not token:
                    _LOGGER.error("No token received from login")
                    return None

                return token

        except aiohttp.ClientError as err:
            _LOGGER.error("HTTP login failed: %s", err)
            return None

    async def start(self) -> None:
        """Start the WebSocket client with automatic reconnection."""
        if self._running:
            return

        self._running = True
        self._message_task = asyncio.create_task(self._run_loop())

    async def stop(self) -> None:
        """Stop the WebSocket client and disconnect."""
        self._running = False

        # Cancel the message loop task
        if self._message_task:
            self._message_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._message_task
            self._message_task = None

        # Cancel the periodic cleanup task
        if self._cleanup_task and not self._cleanup_task.done():
            self._cleanup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._cleanup_task
            self._cleanup_task = None

        # Close the WebSocket
        await self.disconnect()

        # Clear subscriptions and sensitive credentials since we're fully stopping
        self._subscriptions.clear()
        self._password = None
        _LOGGER.debug("WebSocket client stopped and subscriptions cleared")

    async def disconnect(self) -> None:
        """Disconnect from the WebSocket server."""
        # Clear token first to prevent stale auth on any in-flight requests
        self._token = None

        # Cancel any pending resubscribe task
        if self._resubscribe_task and not self._resubscribe_task.done():
            self._resubscribe_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._resubscribe_task
            self._resubscribe_task = None

        # Cancel periodic cleanup task
        if self._cleanup_task and not self._cleanup_task.done():
            self._cleanup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._cleanup_task
            self._cleanup_task = None

        # Reject pending requests before closing connection to ensure proper error
        # handling. These frames were (or may have been) sent already: report a lost
        # connection, not "not connected", so callers never re-send a non-idempotent
        # command (the door opener) over HTTP.
        pending = list(self._pending_requests.items())
        self._pending_requests.clear()
        self._pending_request_times.clear()
        self._pending_request_timeouts.clear()
        for seq_id, future in pending:
            if not future.done():
                future.set_exception(EvonWsConnectionLostError("WebSocket disconnected while waiting for the reply"))
            _LOGGER.debug("Rejected pending request: seq=%s", seq_id)

        # Close WebSocket connection
        if self._ws and not self._ws.closed:
            try:
                await self._ws.close()
            except Exception as err:
                _LOGGER.debug("Error closing WebSocket: %s", err)
        self._ws = None

        # Notify connection state change
        if self._connected:
            self._connected = False
            if self._on_connection_state:
                try:
                    self._on_connection_state(False)
                except Exception as err:
                    _LOGGER.warning("Error in connection state callback: %s", err, exc_info=True)

    async def _run_loop(self) -> None:
        """Main loop for handling messages and reconnection."""
        while self._running:
            try:
                # Connect if not connected
                if not self.is_connected:
                    if await self.connect():
                        # Start message handler and wait for Connected message
                        _LOGGER.debug("WS connect OK, waiting for Connected message")
                        await self._wait_for_connected()
                        _LOGGER.debug("WS _wait_for_connected done, _connected=%s", self._connected)

                        if not self._connected:
                            # Transport connected but the Connected handshake did not
                            # complete (timeout, early close, or unexpected first frame).
                            # _wait_for_connected() already called disconnect(). Apply
                            # backoff here and retry: without it the loop would fall through
                            # to _handle_messages() (an instant no-op with _ws=None) and
                            # re-enter connect() with no delay, hammering the controller
                            # with login + ws_connect at network speed.
                            delay = _calculate_reconnect_delay(self._reconnect_delay, WS_RECONNECT_MAX_DELAY)
                            _LOGGER.warning(
                                "WebSocket handshake failed; reconnecting in %.1f seconds (base: %d)",
                                delay,
                                self._reconnect_delay,
                            )
                            await asyncio.sleep(delay)
                            self._reconnect_delay = min(
                                self._reconnect_delay * 2,
                                WS_RECONNECT_MAX_DELAY,
                            )
                            continue

                        # Handshake confirmed — only now is it safe to count this as a
                        # successful (re)connection and reset the backoff to default.
                        if self._has_connected_once:
                            self._reconnect_count += 1
                        self._has_connected_once = True
                        self._backoff_before_connect = self._reconnect_delay
                        self._reconnect_delay = DEFAULT_WS_RECONNECT_DELAY
                        # Start periodic stale request cleanup
                        if not self._cleanup_task or self._cleanup_task.done():
                            self._cleanup_task = asyncio.create_task(self._periodic_stale_cleanup())
                        # Resubscribe after connection is established and message loop can process responses
                        if self._subscriptions:
                            _LOGGER.debug("WS scheduling resubscription for %d instances", len(self._subscriptions))
                            self._resubscribe_task = asyncio.create_task(self._resubscribe())
                    else:
                        # Connection failed, wait before retry with jitter
                        delay = _calculate_reconnect_delay(self._reconnect_delay, WS_RECONNECT_MAX_DELAY)
                        _LOGGER.debug(
                            "WebSocket reconnecting in %.1f seconds (base: %d)",
                            delay,
                            self._reconnect_delay,
                        )
                        await asyncio.sleep(delay)
                        # Exponential backoff (without jitter, jitter applied at sleep time)
                        self._reconnect_delay = min(
                            self._reconnect_delay * 2,
                            WS_RECONNECT_MAX_DELAY,
                        )
                        continue

                # Handle messages
                _LOGGER.debug("WS entering _handle_messages, is_connected=%s", self.is_connected)
                await self._handle_messages()

                if not self.is_connected and self._running:
                    # The server closed the session (CLOSE/ERROR frame) after a good
                    # handshake. Without a pause the loop would log in and reconnect
                    # at network speed against a relay/controller that keeps dropping
                    # sessions. A connection that lasted resets the backoff; a quick
                    # drop continues the backoff from before the handshake.
                    uptime = time.monotonic() - self._connected_at
                    if uptime >= WS_STABLE_CONNECTION_SECONDS:
                        base = DEFAULT_WS_RECONNECT_DELAY
                    else:
                        base = max(self._backoff_before_connect, self._reconnect_delay)
                    delay = _calculate_reconnect_delay(base, WS_RECONNECT_MAX_DELAY)
                    _LOGGER.warning(
                        "WebSocket closed by the server after %.0f s; reconnecting in %.1f seconds",
                        uptime,
                        delay,
                    )
                    await asyncio.sleep(delay)
                    self._reconnect_delay = min(base * 2, WS_RECONNECT_MAX_DELAY)

            except asyncio.CancelledError:
                break
            except (aiohttp.ClientError, TimeoutError, OSError) as err:
                self._last_error = str(err)
                _LOGGER.error("WebSocket loop error: %s", err, exc_info=True)
                await self.disconnect()
                if self._running:
                    delay = _calculate_reconnect_delay(self._reconnect_delay, WS_RECONNECT_MAX_DELAY)
                    await asyncio.sleep(delay)
                    self._reconnect_delay = min(
                        self._reconnect_delay * 2,
                        WS_RECONNECT_MAX_DELAY,
                    )
            except Exception as err:  # pylint: disable=broad-except
                self._last_error = str(err)
                _LOGGER.error("Unexpected WebSocket loop error: %s", err, exc_info=True)
                await self.disconnect()
                if self._running:
                    delay = _calculate_reconnect_delay(self._reconnect_delay, WS_RECONNECT_MAX_DELAY)
                    await asyncio.sleep(delay)
                    self._reconnect_delay = min(
                        self._reconnect_delay * 2,
                        WS_RECONNECT_MAX_DELAY,
                    )

    async def _wait_for_connected(self) -> None:
        """Wait for the Connected message from the server."""
        if not self._ws:
            return

        try:
            # Only timeout on the receive, not on processing
            async with asyncio.timeout(10):
                msg = await self._ws.receive()

            # Only str/bytes payloads are sliceable. CLOSE frames carry an int
            # close code and ERROR frames carry an exception; slicing those would
            # raise inside the log call and mask the real close reason.
            data_preview = msg.data[:WS_LOG_MESSAGE_TRUNCATE] if isinstance(msg.data, (str, bytes)) else msg.data
            _LOGGER.debug(
                "WebSocket received message: type=%s, data=%s",
                msg.type,
                data_preview,
            )

            if msg.type == aiohttp.WSMsgType.TEXT:
                data = json.loads(msg.data)
                if data and data[0] == WS_MSG_CONNECTED:
                    self._connected = True
                    self._connected_at = time.monotonic()
                    _LOGGER.info("WebSocket connected to Evon Smart Home")
                    if self._on_connection_state:
                        # A consumer bug must not tear down a healthy connection
                        # (the broad except below would call disconnect()).
                        try:
                            self._on_connection_state(True)
                        except Exception as err:  # pylint: disable=broad-except
                            _LOGGER.warning("Error in connection state callback: %s", err, exc_info=True)
                    # Note: Don't resubscribe here - let _run_loop handle it
                    # after the message handler is active
                    return
                else:
                    _LOGGER.warning(
                        "Expected 'Connected' message but got: %s",
                        data[0] if data else None,
                    )
            elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSE):
                _LOGGER.error("WebSocket closed before Connected message")
            elif msg.type == aiohttp.WSMsgType.ERROR:
                _LOGGER.error("WebSocket error: %s", self._ws.exception() if self._ws else None)

            # If we get here, we didn't get a valid Connected message
            await self.disconnect()

        except TimeoutError:
            _LOGGER.error("Timeout waiting for WebSocket Connected message")
            await self.disconnect()
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.error("Error waiting for Connected message: %s", err)
            await self.disconnect()

    async def _handle_messages(self) -> None:
        """Handle incoming WebSocket messages."""
        if not self._ws:
            return

        try:
            msg = await self._ws.receive()
            # len() only applies to str/bytes payloads; CLOSE (int) / ERROR
            # (exception) frames would raise here and be misreported as an
            # "unexpected error" instead of the actual close reason below.
            data_len = len(msg.data) if isinstance(msg.data, (str, bytes)) else msg.data
            _LOGGER.debug("WS msg received: type=%s, data=%s", msg.type, data_len)

            if msg.type == aiohttp.WSMsgType.TEXT:
                self._messages_received += 1
                self._handle_message(msg.data)
            elif msg.type in (
                aiohttp.WSMsgType.CLOSED,
                aiohttp.WSMsgType.CLOSE,
                aiohttp.WSMsgType.CLOSING,
            ):
                _LOGGER.debug("WebSocket closed by server (frame=%s)", msg.type)
                await self.disconnect()
            elif msg.type == aiohttp.WSMsgType.ERROR:
                _LOGGER.error("WebSocket error: %s", self._ws.exception())
                await self.disconnect()

            # Belt-and-suspenders: clean up any stale pending requests
            self._cleanup_stale_requests()

        except asyncio.CancelledError:
            raise
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            _LOGGER.error("Error handling WebSocket message: %s", err, exc_info=True)
            await self.disconnect()
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.error("Unexpected error handling WebSocket message: %s", err, exc_info=True)
            await self.disconnect()

    def _handle_message(self, data: str) -> None:
        """Parse and handle a WebSocket message.

        Args:
            data: The raw JSON message string.
        """
        try:
            msg = json.loads(data)
            if not isinstance(msg, list) or len(msg) < 1:
                _LOGGER.warning("Unexpected WebSocket message format: %s", type(msg).__name__)
                return
            msg_type = msg[0]

            if msg_type == WS_MSG_CALLBACK:
                # Response to a request
                if len(msg) < 2 or not isinstance(msg[1], dict):
                    _LOGGER.warning("Malformed Callback message: expected [type, payload]")
                    return
                payload = msg[1]
                sequence_id = payload.get("sequenceId")
                if not isinstance(sequence_id, int):
                    _LOGGER.warning("Invalid sequenceId type: %s", type(sequence_id).__name__)
                    return
                _LOGGER.debug("Callback received: seq=%s, pending=%s", sequence_id, list(self._pending_requests.keys()))
                if sequence_id in self._pending_requests:
                    future = self._pending_requests.pop(sequence_id)
                    start_time = self._pending_request_times.pop(sequence_id, None)
                    self._pending_request_timeouts.pop(sequence_id, None)
                    if start_time is not None:
                        elapsed_ms = (time.monotonic() - start_time) * 1000
                        self._response_times.append(elapsed_ms)
                    if not future.done():
                        args = payload.get("args", [])
                        future.set_result(args[0] if args else None)

            elif msg_type == WS_MSG_EVENT:
                # Event from the server
                if len(msg) < 2 or not isinstance(msg[1], dict):
                    _LOGGER.warning("Malformed Event message: expected [type, payload]")
                    return
                payload = msg[1]
                if payload.get("methodName") == "ValuesChanged":
                    self._handle_values_changed(payload.get("args", []))

            elif msg_type == WS_MSG_CONNECTED:
                # Already handled in _wait_for_connected
                pass

        except json.JSONDecodeError as err:
            _LOGGER.error("Failed to parse WebSocket message: %s", err)
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.error("Error handling WebSocket message: %s", err, exc_info=True)

    def _handle_values_changed(self, args: list[Any]) -> None:
        """Handle a ValuesChanged event.

        Args:
            args: The event arguments containing the table of changed values.
        """
        if not args or not self._on_values_changed:
            return

        if not isinstance(args[0], dict):
            _LOGGER.warning("ValuesChanged args[0] is not a dict: %s", type(args[0]).__name__)
            return

        table = args[0].get("table", {})
        if not table:
            return

        # Group values by instance ID
        grouped: dict[str, dict[str, Any]] = {}

        for key, entry in table.items():
            # Key format: "InstanceId.PropertyName"
            parts = key.split(".")
            if len(parts) < 2:
                _LOGGER.debug("Skipping malformed key (no dot separator): %s", key)
                continue
            prop = parts.pop()
            instance_id = ".".join(parts)

            # Guard per entry: one malformed entry must not lose the valid updates
            # for other instances in the same table.
            value_data = entry.get("value") if isinstance(entry, dict) else None
            if not isinstance(value_data, dict):
                _LOGGER.debug("Skipping malformed ValuesChanged entry for %s", key)
                continue

            grouped.setdefault(instance_id, {})[prop] = value_data.get("Value")

        # Notify callback for each instance
        for instance_id, properties in grouped.items():
            try:
                self._on_values_changed(instance_id, properties)
            except Exception as err:  # pylint: disable=broad-except
                _LOGGER.error(
                    "Error in values changed callback for %s: %s",
                    instance_id,
                    err,
                    exc_info=True,
                )

    async def _periodic_stale_cleanup(self) -> None:
        """Periodically clean up stale pending requests."""
        while self._running:
            await asyncio.sleep(_STALE_CLEANUP_INTERVAL)
            self._cleanup_stale_requests()

    def _cleanup_stale_requests(self) -> None:
        """Fail pending requests older than 2x their own timeout.

        Belt-and-suspenders safety net: if asyncio.timeout() somehow doesn't
        fire for a pending request, this prevents stale futures from
        accumulating in _pending_requests. The future is failed with
        EvonWsTimeoutError rather than cancelled: a cancel reaches the awaiting
        task as CancelledError, which its ``except Exception`` handlers (e.g. the
        resubscribe retry) do not catch.
        """
        if not self._pending_request_times:
            return

        now = time.monotonic()
        stale: list[tuple[int, float]] = []
        for seq_id, created_at in self._pending_request_times.items():
            threshold = 2 * self._pending_request_timeouts.get(seq_id, WS_DEFAULT_REQUEST_TIMEOUT)
            if now - created_at > threshold:
                stale.append((seq_id, threshold))

        for seq_id, threshold in stale:
            future = self._pending_requests.pop(seq_id, None)
            self._pending_request_times.pop(seq_id, None)
            self._pending_request_timeouts.pop(seq_id, None)
            if future and not future.done():
                future.set_exception(EvonWsTimeoutError(f"Stale request cleaned up: seq={seq_id}"))
            _LOGGER.warning(
                "Cleaned up stale pending request: seq=%s (age > %.0fs)",
                seq_id,
                threshold,
            )

    async def _send_request(
        self,
        method_name: str,
        args: list[Any],
        request_timeout: float = WS_DEFAULT_REQUEST_TIMEOUT,
    ) -> Any:
        """Send a request and wait for the response.

        Args:
            method_name: The method to call.
            args: The arguments to pass.
            request_timeout: Timeout in seconds.

        Returns:
            The response value.

        Raises:
            Exception: If the request fails or times out.
        """
        if not self.is_connected:
            raise EvonWsNotConnectedError("WebSocket not connected")

        # Prevent unbounded memory growth from too many pending requests
        if len(self._pending_requests) >= WS_MAX_PENDING_REQUESTS:
            raise EvonWsError(
                f"Too many pending WebSocket requests ({len(self._pending_requests)}), server may be unresponsive"
            )

        sequence_id = self._sequence_id
        self._sequence_id += 1
        self._requests_sent += 1

        message = {
            "methodName": "CallWithReturn",
            "request": {
                "args": args,
                "methodName": method_name,
                "sequenceId": sequence_id,
            },
        }

        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending_requests[sequence_id] = future
        self._pending_request_times[sequence_id] = time.monotonic()
        self._pending_request_timeouts[sequence_id] = request_timeout

        try:
            _LOGGER.debug("Sending WS request: method=%s, seq=%s", method_name, sequence_id)
            if not self._ws or self._ws.closed:
                raise EvonWsNotConnectedError("WebSocket closed before send")
            try:
                await self._ws.send_str(json.dumps(message))
            except (aiohttp.ClientError, OSError, RuntimeError) as err:
                # The write failed, so the frame never left: callers may use HTTP.
                raise EvonWsNotConnectedError(f"Failed to send WebSocket request: {err}") from err
            _LOGGER.debug("WS request sent, waiting for response (timeout=%s)", request_timeout)
            async with asyncio.timeout(request_timeout):
                return await future
        except TimeoutError:
            self._pending_requests.pop(sequence_id, None)
            self._pending_request_times.pop(sequence_id, None)
            self._pending_request_timeouts.pop(sequence_id, None)
            raise EvonWsTimeoutError(f"Request timeout: {method_name}") from None
        except asyncio.CancelledError:
            self._pending_requests.pop(sequence_id, None)
            self._pending_request_times.pop(sequence_id, None)
            self._pending_request_timeouts.pop(sequence_id, None)
            raise
        except Exception:
            self._pending_requests.pop(sequence_id, None)
            self._pending_request_times.pop(sequence_id, None)
            self._pending_request_timeouts.pop(sequence_id, None)
            raise

    async def _send_fire_and_forget(
        self,
        method_name: str,
        args: list[Any],
    ) -> None:
        """Send a request without waiting for response.

        Use for methods that execute successfully but don't send MethodReturn.
        Examples: climate preset methods (WriteDayMode, WriteNightMode, WriteFreezeMode).

        Args:
            method_name: The method to call.
            args: The arguments to pass.

        Raises:
            EvonWsNotConnectedError: If WebSocket is not connected.
        """
        if not self.is_connected:
            raise EvonWsNotConnectedError("WebSocket not connected")

        sequence_id = self._sequence_id
        self._sequence_id += 1

        message = {
            "methodName": "CallWithReturn",
            "request": {
                "args": args,
                "methodName": method_name,
                "sequenceId": sequence_id,
            },
        }

        _LOGGER.debug("Sending WS fire-and-forget: method=%s, seq=%s", method_name, sequence_id)
        if not self._ws or self._ws.closed:
            raise EvonWsNotConnectedError("WebSocket closed before send")
        try:
            await self._ws.send_str(json.dumps(message))
        except Exception as err:
            raise EvonWsNotConnectedError(f"Failed to send fire-and-forget: {err}") from err
        _LOGGER.debug("WS fire-and-forget sent successfully")

    async def subscribe_instances(
        self,
        subscriptions: list[dict[str, Any]],
    ) -> None:
        """Subscribe to property changes for instances.

        Args:
            subscriptions: List of subscription dicts with Instanceid and Properties keys.
                Example: [{"Instanceid": "Light1", "Properties": ["IsOn", "ScaledBrightness"]}]
        """
        if not subscriptions:
            return

        # Store a copy of subscriptions for reconnection (avoid shared reference)
        self._subscriptions = list(subscriptions)

        if not self.is_connected:
            _LOGGER.debug("Not connected, subscriptions will be applied on connect")
            return

        await self._do_subscribe(subscriptions)

    async def _do_subscribe(self, subscriptions: list[dict[str, Any]]) -> bool:
        """Actually perform the subscription request.

        Args:
            subscriptions: List of subscription dicts.

        Returns:
            True if the subscription request succeeded, False otherwise.
        """
        self._initial_value_requests += 1
        try:
            # RegisterValuesChanged(subscribe, subscriptions, getInitialValues, unknownFlag)
            # Use a longer timeout for subscriptions with many devices
            await self._send_request(
                "RegisterValuesChanged",
                [True, subscriptions, True, True],
                request_timeout=WS_SUBSCRIBE_REQUEST_TIMEOUT,
            )
            _LOGGER.info(
                "Subscribed to %d instances for real-time updates",
                len(subscriptions),
            )
            return True
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.error("Failed to subscribe to instances: %s", err)
            return False
        finally:
            self._initial_value_requests -= 1

    async def _resubscribe(self) -> None:
        """Re-subscribe to all stored subscriptions after reconnection.

        Retries on failure: a single failed RegisterValuesChanged (e.g. a
        transient timeout right after reconnect) would otherwise leave the
        client connected but deaf — no push updates until the next disconnect.
        """
        if not self._subscriptions:
            return
        _LOGGER.debug("Re-subscribing to %d instances", len(self._subscriptions))
        for attempt in range(WS_RESUBSCRIBE_MAX_ATTEMPTS):
            if await self._do_subscribe(list(self._subscriptions)):
                return
            if attempt + 1 < WS_RESUBSCRIBE_MAX_ATTEMPTS:
                await asyncio.sleep(WS_RESUBSCRIBE_RETRY_DELAY)
        _LOGGER.warning(
            "Resubscription failed after %d attempts; real-time updates may be unavailable until the next reconnect",
            WS_RESUBSCRIBE_MAX_ATTEMPTS,
        )

    async def unsubscribe_instances(self, instance_ids: list[str]) -> None:
        """Unsubscribe from property changes for instances.

        Args:
            instance_ids: List of instance IDs to unsubscribe from.
        """
        if not instance_ids:
            return

        # Prune the stored subscriptions FIRST, even when disconnected — otherwise
        # an unsubscribe issued while offline is forgotten and the instance is
        # re-subscribed on the next reconnect.
        self._subscriptions = [sub for sub in self._subscriptions if sub.get("Instanceid") not in instance_ids]

        if not self.is_connected:
            return

        subscriptions = [{"Instanceid": instance_id, "Properties": []} for instance_id in instance_ids]

        try:
            await self._send_request(
                "RegisterValuesChanged",
                [False, subscriptions, False, False],
            )
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.error("Failed to unsubscribe from instances: %s", err)

    async def set_value(self, instance_id: str, property_name: str, value: Any) -> bool:
        """Set a property value via WebSocket.

        Args:
            instance_id: The instance ID (e.g., "Light1").
            property_name: The property to set (e.g., "IsOn").
            value: The value to set.

        Returns:
            True if the request was sent successfully, False otherwise.
        """
        if not self.is_connected:
            return False

        try:
            await self._send_request(
                "SetValue",
                [f"{instance_id}.{property_name}", value],
            )
            _LOGGER.debug(
                "Control via WebSocket: SetValue %s.%s = %s",
                instance_id,
                property_name,
                value,
            )
            return True
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.warning("WebSocket SetValue failed: %s", err)
            return False

    async def call_method_checked(
        self,
        instance_id: str,
        method: str,
        params: list[Any] | None = None,
    ) -> None:
        """Call a method and wait for the reply, letting failures propagate.

        Unlike :meth:`call_method` (which maps every failure to ``False``) the
        caller can tell the cases apart: ``EvonWsNotConnectedError`` and the
        too-many-pending ``EvonWsError`` mean the frame was never sent, while
        ``EvonWsTimeoutError`` and ``EvonWsConnectionLostError`` (connection lost
        while waiting) mean it was sent and may still execute. Needed for non-idempotent commands such as
        the door opener, which must not be re-sent over HTTP after a send.
        """
        await self._send_request("CallMethod", [f"{instance_id}.{method}", params or []])
        _LOGGER.debug("Control via WebSocket: CallMethod %s.%s(%s) confirmed", instance_id, method, params or [])

    async def call_method(
        self,
        instance_id: str,
        method: str,
        params: list[Any] | None = None,
        fire_and_forget: bool = False,
    ) -> bool:
        """Call a method on an instance via WebSocket.

        Uses the format discovered from the Evon web app:
        CallMethod [instanceId.methodName, params]

        Args:
            instance_id: The instance ID (e.g., "SC1_M09.Blind2").
            method: The method name (e.g., "Open", "MoveToPosition").
            params: Optional list of parameters.
            fire_and_forget: If True, send without waiting for response.
                Use for methods that don't return MethodReturn (e.g., climate presets).

        Returns:
            True if the request was sent successfully, False otherwise.
        """
        if not self.is_connected:
            return False

        try:
            if fire_and_forget:
                # Send without waiting for response - some methods (like climate presets)
                # don't send MethodReturn but still execute successfully
                await self._send_fire_and_forget(
                    "CallMethod",
                    [f"{instance_id}.{method}", params or []],
                )
            else:
                # Format: [instanceId.methodName, params]
                # This matches the Evon web app's WebSocket protocol
                await self._send_request(
                    "CallMethod",
                    [f"{instance_id}.{method}", params or []],
                )
            _LOGGER.debug(
                "Control via WebSocket: CallMethod %s.%s(%s) fire_and_forget=%s",
                instance_id,
                method,
                params or [],
                fire_and_forget,
            )
            return True
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.warning("WebSocket CallMethod failed: %s", err)
            return False
