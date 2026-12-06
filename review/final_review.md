# Review: a85cba4..47dc693 (review/full-audit), code only

Scope: `git diff a85cba4..HEAD -- custom_components/ src/ tests/ tests-mcp/ ws-*.mjs scripts/ requirements-test.txt package.json`
(HEAD has since moved to c84ed92; the later commits only touch docs plus comment-only lines in
api.py, weather.py, ws_control.py, ws_mappings.py and ws-client.ts.)

Verification run (read-only):
- `pytest tests -q -p no:cacheprovider`: **1895 passed** (5 third-party deprecation warnings).
- `npm run build && npm run test:mcp`: **91/91 pass** (dist/ is gitignored, so the working tree is unchanged).

Overall: the change set holds up. The risky areas you named (statistics continuation, send-once,
reconnect backoff, setup rollback, recorder state machine, recordings filter, host normalisation,
device trigger) are correct in their main paths. I found no defect that corrupts persisted data.
What I did find is listed below, most severe first.

---

## Real defects

### D1. One 403 from a single detail GET now aborts the poll and opens the reauth dialog. Medium; confidence medium.
`custom_components/evon/coordinator/__init__.py:288-305` together with `api.py:533`
(`if response.status == 403: raise EvonAuthError("Access forbidden ...")`).

`_safe_get_instance` now collects every `EvonAuthError`, including the 403 "forbidden" kind, and
re-raises it after the gather. `_async_update_data` then turns it into `ConfigEntryAuthFailed`.
Before this change a per-instance 403 was a warning and the poll went on.

Failure scenario: the Evon user has no read permission on one object (a restricted device, or a
class whose GET the controller refuses). Every poll then raises `ConfigEntryAuthFailed`. The entry
goes into reauth, every entity becomes unavailable, and new credentials cannot help because the
credentials are fine. I do not know whether Evon really answers 403 per instance, hence medium
confidence. The commit's intent was a token/credential failure, and a 403 on one object is not that.

Fix: escalate only a credential failure: an `EvonAuthError` that came out of `login()` (the
re-login after a 401/302, "Re-authentication failed"), or one from the session as a whole. Treat
403 per instance like any other `EvonApiError` (warn, count as a partial failure). Alternatively,
give 403 its own exception class that is not a subclass of `EvonAuthError`.

### D2. A second click held long swallows the first click. Low-medium; confidence high.
`custom_components/evon/coordinator/button_press.py:122-127, 161-169` (COORD-4).

Every press-down now cancels the pending single/double timer and keeps `release_count`. The
long-press branch then sets `release_count = 0` and fires only `long_press`.

Failure scenario: a short click, then within 0.8 s a press held for 1.5 s or longer. Before:
`single_press` at the end of the window, then `long_press`. Now: only `long_press`; the first
click is lost.

The same change also hurts a press-down whose release is dropped. The controller is documented to
drop WS events (AGENTS lists four coalesced patterns). The cancelled timer is never re-armed, so
the earlier click never fires. The leftover count (and the stale `press_start`) then turns the
next ordinary press into a double press.

Fix: in the long-press branch, if `release_count > 0`, fire `single_press` (or `double_press` for
2 or more) before the `long_press`. For the dropped-release case, re-arm a fallback timer when
cancelling, e.g. `double_click_delay + BUTTON_LONG_PRESS_THRESHOLD`, so a press that never sees
its release still resolves.

### D3. Removing the camera during `STARTING` leaves a recording loop running. Low; confidence high.
`custom_components/evon/camera.py:309-315` + `camera_recorder.py:116-172`.

`async_will_remove_from_hass` stops the recorder only when `is_recording` is true, which means
state `RECORDING`. In `STARTING`, `async_start` is still awaiting its two executor jobs (disk
space, library check), so `async_stop` is never called and `_stop_requested` stays False. The start
then continues and runs `_recording_loop` against a removed entity for up to `max_duration`
(3600 s at most). It calls `async_camera_image()` and finally writes an MP4.

`_recordings_refresh_task` is also never cancelled on removal. That part is harmless:
`async_write_ha_state` on a removed entity is a no-op.

Fix: on removal, call `async_stop()` whenever `state != IDLE`; it already handles `STARTING` by
setting `_stop_requested`.

### D4. A rejected token makes the MCP client log in once per in-flight request. Low; confidence medium.
`src/api-client.ts:97-109` (MCP-1).

