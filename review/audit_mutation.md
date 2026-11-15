# Mutation spot-check - Evon HA integration test suite

Base commit: `2995962` (origin/main + Renovate commits, worktree `agent-a01e5c04817b12052`; not the review branch - logic under test is the same).

Environment: a separate venv built from this commit's `requirements-test.txt` (pytest-homeassistant-custom-component, HA 2026.10.x), so all 1529 tests ran. With the shared `.venv` (pytest-homeassistant 2026.11) 381 HA-backed tests are SKIPPED on this commit, because its conftest probes `pytest_homeassistant_custom_component`.

Procedure: one textual change per mutant, full suite `pytest -q -x -p no:cacheprovider tests`, then `git checkout -- <file>` and a clean `git status` asserted before the next. Scripts and raw data: `mutants.py`, `harness.py`, `results.jsonl` in this folder.

**Result: 40/50 killed, 10 survived.**

| ID | file:line | mutation | result (killing test) | risk if survived | test that would kill it |
|---|---|---|---|---|---|
| MUT-1 | custom_components/evon/api.py:87 | drop alphanumeric requirement in instance-id validation | KILLED - `tests/test_api.py::TestValidateInstanceId::test_invalid_dot_only_ids` | - | - |
| MUT-2 | custom_components/evon/api.py:46 | allow '/' in INSTANCE_ID_PATTERN | KILLED - `tests/test_api.py::TestValidateInstanceId::test_invalid_characters` | - | - |
| MUT-3 | custom_components/evon/api.py:47 | METHOD_NAME_PATTERN allows leading digit | KILLED - `tests/test_api.py::TestValidateMethodName::test_invalid_starting_with_number` | - | - |
| MUT-4 | custom_components/evon/api.py:133 | engine-id max length off-by-one | KILLED - `tests/test_api.py::TestValidateEngineId::test_invalid_too_long` | - | - |
| MUT-5 | custom_components/evon/api.py:135 | drop engine-id alphanumeric check | KILLED - `tests/test_api.py::TestValidateEngineId::test_invalid_non_alphanumeric` | - | - |
| MUT-6 | custom_components/evon/api.py:492 | no re-login retry on 401 | KILLED - `tests/test_api.py::TestRequestAuthRetry::test_request_401_login_connection_failure_stays_connection_error` | - | - |
| MUT-7 | custom_components/evon/api.py:502 | re-login: wrap every error (incl. connection) as EvonAuthError — but transient branch precedes; widen | **SURVIVED** | Medium: A login() error outside the Evon hierarchy during 401 re-login (e.g. bare TimeoutError, which login() lets propagate) becomes EvonAuthError -> ConfigEntryAuthFailed/reauth dialog for an outage. | 401 response, then login() raises TimeoutError; assert the result is not EvonAuthError (TimeoutError/EvonConnectionError). |
| MUT-8 | custom_components/evon/api.py:546 | _request no longer maps TimeoutError -> EvonConnectionError | KILLED - `tests/test_api.py::TestApiErrorHandling::test_request_timeout_is_a_connection_error` | - | - |
| MUT-9 | custom_components/evon/api.py:1037 | fetch_image accepts non-image content type | KILLED - `tests/test_api.py::TestFetchImageResponseChecks::test_non_image_content_type_rejected` | - | - |
| MUT-10 | custom_components/evon/api.py:1049 | streamed image size cap doubled | KILLED - `tests/test_api.py::TestFetchImageResponseChecks::test_oversized_body_without_length_rejected` | - | - |
| MUT-11 | custom_components/evon/api.py:1087 | fetch_image follows redirects | KILLED - `tests/test_api.py::TestFetchImagePathValidation::test_accepts_normal_path` | - | - |
| MUT-12 | custom_components/evon/api.py:842 | door opener: WS timeout falls through to HTTP re-send | KILLED - `tests/test_api.py::TestEvonApiWebSocketControl::test_open_intercom_door_not_resent_after_ws_timeout` | - | - |
| MUT-13 | custom_components/evon/api.py:237 | WS control semaphore effectively unbounded | KILLED - `tests/test_api.py::TestEvonApiWebSocketControl::test_season_mode_falls_back_to_http_when_ws_torn_down_while_waiting` | - | - |
| MUT-14 | custom_components/evon/ws_control.py:262 | SetPosition not translated to AmznSetPercentage | KILLED - `tests/test_api.py::TestEvonApiMethods::test_set_blind_position` | - | - |
| MUT-15 | custom_components/evon/ws_mappings.py:259 | climate-universal substring match -> exact | KILLED - `tests/test_ws_client.py::TestWsMappingsEdgeCases::test_get_entity_type_climate_universal_prefix` | - | - |
| MUT-16 | custom_components/evon/light.py:157 | brightness read uses int() instead of round() | **SURVIVED** | Low-Medium: Read-path brightness off by one for half values (Evon 50 -> 127 instead of 128); AGENTS.md mandates round() both ways. | Entity test: coordinator brightness=50 -> HA attribute 128 with no optimistic state; make test_brightness_edges.py call the production conversion. |
| MUT-17 | custom_components/evon/light.py:264 | turn_on brightness min clamp 1 -> 0 | KILLED - `tests/test_light.py::test_light_brightness_minimum_clamp` | - | - |
| MUT-18 | custom_components/evon/light.py:251 | non-dimmable skip-when-on inverted | KILLED - `tests/test_light.py::test_onoff_light_turn_on` | - | - |
| MUT-19 | custom_components/evon/cover.py:174 | cover position not inverted | KILLED - `tests/test_cover.py::test_cover_is_closed` | - | - |
| MUT-20 | custom_components/evon/api.py:715 | MoveToPosition args swapped (set position) | KILLED - `tests/test_api.py::TestEvonApiWebSocketControl::test_blind_position_uses_ws_when_angle_cached` | - | - |
| MUT-21 | custom_components/evon/cover.py:553 | device_reported_target: unknown is_moving counts as stopped | KILLED - `tests/test_cover_unit.py::TestCoverDeviceReportsTarget::test_missing_is_moving_never_counts` | - | - |
| MUT-22 | custom_components/evon/cover.py:553 | device_reported_target: groups can count as reported | KILLED - `tests/test_cover_unit.py::TestCoverDeviceReportsTarget::test_group_never_counts` | - | - |
| MUT-23 | custom_components/evon/climate.py:221 | preset map heating/cooling swapped | **SURVIVED** | High: Reported preset wrong for every non-default ModeSaved (heating 3 looked up in the cooling map -> 'comfort'); tests only use mode_saved=4 or optimistic state. | Parametrized preset_mode from coordinator data: (is_cooling False, 2/3/4) and (True, 5/6/7) -> away/eco/comfort. |
| MUT-24 | custom_components/evon/const.py:67 | cooling ModeSaved 6 -> away | KILLED - `tests/test_constants.py::TestClimateConstants::test_evon_preset_cooling_mapping` | - | - |
| MUT-25 | custom_components/evon/climate.py:168 | hvac_action heating/cooling swapped | KILLED - `tests/test_climate.py::test_climate_hvac_action` | - | - |
| MUT-26 | custom_components/evon/base_entity.py:137 | optimistic backstop 30s -> 300s | KILLED - `tests/test_optimistic_state.py::TestOptimisticStateTimeout::test_optimistic_state_expired_after_timeout` | - | - |
| MUT-27 | custom_components/evon/base_entity.py:209 | skip recheck even when WS disconnected | KILLED - `tests/test_climate.py::TestClimatePostCommandRecheck::test_set_hvac_mode_schedules_recheck` | - | - |
| MUT-28 | custom_components/evon/base_entity.py:174 | None->None/None timestamp counts as WS change | **SURVIVED** | Medium: Entity with no WS timestamp yet (None vs None) would count as 'WS alive', cancelling/skipping the recheck -> a lost command is never re-polled. | _recheck_data_changed(None, None) is False; schedule with snapshot None and no WS timestamp keeps the recheck armed. |
| MUT-29 | custom_components/evon/light.py:384 | light quiesce drop disabled | KILLED - `tests/test_light.py::TestLightPostCommandRecheck::test_disagreeing_ws_during_quiesce_keeps_optimistic` | - | - |
| MUT-30 | custom_components/evon/coordinator/__init__.py:101 | detail fetch includes unnamed instances | KILLED - `tests/test_poll_prefetch.py::TestSelectInstancesForDetailFetch::test_fetches_only_classes_that_become_entities` | - | - |
| MUT-31 | custom_components/evon/coordinator/__init__.py:104 | detail fetch includes WS-only buttons | KILLED - `tests/test_coordinator.py::TestPollDetailPrefetch::test_poll_fetches_details_only_for_entity_classes` | - | - |
| MUT-32 | custom_components/evon/coordinator/__init__.py:732 | meter merge takes every WS key (not just during-poll) | KILLED - `tests/test_coordinator_ws_cow.py::TestPollWsMerge::test_merge_smart_meter_poll_wins_for_keys_ws_did_not_update_during_poll` | - | - |
| MUT-33 | custom_components/evon/coordinator/__init__.py:781 | poll corrections count WS-fresher entities | KILLED - `tests/test_poll_prefetch.py::TestPollCorrections::test_ignores_entity_updated_by_websocket_during_poll` | - | - |
| MUT-34 | custom_components/evon/coordinator/__init__.py:538 | weather rediscovery back-off disabled | KILLED - `tests/test_weather.py::TestDiscoverWeatherSources::test_empty_result_is_not_rediscovered_on_every_poll` | - | - |
| MUT-35 | custom_components/evon/coordinator/button_press.py:149 | long-press boundary >= -> > | **SURVIVED** | Low: A hold of exactly BUTTON_LONG_PRESS_THRESHOLD is classed as short (boundary only). | Detector test with time.monotonic patched so hold == threshold -> long_press. |
| MUT-36 | custom_components/evon/coordinator/button_press.py:189 | 3+ clicks no longer double press | KILLED - `tests/test_button_events.py::TestButtonPressDetection::test_triple_press_fires_double` | - | - |
| MUT-37 | custom_components/evon/coordinator/button_press.py:119 | True,True,False pattern: coalesced release not counted | KILLED - `tests/test_button_events.py::TestButtonPressDetection::test_double_press_true_true_false_pattern` | - | - |
| MUT-38 | custom_components/evon/coordinator/button_press.py:135 | orphan release (T,F,F / F,T,F) not counted | KILLED - `tests/test_button_events.py::TestButtonPressDetection::test_double_press_true_false_false_pattern` | - | - |
| MUT-39 | custom_components/evon/recordings_view.py:45 | recordings view accepts '..' | **SURVIVED** | Low (defense in depth): '..' is still stopped by the is_relative_to/is_file check, so the first guard is untested on its own. | Assert HTTPNotFound for '..' with Path.resolve patched to fail if called (guard must reject before resolving). |
| MUT-40 | custom_components/evon/recordings_view.py:49 | recordings view drops path confinement | **SURVIVED** | Medium: Confinement matters for symlinks inside the recordings dir: without it a symlink to e.g. secrets.yaml would be served. No symlink test exists. | Create recordings/evil.mp4 -> file outside the dir; GET must return 404. |
| MUT-41 | custom_components/evon/recordings.py:53 | migration overwrites existing targets | KILLED - `tests/test_recordings_paths.py::test_prepare_keeps_existing_target_files_on_name_clash` | - | - |
| MUT-42 | custom_components/evon/camera_recorder.py:117 | free-disk threshold 1 GiB -> 1 MiB | KILLED - `tests/test_camera_recorder.py::TestRecorderState::test_start_refused_when_disk_nearly_full`, `tests/test_camera_recorder.py::TestRecorderState::test_start_refused_when_disk_nearly_full` | - | - |
| MUT-43 | custom_components/evon/diagnostics.py:144 | diagnostics leaks entry.title | KILLED - `tests/test_diagnostics.py::TestDiagnostics::test_diagnostics_with_data` | - | - |
| MUT-44 | custom_components/evon/config_flow.py:122 | host userinfo check only rejects passwords | KILLED - `tests/test_config_flow_unit.py::TestNormalizeHost::test_normalize_rejects_credentials_in_url[https://admin@evon.local:8080]` | - | - |
| MUT-45 | custom_components/evon/config_flow.py:144 | port upper bound off-by-one | **SURVIVED** | Low: Validator accepts port 65536 (masked in practice: urlparse().port raises ValueError above 65535). | validate host ':65535' accepted, ':65536' raises InvalidHostError. |
| MUT-46 | custom_components/evon/config_flow.py:708 | options submit keeps cleared rendered keys | KILLED - `tests/test_options_flow_handler.py::TestOptionsFlowHiddenSections::test_weather_overrides_can_be_cleared` | - | - |
| MUT-47 | custom_components/evon/statistics.py:243 | daily import drops yesterday | KILLED - `tests/test_statistics.py::TestImportMeterStatistics::test_basic_daily_import` | - | - |
| MUT-48 | custom_components/evon/statistics.py:330 | monthly window month==0 not wrapped | **SURVIVED** | Medium: Monthly window whose start computes to month 0 is not wrapped -> replace(month=0) ValueError, monthly import fails; no test hits that exact wrap. | Freeze now=2026-03-15 (prev month Feb) with 3 monthly values -> start must be 2025-12-01. |
| MUT-49 | custom_components/evon/coordinator/__init__.py:1391 | energy_this_month includes one extra day | KILLED - `tests/test_energy_rollover.py::TestMidnightBoundary::test_day_2_includes_day_1_data` | - | - |
| MUT-50 | custom_components/evon/coordinator/__init__.py:1371 | negative energy_today not clamped to 0 | **SURVIVED** | Medium: Negative hourly-change sum (meter reset/replacement) publishes negative energy_today_calculated. | Coordinator energy test with stats changes summing < 0 -> energy_today_calculated == 0.0. |

## Side findings
- `tests/test_brightness_edges.py` re-implements the Evon->HA conversion as `int(x*255/100)` inside the test and never imports `light.py`, which uses `round()` at :157 but still `int()` at :342/:353 (`_last_brightness`, `actual_brightness`). The test gives false assurance and documents the wrong formula.
- MUT-7: the `except EvonRateLimitError, EvonConnectionError: raise` branch comes first, so only errors outside the Evon hierarchy (TimeoutError, raw aiohttp errors) are affected.
- MUT-39 is semi-equivalent (layered guards); MUT-45 is masked by urlparse. The rest are real test gaps.