Every request that is rejected sets `currentToken = null` and calls `login()`. `pendingLogin`
de-duplicates only logins that overlap in time. Bulk commands keep 2 requests in flight
(MCP-4), so request B's rejection can clear the token that request A's login just obtained, and
log in again.

If the controller invalidates older tokens on a new login (unverified), A's retry is rejected and
fails with "Authentication failed after token refresh". The Python side fixed exactly this in NET-7
(`if self._token in (None, token)`).

Fix: remember the token the request was sent with. Clear it and log in only if `currentToken` is
still that token; otherwise retry with the current one.

---

## Behaviour changes to note (deliberate, but worth knowing)

- **B1. Scenes and the radiator off-toggle can now fail visibly even though they ran.**
  `api.py:663-676`, `ws_control.py` (`idempotent=False`). If the Callback takes longer than the
  WS request timeout, the call raises `EvonApiError` instead of re-sending over HTTP. A long scene
  can take that long: the controller executes serially, and a home-state activation takes about 7 s.
  This is the intended trade (no double execution), but the user now sees an error on a button press
  that worked. Consider a longer timeout for `Execute`, or a warning instead of an exception for
  scenes.
- **B2. Reconnect is slower after a long, stable connection.** `ws_client.py:501-519`: every
  server-side drop now waits 3.75–6.25 s, even after hours of uptime. Before, it reconnected
  immediately. After a stable connection, `_reconnect_delay` becomes 10 s, which is correct.
- **B3. Sync areas re-assigns an area the user deliberately cleared, on every setup/reload.**
  `__init__.py:661-690` (SETUP-9): while "Sync areas" is on, a device the user set to "no area" gets
  its room again. The docstring only promises to keep devices that *have* an area. Low impact.
- **B4. Hidden non-dimmable lights can never be removed.** `config_flow.py:772-779, 831-836`
  (SETUP-4): stored IDs that the dropdown does not offer are carried forever, including lights that
  were deleted on the controller. A minor leak in the options.

---

## Checked and found correct (the focus areas you listed)

- **statistics.py: continuing the stored sum (COORD-3).**
  - `statistics_during_period(hass, start, end, {id}, "hour", None, {"sum"})` matches the installed
    HA 2026.11 signature.
  - The end is exclusive, so `at + 1 s` includes the baseline row; rows come back ascending, and the
    last non-None sum wins.
  - External statistics live in the hourly table, so period "hour" is right, and an 800-day
    lookback is at most about 800 rows per id.
  - The read runs on the recorder executor via `get_instance(hass).async_add_executor_job`.
  - Units and metadata are unchanged.
  - No double counting:
    - Each import rewrites the baseline with the value it read, then the window as baseline plus
      the cumulative values. The day shift, and a window that grows or shrinks by a day (short
      array), both reproduce the previously written sums exactly.
    - Re-running within a day is idempotent.
  - Transition from the old data: the old re-based rows end at sum 0, so continuing from them is
    safe.
  - The known transient is an import shortly after midnight, before the controller shifts its
    array: the whole window is mislabelled by one day. It heals at the next hourly import because
    the baseline row is untouched. The old code had the same transient.
  - `slugify` gives byte-identical ids for every valid old id. I checked SC1_M07.SmartMeter1,
    SmartMeter3006939 and Energy.SmartMeter_1; ids differ only for ids that were invalid before.
  - Recording the rate-limit timestamp before the work, plus the catch-all, is correct.
  - One residual race, unlikely and only possible across midnight: two imports for the same id less
    than a recorder commit apart could read a baseline that is not committed yet. The hourly rate
    limit makes this practically impossible.
- **Send-once (NET-1/6/8).**
  - `_send_request` maps a failed `send_str` to NotConnected ("never left").
  - Pending futures rejected in `disconnect()` are now `EvonWsConnectionLostError` (not a
    NotConnected subclass), and `_send_once_over_ws` raises on Timeout/ConnectionLost.
  - The stale cleanup now fails futures with `EvonWsTimeoutError` instead of cancelling them, so it
    is also never re-sent.
  - The door path reuses the helper.
  - Classes not in `_instance_classes` still go through `_try_ws_control`, as before.
- **Reconnect backoff (NET-3).** The post-handshake drop path is reached only after `disconnect()`
  (by any of the `_handle_messages` exits), uses `_connected_at` correctly and caps at 300 s. A
  `CancelledError` during the sleep breaks the loop.
- **Setup rollback (SETUP-1).**
  - Unloading platforms that were never forwarded only logs HA's "Ignored unload request" warning
    (checked in the installed `entity_component.py`), and it is wrapped anyway.
  - `api.close()` does not close HA's shared session (`_own_session` is False).
  - `coordinator.async_shutdown` runs twice (rollback, then HA's on-unload), which is idempotent.
  - Services are removed only when the last entry is gone.
  - Nit: an `async_unload_platforms` that raises half-way leaves the other unload tasks running in
    the background (gather without `return_exceptions`). Harmless.
- **base_entity rollback helper.** Correct. `_unrecorded_attributes` really is not merged across
  subclasses in HA (`__init_subclass__` combines it only with the component set), and the only
  `EvonEntity` subclass with its own set (the camera) extends it with `|`.
- **camera_recorder state machine (MEDIA-1/2/3/5).** `STARTING` is claimed before the first await,
  every early exit resets to IDLE, a stop during `STARTING` aborts, `_finalize_recording` keeps its
  atomic RECORDING→PROCESSING claim, and the auto-stop event carries its own path. See D3 for the
  one gap.
- **recordings_view name filter.** `\w` matches exactly what `str.isalnum()` plus "_" keeps, so
  non-ASCII camera names work. The resolve/confinement check runs in an executor, and
  `nosniff`/`video/mp4` are forced.
- **Host normalisation (SETUP-5/6).**
  - Existing entries are never re-normalised: setup uses `entry.data[CONF_HOST]` verbatim, and
    unique_ids are untouched.
  - Duplicate detection compares canonical forms, so adding the same controller again as
    `HTTP://Host:80/` aborts with `already_configured` instead of creating a duplicate.
  - Reconfigure does not touch the unique_id. That was already so before this change.
  - IPv6 is re-bracketed, the default port is stripped, and both port 0 and an empty port are
    rejected.
- **device_trigger (SETUP-NEW-1).** The fix is real: `event_trigger.TRIGGER_SCHEMA` turns
  `event_type` into a list of templates. Without it the string was iterated character by
  character.
- **Config flow reload-once (SETUP-2).** Reading `update_listeners` before `async_update_entry` is
  the right fix.
- **Coordinator.**
  - Carrying over the dicts of failed instances is safe: the identity-based copy-on-write swap
    still works on the new list, and poll corrections ignore them.
  - Keeping the season on a thermostat miss is safe.
  - The copy-on-write in the button timeout is safe because `last_event_id` increments, so
    `updated == current` only happens when nothing fired.
  - The background tasks tied to the config entry are cancelled on unload.
- **MCP ws-client socket handling (MCP-14/15/18).**
  - A replaced socket is detached, so all its late events are ignored.
  - `connect()` resolves only on the Connected frame.
  - `disconnect()` rejects pending requests.
  - A connect promise orphaned by `detachSocket` still settles through its own timeout.
- **MCP re-login with `redirect: "manual"`.** Correct for Node/undici, which returns the real 3xx.

## Nits

- `coordinator/__init__.py:313-316`: "every detail GET failed" fails the poll. An installation whose
  only fetched instance is a missing `Base.ehThermostat` (404) would fail every poll. Unrealistic.
- `coordinator/__init__.py:327-333`: on a system without `Base.ehThermostat` this logs a WARNING on
  every poll. A similar warning existed before. Consider logging it once.
- `src/ws-client.ts:1094-1099` (`wsControlBathroomRadiator`): when `Output` cannot be read, "off"
  silently does nothing and reports success. Throw, as `wsControlBlind` now does.
- Card stopwatch resume (`evon-camera-recording-card.js:122-127`) starts from the last written
  `recording_duration`, which can be seconds stale.
- `async_set_temperature` with `hvac_mode=off` plus a temperature: freeze mode is set and then
  overwritten by the temperature write. This follows what HA asks for, but on Evon a manual setpoint
  may leave the protection preset. Unverified.

## Tests

The suite is green. Spot checks of the rewritten test files found no weakening:
- `test_service_invalid_params.py` replaced tautological `x not in MAP` tests with real
  service-schema rejection tests.
- `test_statistics.py` has a fake store that exercises the continuation (day left the window,
  DST, year wrap).

I did not read all ~8 000 test lines. One gap: no test covers D1 (403 on one instance), D2 (click
followed by a long hold) or D3 (removal during `STARTING`).
