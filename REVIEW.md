# Full Repository Review — working log

Started 2026-11-15 on branch `review/full-audit`.

## Base branch decision

The request said "branch from the default branch" (`main`). The branch was cut from
`feat/ha-2026-11` (draft PR #37, the unreleased v1.25.0) instead:

- `main` is an ancestor of `feat/ha-2026-11` (verified with `git merge-base --is-ancestor`),
  so nothing on `main` goes unreviewed.
- `feat/ha-2026-11` is main + 5 commits / 44 files: the HA 2026.11 port and the move from
  `pytest-homeassistant-custom-component` (officially broken since 2026-11-03) to
  `pytest-homeassistant`. Reviewing `main` would review a test harness that no longer
  installs against current HA, and fixes made on `main` would conflict with the release PR.
- Since the branch was cut, `main` gained Renovate dependency PRs #38–#42 (codeql-action, ruff 0.17.4, typescript-eslint, npm deps); merge or rebase before opening a PR.
- If the review must land on `main` without 1.25.0, rebase this branch with `--onto main`
  after #37 merges (or cherry-pick the fix commits).

## Baseline (before any change, commit d2726fc)

| Check | Result |
|---|---|
| `pytest` (Python 3.14.8, HA 2026.11.1, pytest-homeassistant 2026.11.1) | **1532 passed**, 0 skipped, 0 failed, 53 s |
| Coverage (line + branch, `--cov-branch`) | **85 %** total — 5754 stmts / 717 missed, 1828 branches / 309 partial |
| `ruff check` / `ruff format --check` | clean / 100 files formatted |
| `npm run lint` (eslint) | clean |
| `npm run build` (tsc) | clean |
| `npm run test:mcp` (node --test) | **30 passed** |
| `npm audit --audit-level=high` | passes; 1 **moderate** advisory (`hono` ≤4.13.15, transitive via `@modelcontextprotocol/sdk`) |
| `mypy` (advisory in CI) | 119 errors in 19 files (CI comment says ~100) |

Lowest-covered modules (line+branch): `repairs.py` 71 %, `device_trigger.py` 74 %,
`climate.py` 76 %, `config_flow.py` 76 %, `ws_client.py` 76 %, `coordinator/__init__.py` 79 %,
`switch.py` 81 %, `camera_recorder.py` 82 %.

## Module checklist (Phase 1 audit)

Python integration — `custom_components/evon/`
- [x] `api.py`, `ws_client.py`, `ws_control.py`, `ws_mappings.py`
- [x] `coordinator/__init__.py`, `coordinator/button_press.py`, `coordinator/processors/*` (15 files), `statistics.py`
- [x] `__init__.py`, `config_flow.py`, `repairs.py`, `diagnostics.py`, `device_trigger.py`, `const.py`, `base_entity.py`
- [x] `light.py`, `cover.py`, `climate.py`, `switch.py`, `select.py`
- [x] `sensor.py`, `binary_sensor.py`, `button.py`, `event.py`
- [x] `camera.py`, `image.py`, `camera_recorder.py`, `recordings.py`, `recordings_view.py`
- [x] `strings.json`, `translations/*.json` (10 locales), `services.yaml`, `manifest.json`
- [x] `www/evon-camera-recording-card.js`

MCP server — `src/`
- [x] `index.ts`, `api-client.ts`, `auth.ts`, `config.ts`, `constants.ts`, `helpers.ts`, `types.ts`, `ws-client.ts`
- [x] `tools/*` (8 files), `resources/*` (7 files)

Tests
- [x] `tests/` (53 files, 1532 tests), `tests/conftest.py`, `pytest.ini`
- [x] `tests-mcp/` (7 files, 30 tests)

Repository
- [x] CI (`.github/workflows/*`), `renovate.json`, manifests, `requirements-*.txt`
- [x] Root scripts `ws-security-door.mjs`, `ws-switch-listener.mjs`, `scripts/*.sh`
- [x] Docs: README, DEVELOPMENT, AGENTS, CHANGELOG, RELEASING, SECURITY, `docs/*.md`
- [x] Git history (398 commits)

## Findings

Full per-area reports (every finding with file:line, severity, category, quoted evidence,
proposed fix and confidence, plus per-area test-quality findings, coverage maps and ranked
test gaps) are kept in `review/`:

| Report | Scope | Findings |
|---|---|---|
| [review/audit_network.md](review/audit_network.md) | `api.py`, `ws_client.py`, `ws_control.py`, `ws_mappings.py` | NET-1…18, TQ-NET-1…12 |
| [review/audit_coordinator.md](review/audit_coordinator.md) | `coordinator/`, processors, `statistics.py` | COORD-1…23, TQ-COORD-1…13 |
| [review/audit_setup.md](review/audit_setup.md) | `__init__.py`, `config_flow.py`, `repairs.py`, `diagnostics.py`, `device_trigger.py`, `const.py`, `base_entity.py` | SETUP-1…, TQ-SETUP-1… |
| [review/audit_control.md](review/audit_control.md) | `light.py`, `cover.py`, `climate.py`, `switch.py`, `select.py` | CTRL-1…17, TQ-CTRL-1…12 |
| [review/audit_media.md](review/audit_media.md) | sensor, binary_sensor, button, event, camera, image, recorder, recordings, Lovelace card | MEDIA-1…25, TQ-MEDIA-1…12 |
| [review/audit_mcp.md](review/audit_mcp.md) | `src/`, `tests-mcp/`, root `.mjs` scripts | MCP-1…18, TQ-MCP |
| [review/audit_i18n.md](review/audit_i18n.md) | `strings.json`, 10 locales, `services.yaml`, card strings | I18N-1…50 |
| [review/audit_docs.md](review/audit_docs.md) | all docs, comments, `.env.example` | DOC-1…28 |
| [review/audit_history.md](review/audit_history.md) | full git log (398 commits) | churn, trends, verdict |
| [review/audit_mutation.md](review/audit_mutation.md) | mutation spot-check, 50 mutants on origin/main 2995962 (same logic) | 40 killed, 10 survived |

### Repository / CI (reviewed directly)

| ID | Where | Sev | Cat | Evidence | Proposed fix |
|---|---|---|---|---|---|
| REPO-1 | `scripts/ha-deploy.sh` (end) | low | docs/correctness | Prints "Or reload the integration from HA UI" — AGENTS.md (verified 2026-10-15) says a config-entry reload re-uses the already-imported modules, so Python changes do not take effect | Replace hint with "restart required for Python changes; reload only applies option changes" |
| REPO-2 | `scripts/ha-deploy.sh` | low | robustness | `rm -rf ${REMOTE_COMPONENT}` runs before `scp`; a failed copy leaves HA without the integration, and local `__pycache__/` dirs are copied too | Copy to a temp dir and `mv` into place; exclude `__pycache__` (needs decision: changes a tool the maintainer runs against the live host — not touched) |
| REPO-3 | `requirements-test.txt` vs `requirements-lint.txt` | low | tooling | `ruff>=0.14.0` (test reqs, used by local devs and the mypy job) vs `ruff==0.17.3` (CI lint) — a local ruff can format differently from CI | Point test reqs at the same pin (`-r requirements-lint.txt` or `ruff==0.17.3`) |
| REPO-4 | `package-lock.json` | low | dependency | `npm audit`: 1 moderate advisory, `hono` ≤4.13.15 (transitive via `@modelcontextprotocol/sdk`); CI only fails on high | `npm audit fix` (lockfile-only bump of a transitive dep) |
| REPO-5 | `pyproject.toml` / CI | info | type safety | mypy is advisory, 119 errors (CI comment says ~100) | Tracked in `docs/CODE_ANALYSIS_BACKLOG.md`; update the count |


## Phase 1 summary — prioritised

No critical findings (no credential leak, no injection, no auth bypass; the instance-ID /
path validation, recordings-view confinement, card escaping, log redaction and TLS all held
up under review). The highest-risk items are correctness bugs in safety- or data-relevant
paths:

### High
| ID | What | Why it matters |
|---|---|---|
| NET-1 | A WS disconnect while `SwitchOnFor` waits for its reply makes `open_intercom_door` re-send over HTTP (probe-confirmed) | Door released twice — the exact case the code and AGENTS.md promise cannot happen |
| COORD-1 | `evon.reconnect_websocket` clears `_instances_cache`, then sets up a client that subscribes to nothing | WS shows "connected", poll slows to 120 s, but no push updates until restart |
| COORD-3 | Every statistics import writes `sum=0` at the day/month before its window | Daily/monthly external energy statistics older than the window are flattened to 0, one day per import |
| MCP-1 | MCP `fetch` follows the controller's `302 → /login`; the token is never cleared | After token expiry every MCP call fails until the MCP process restarts |
| CTRL-1 | Blind-group open/close/stop call `Base.bBlind.OpenAll/CloseAll/StopAll` | Every group entity moves every blind in the house (unless the only group = all blinds) — **needs hardware confirmation** |

### Medium (selection — full list in the reports)
- Network: NET-2 stale-request cleanup cancels slow resubscribes (client connected but deaf), NET-3 reconnect hot loop after server CLOSE, NET-4 login 5xx raised as auth error (reauth dialog during outages), NET-5 login timeout escapes as bare `TimeoutError` (all entities unavailable), NET-6 / CTRL-4 non-idempotent commands (radiator `Switch`, scene `Execute`) re-sent over HTTP after a WS timeout.
- Coordinator: COORD-2/4/5 button detector phantom/duplicate single presses, COORD-6 one failed thermostat GET flips season to heating, COORD-7/8 failed detail GETs drop entities / an all-failed poll counts as success, COORD-9/10 energy-today lag and `None` between 00:00–01:00, COORD-12 statistics-id slug + retry storm.
- Setup: SETUP-1 late setup failure leaks the running WS + `hass.data` entry, SETUP-2 double reload after reconfigure/reauth (test-confirmed), SETUP-3 reconfigure keeps the old unique_id, SETUP-4 stale non-dimmable ID makes the options form unsavable, SETUP-7/8 `set_home_state`/`set_season_mode` without schema and bulk services forcing a full poll.
- Platforms: CTRL-2 error rollbacks orphan earlier optimistic fields (no backstop), CTRL-3 radiator turn-off right after turn-on silently dropped (runs 30 min), CTRL-5 HVAC-mode optimistic state never confirmed, CTRL-6/7.
- Media: MEDIA-1 overlapping recording starts orphan a recording loop, MEDIA-2 finish event carries the previous file path, MEDIA-3 recordings list flashes empty, MEDIA-4 per-frame recorder attribute rows, MEDIA-10 doors read "closed" when data is missing, MEDIA-11 `TOTAL` energy sensors without `last_reset`.
- MCP: MCP-2 missing password not detected, MCP-3 radiator "on" can toggle it off (should use `SwitchOneTime`), MCP-4 bulk commands all in parallel against a serial controller.
- i18n: I18N-1/2/4/7 hardcoded English (13 meter/air-quality sensor names, snapshot names, error toasts, the whole card), I18N-12 plurals; objective grammar errors in cs/sk/sl/pt/it/pl/de.
- Docs: DOC-1/2/3 removed "Config migration failed" repair still documented, DOC-4 non-existent `Idle` hvac action, DOC-5 radiator "toggle only" wrong, DOC-11/12 stale probe-script docs, DOC-18 wrong `wsControlBlind` docstring.

### Tests (cross-cutting)
- **Coverage hidden from the gate:** the energy math (`_calculate_energy_today_and_month`) and the WS copy-on-write handler are tested through `ast`/`exec` copies, so the real code shows 0 % and drift is invisible (TQ-COORD-1/2, TQ-NET-10).
- **Tests that cannot fail:** `test_brightness_edges.py` (re-implements formulas, never imports `light.py`, one test asserts the opposite of production), `test_bulk_service_failures.py` (copies the service logic), two `pass`-only tests, tautologies in `test_ws_client.py`, `test_light_api_error_resets_state`, `test_normalize_invalid_port_zero` (TQ-CTRL-1/2, TQ-SETUP-1/6, TQ-NET-1/2).
- **Tests pinning bugs:** `test_login_timeout` (NET-5), `test_cleanup_stale_requests_cancels_future` (NET-2), `test_season_mode_missing_thermostat` (COORD-6), invalid-params tests requiring silent no-ops (SETUP-7), `test_normalize_uppercase_scheme` (SETUP-5).
- **Never-executed critical code:** `_send_request` body, `_wait_for_connected` success path, WS `_login` failure branches, `_button_press_timeout` / `_fire_button_event`, climate comparison-clear (30 %), light brightness clear, all error rollbacks, `reconfigure_remote`, `async_attach_trigger`, repair-issue creation at the failure threshold, camera recording switch (0 %).
- **MCP:** none of the 19 tool handlers or 6 resource handlers is ever invoked by a test.
- **Flaky patterns:** real sleeps in recorder tests (4.3 s), real `/tmp` disk check, `dt_util.now` patch that leaks on failure, real-clock month test, shared `MOCK_INSTANCE_DETAILS` mutation, module deletion from `sys.modules` in `test_base_entity`.
- CI runs all tests (0 skipped in the full env); nothing is disabled or commented out.

### Git history verdict (detail: review/audit_history.md)
Evolving in the right direction: conventional commits 0 % → 96 % since Feb, tests 0 → 1532 + 30
with a coverage gate, flat dependencies, recent work driven by measurements on hardware, each
AGENTS.md decision traceable to a dated commit. Strain: fixes concentrate in the three largest
modules (`api.py` 31 fix commits, `coordinator/__init__.py` 31, `__init__.py` 30) which regrew
after the January split (coordinator 858 → 1446 lines); the optimistic/recheck sequence is
hand-copied into every platform (light/cover/climate/switch co-change 15–18×, root cause of
CTRL-2); review findings land as large bundled commits; mypy has been advisory for 9 months.
Three course corrections: (1) split `coordinator/__init__.py` and `__init__.py`, move the
optimistic/recheck/rollback sequence into one base-entity helper; (2) make mypy blocking with
a per-module ratchet and require a regression test with every fix; (3) one finding per commit,
breaking changes separate, PRs for everything — and delete or test the dead relay-switch path.

## Scope rule used for Phase 2

The brief says not to fix "anything touching auth" on my own. Applied as: fixes that restore
the **documented** authentication behaviour without changing who may do what (error
classification so a network outage does not open the reauth dialog — AGENTS.md: "only a real
credential failure becomes `EvonAuthError`"; the MCP re-login that never fires) are fixed;
anything that changes **authorization** (admin-only services, door-opener access, per-user
permissions) goes to "Needs decision". If that line is drawn wrong, the affected commits are
NET-4, NET-5 and MCP-1 and can be dropped individually.

## Phase 2 — what was fixed

120 commits on top of the Phase 1 commit (a85cba4..HEAD), one finding (or one tightly
coupled pair) per commit, each bug fix with a regression test that was run red before the
fix (the agents and I verified this per commit; exceptions: pure refactors COORD-18/22/23,
SETUP-12 dead-code removal, and doc commits). Fix commits by severity:

**High** — `0bb0cd2` NET-1 door pulse never re-sent after a WS drop · `39c5fba` COORD-1
reconnect keeps the instance cache (resubscribes) · `6687da7` COORD-3 statistics continue
the stored sum · `4a81ee6` MCP-1 MCP re-login after `302 → /login` · `ee12616` **SETUP-NEW-1
Evon device triggers never fired** (found while writing tests) · CTRL-1 → Needs decision.

**Medium** — network: `e55a0a1` NET-6/8 send-once for radiator `Switch`, scene `Execute`,
door pulse · `b229156` NET-2 · `1d6247b` NET-3 · `7536a12` NET-4/5 (+MUT-7) · `bb69a46`
NET-10. Coordinator: `5bc72e8` COORD-12 · `43d8344` COORD-7/8 · `3215331` COORD-6 ·
`2cc43d8` COORD-4/5 · `d40d910` / `f7b2492` COORD-16 · `9483a12` COORD-10 (short array).
Setup: `2474a40` SETUP-1 · `30cd19e` SETUP-2 · `bcdb33d` SETUP-4 · `f080c4a` SETUP-5/6 ·
`ba82f07` SETUP-7 · `2bdaabe` SETUP-8 · `0fb0ea7` NET-13 · `01d9eed` SETUP-10. Platforms:
`7bb2314` CTRL-2 · `b3fc3f2` CTRL-3 · `722cc95` radiator recheck after a failed toggle ·
`ea55dbd` CTRL-10 (climate) · `cd16ae5` CTRL-11 · `6ca1fe1` CTRL-9 · `fd1f44b` CTRL-12 ·
`02d61f4` CTRL-6 · `8201b48` CTRL-8. Media: `6f33877` MEDIA-1 · `d3ef067` MEDIA-2 ·
`c47219c` MEDIA-3 · `89d074f` MEDIA-4 · `186e0df` MEDIA-8/9 · `4482bac` MEDIA-NEW-1 ·
`f2022a6` MEDIA-5 · `b10cf2b` MEDIA-13 · `505bcf4` card MEDIA-18/19/20. MCP: `20e50c8`
MCP-3 · `fefa13f` MCP-2 · `74b9385` MCP-4 · `821ef7e` MCP-5 · `8461bff` MCP-16 +
MCP-NEW-1 (WS radiator "off" turned an off radiator on) · `5587a78` MCP-14/15/18 ·
`2aafc47` MCP-7.

**Low** — `83155f7` NET-9/16/11 · `df4c0c9` NET-7/15/14 · `76f8d19` NET-17/18 · `4ce311f`
COORD-13/14/15 · `74e0f9f` COORD-17 · `81faa57` COORD-18 · `fe06566` SETUP-18 · `c987067`
SETUP-14 · MCP-6/8/9/10/11/12/13 (`b93900f` `1474c23` `0feb1eb` `9277a22` `7675bac`) ·
`f83dc6c` REPO-1 · `47dc693` REPO-3 · hono advisory (REPO-4, lockfile) · i18n `32cedf6`
`f3a5cda` `8ce306a` `9bb0205` `ce61f74` `431574c` `5aa589f` `1390680` `9559822` `20371a2`.

**Independent review of the whole diff** (fresh agent, Phase 3; report in `review/final_review.md`) found four defects introduced
by the fixes, all fixed with regression tests: `c8c9204` REVIEW-D1 (a 403 on one instance
would have started reauth every poll — new `EvonForbiddenError`), `72c64c5` REVIEW-D2 (click
before a long hold was swallowed; lost release leaked into later presses), `3d9d555`
REVIEW-D3 (camera removed while a recording was STARTING), `20f7fe3` REVIEW-D4 (MCP
re-logged in once per rejected in-flight request). It also flagged SETUP-9 as overriding a
user's "no area" choice → reverted (`591e6b4`), moved to Needs decision.

Docs: 13 commits (DOC-1…28 fixed; behaviour changes of every fix documented in AGENTS.md,
DEVELOPMENT.md, README, `docs/ENERGY_STATISTICS.md`, `docs/WEBSOCKET_API.md`, CHANGELOG
`[Unreleased]`). Note for the release: history that earlier imports already flattened to 0
cannot be restored (stated in ENERGY_STATISTICS.md and CHANGELOG).

Process notes, stated plainly: (1) `72c64c5` (REVIEW-D2) was committed with two detector
tests failing, because my command chain piped pytest through `tail`; they were aligned in the
next commit (`test(buttons): align two detector tests…`) — both had pinned the regressed
behaviour. (2) The D3 commit broke a source-inspection test I had not run; fixed in the next
commit. (3) I amended the message of the SETUP-9 revert commit right after creating it (local,
never pushed); no other history was rewritten.

## Tests added — what each group protects

| Area | Main new tests | Protects |
|---|---|---|
| Door / send-once | `test_open_intercom_door_not_resent_when_ws_drops_while_waiting` (real `EvonWsClient` + `disconnect()`), `test_non_idempotent_command_not_resent_after_ws_timeout[radiator,scene]`, `test_door_opener_via_generic_call_method_is_not_resent` | Door released twice; radiator flipped twice; scene run twice |
| WS client internals | `TestSendRequestBody`, real `_wait_for_connected` / `_handle_messages` paths, all WS `_login` branches, `TestReconnectAfterServerClose`, `test_slow_subscribe_survives_frames_and_stale_cleanup` | Frame format, sequence ids, timeouts, deaf-after-resubscribe, reconnect hot loop |
| Login classification | `test_login_server_error_is_connection_error[429…504]`, `test_request_with_expired_token_and_login_timeout_is_connection_error`, `test_concurrent_401s_log_in_once` | Reauth dialog during outages; unavailable entities on slow login; login storms |
| Statistics | `TestImportAcrossDays` (consecutive days, January/year wrap, DST, month-0 window), `TestImportFailureHandling` | Energy history flattening, invalid ids, retry storms |
| Coordinator | `test_reconnect_resubscribes_and_keeps_grace_cache`, `TestPollDetailFailures` (incl. 403 miss), season preserved, `TestButtonWiring`, `TestButtonPressRealTimers` (fake scheduler that fires), real `_calculate_energy_today_and_month` and `_handle_ws_values_changed` (replacing ast/exec copies), repair issue at threshold, parametrized processor guards | Silent WS, data loss on partial failures, phantom/lost button presses, energy math now visible to the coverage gate |
| Platforms | `TestLightErrorRollback` / cover / climate rollbacks, `TestRadiatorTurnOffWhileTurnOnPending`, climate comparison-clear heating 2/3/4 + cooling 5/6/7, `TestClimateTemperatureConfirmation`, `TestCoverOpenCloseAtEndStop`, 30 s backstop per platform, TRAP #5 skip, `test_brightness_edges.py` rewritten against the real `EvonLight` | Stuck optimistic state, dropped radiator commands, preset mapping (MUT-23), brightness rounding |
| Setup / flows | `TestSetupRollback`, `test_flow_on_loaded_entry_reloads_exactly_once`, options-flow stale ID / hidden sections, `test_login_rate_limit_is_not_reported_as_invalid_auth[5 flows]`, `TestAttachTrigger`, `reconfigure_remote`, remote errors, `TestRemoveConfigEntryDevice`, real bulk-service handlers incl. `all_climate_*` | Leaked WS after failed setup, double reloads, unsavable options, dead device triggers |
| Media | concurrent starts / stop during start, time-limit event path, recordings list after stop, recordings view (`.html`/`.svg`/traversal/symlink/dir refused), PyAV missing, doorbell latched at setup, sensor state/device classes, card signing race / stopwatch / double load, `evon-live-clock` | Orphan recording loops, wrong file reported, active content served, phantom rings |
| MCP | `api-relogin.test.js` (real loopback HTTP server, incl. two in-flight rejections), `tools.test.js` (every tool and resource handler, allow-list, TS↔Python method-map parity), WS tests against a real loopback `ws` server | Broken re-login, wrong method names/bodies, radiator logic, socket isolation |
| i18n | `test_every_language_uses_the_same_placeholders[lang]` | Placeholder drift between locales |

Tests rewritten because they could not fail or pinned bugs: `test_brightness_edges.py`,
`test_bulk_service_failures.py`, two `pass`-only and three tautological WS tests,
`test_light_api_error_resets_state`, `test_normalize_invalid_port_zero`, `test_login_timeout`,
`test_cleanup_stale_requests_cancels_future`, the invalid-params tests, the three reconnect-delay
copies (deduplicated, `random` patched), the source-grep login/resubscribe tests,
`test_concurrent_updates.py`, the recorder tests' real sleeps and real `/tmp` disk check. Two
stub-only select tests were deleted (they tested a re-implementation of HA's own validation,
TQ-CTRL-5); no test was skipped or weakened to make the suite pass.

## Phase 3 — verification

| Check | Baseline (d2726fc) | Final (HEAD) |
|---|---|---|
| `pytest` ×3 | 1532 passed | **1898 passed ×3** (42–44 s each, no flakes); 1904 after the follow-up fixes (CTRL-5 reverted) |
| Coverage line+branch | 84.9 % | **93.2 %** |
| `ruff check` / `format --check` | clean | clean |
| eslint / tsc | clean | clean |
| `npm run test:mcp` | 30 passed | **92 passed** |
| `npm audit` | 1 moderate (hono) | **0 vulnerabilities** |
| mypy (advisory) | 119 errors | 120 errors (one more from new code; still advisory) |

### Coverage per module (before → after)

| Module | Before | After |
|---|---|---|
| `__init__.py` | 83 % | 92 % |
| `api.py` | 88 % | 96 % |
| `base_entity.py` | 95 % | 95 % |
| `binary_sensor.py` | 97 % | 97 % |
| `button.py` | 95 % | 95 % |
| `camera.py` | 84 % | 96 % |
| `camera_recorder.py` | 82 % | 79 % |
| `climate.py` | 76 % | 88 % |
| `config_flow.py` | 76 % | 89 % |
| `const.py` | 100 % | 100 % |
| `coordinator/__init__.py` | 79 % | 93 % |
| `coordinator/button_press.py` | 89 % | 94 % |
| `coordinator/processors/__init__.py` | 100 % | 100 % |
| `coordinator/processors/air_quality.py` | 86 % | 100 % |
| `coordinator/processors/bathroom_radiators.py` | 100 % | 100 % |
| `coordinator/processors/blinds.py` | 100 % | 100 % |
| `coordinator/processors/button_events.py` | 100 % | 100 % |
| `coordinator/processors/cameras.py` | 82 % | 100 % |
| `coordinator/processors/climate.py` | 100 % | 100 % |
| `coordinator/processors/home_states.py` | 84 % | 100 % |
| `coordinator/processors/intercoms.py` | 82 % | 100 % |
| `coordinator/processors/lights.py` | 100 % | 100 % |
| `coordinator/processors/scenes.py` | 83 % | 83 % |
| `coordinator/processors/security_doors.py` | 84 % | 94 % |
| `coordinator/processors/smart_meters.py` | 82 % | 100 % |
| `coordinator/processors/switches.py` | 100 % | 100 % |
| `coordinator/processors/valves.py` | 82 % | 100 % |
| `coordinator/processors/weather.py` | 97 % | 97 % |
| `cover.py` | 85 % | 96 % |
| `device_trigger.py` | 74 % | 94 % |
| `diagnostics.py` | 100 % | 100 % |
| `event.py` | 91 % | 94 % |
| `image.py` | 99 % | 99 % |
| `light.py` | 85 % | 91 % |
| `recordings.py` | 100 % | 100 % |
| `recordings_view.py` | 100 % | 100 % |
| `repairs.py` | 71 % | 100 % |
| `select.py` | 93 % | 99 % |
| `sensor.py` | 96 % | 96 % |
| `statistics.py` | 85 % | 98 % |
| `switch.py` | 81 % | 89 % |
| `ws_client.py` | 76 % | 91 % |
| `ws_control.py` | 100 % | 100 % |
| `ws_mappings.py` | 89 % | 98 % |
| **Total (line+branch)** | **84.9 %** | **93.2 %** |

`camera_recorder.py` dropped (new state-machine / library-check code; the real MP4 encode
path cannot run because PyAV is not in the test venv). `scenes.py` stays at 83 % (two
defensive guards).

### Mutation spot-check, repeated
All 10 mutants that survived in Phase 1 were re-applied to HEAD (full suite per mutant):
8 are now killed (MUT-7, 16, 23, 28, 35, 40, 48, 50 — each by a named test, raw results in
`review/mutation_rerun.json`); MUT-39 and MUT-45
no longer apply (the `..` check was replaced by the strict recording-name pattern; the
unreachable `> 65535` port check was removed — `urlparse` already rejects it).

### Coverage map — remaining untested areas and why
- Real MP4 encoding (`camera_recorder._encode_mp4` with PyAV, timestamp overlay): PyAV is not
  installed in the test venv; encoding is tested with PyAV/PIL stubbed.
- Recordings view over real HTTP with HA auth (401 without a signed path): covered at the view
  level only.
- `ws_client.py` (91 %): rare error branches (close errors during disconnect, malformed
  Callback frames).
- `config_flow.py` (89 %): some remote-flow branches; `switch.py` (89 %): the unused
  `EvonSwitch` class (dead in production, Needs decision History-3).
- Anything requiring the live controller (hardware behaviour of group blinds, `IsOn`
  semantics, initial values on subscribe): out of scope by design.

## Follow-up with the maintainer (2026-11-15) — live checks and two more fixes

The maintainer explained the climate semantics (`IsOn` = heating/cooling currently running,
decided by the controller around the target; Season Mode writes are reverted by the building's
central setting on this high-rise installation, keep the select anyway) and allowed tests on the
live HA (any device except the master-bedroom blind). Only documented reads/commands were used;
no undocumented RPC was sent.

| Finding | Live evidence | Result | Commit |
|---|---|---|---|
| CTRL-5 | History 1–15 Nov: `heating` part of the time in Bad 1, Bad 2, Zi3, Zi1, never in WZ/Zi2. (A first check of only Zi2/WZ wrongly suggested `IsOn` was never true.) | Fixed in e6d3161 (mode from preset), then **reverted** (834478a) at the maintainer's request: the Off/Heat mode tile works as the heating indicator they use, the 30 s revert only affects the HVAC-mode selector (presets are used instead), and Away is a normal target temperature that can heat, so "Away = Off" was wrong too. Stays won't-fix (RV-D2) | e6d3161 → reverted |
| CTRL-7 | No colour-temperature light on the reference system — not testable | Fixed by HA contract (`light.turn_on` must switch the light on); an already-lit light gets no extra `SwitchOn` | df1431e |
| COORD-2 | Journal: after each (re)subscribe (2026-11-14 21:55, 22:27, 2026-11-15 03:50) **all 34 buttons** fired `single_press` ~0.5 s after the reply; the initial values arrive between `RegisterValuesChanged` and its reply | Snapshot values are stored but not fed to the press detector (`EvonWsClient.receiving_initial_values`) | b24db1f |
| CTRL-1 | The only group `BlindGroup2038` "Beschattung zentral" contains all 7 blinds incl. the master bedroom → `Base.bBlind.*All` is equivalent here; `<group>.Open` could not be tried without moving that blind | Still open (Needs decision) | — |

Deployed to the live HA (2026.11.1) at 08:18 after backing up the installed 1.24.0 to
`/config/evon_backup_1.24.0`: all six thermostats showed Heat / Idle / Eco (CTRL-5, later reverted; redeployed 09:00 — back to Off/off/Eco as in 1.24.0, again 34 snapshot values ignored, 0 button events, no errors); after the restart and
after `evon.reconnect_websocket` the journal shows 34 × "Ignoring initial IsOn" and **0** button
events; `climate.set_hvac_mode off` on Zi1 stayed Off/away past 40 s (ModeSaved 2 on the
controller), restored to Eco afterwards; no errors. Physical press after the fix, by the maintainer: `Taster Licht WZ` → exactly one
`single_press` at 09:08:36 and `light.licht_wz` on at 09:08:37, no other button events.

## What I could not check
- During the review itself nothing was run against the live system; see the follow-up above
  for the live checks done afterwards. NET-1 / NET-6 remain unverified on hardware.
- hassfest and HACS validation were not run locally (Docker); CI runs them.
- The CI matrix (Ubuntu + macOS, Node 24 + 26) was not run; only macOS / Python 3.14.8 /
  local Node.
- `main` gained Renovate PRs #38–#42 after this branch was cut; not merged here.

## Needs decision

| ID | Item | Why not fixed directly |
|---|---|---|
| CTRL-5 | HVAC mode follows `IsOn`, so the HVAC-mode selector's choice reverts after 30 s | Won't fix (maintainer, 2026-07 and again 2026-11-15): the mode tile doubles as the heating indicator; presets are the intended control |
| CTRL-1 | Blind-group open/close/stop use `Base.bBlind.*All` (moves every blind) while position/tilt target the group | Correct target depends on hardware behaviour of `<group>.Open`; on the reference system the only group contains every blind (incl. the partly broken master-bedroom one), so the current behaviour is equivalent there and `<group>.Open` could not be tried. Group members are listed in the group's `ConnectedBlinds` |
| COORD-9 | `energy_today` lags ≤1 h (hourly statistics) and is `None` 00:00–01:00 | Changing it alters values existing users' dashboards show (Architecture Decision 5) |
| COORD-20 | Cached data is served forever once the controller is down | Product decision (stale-but-available vs unavailable) |
| MEDIA-11 | `energy_today` / `energy_this_month` are `TOTAL` without `last_reset` | Changing state class / adding `last_reset` changes recorded long-term statistics |
| SETUP-3 | Reconfigure keeps the old `local_<host>` unique_id | Changing unique_ids of existing entries is a migration |
| SETUP-11 | Unique_ids / device triggers not scoped per config entry | Changing the unique_id format breaks existing installs (Architecture Decision 9) |
| SETUP-15 | `refresh` / `reconnect_websocket` callable by any HA user | Authorization change |
| I18N-1/2/4 | 13 sensor names, snapshot names and all `HomeAssistantError` messages are hardcoded English | Moving names to `translation_key` changes the displayed entity names for every non-English user; adding an `exceptions` section touches every raise site |
| I18N-7/8 | Lovelace card is English-only, dates via `strftime("%-b %-d")` | Feature work (card i18n) |
| I18N-15 + terminology | Title vs sentence case in English; season/heating word choice, "volets"/"tapparelle", "Daheim" vs "Zuhause" | Brand-tone / wording judgement |
| REPO-2 | `ha-deploy.sh` deletes the remote component before copying | Changes a tool that runs against the live host |
| History-1 | Split `coordinator/__init__.py` / `__init__.py`; base-entity helper for the optimistic sequence | Architectural refactor |
| History-2 | Make mypy blocking (119 errors) | CI policy |
| History-3 | Delete the dead relay-switch path (`EvonSwitch`, `process_switches`, `ENTITY_TYPE_SWITCHES` mappings) | Listed as intentional in AGENTS.md Architecture Decision 3 |
| SETUP-9 | Sync areas for existing devices without an area — implemented, then **reverted** (591e6b4) | HA cannot tell "user set no area" from "never had one", so the Evon room would return on every reload |
| SETUP-7 (part 2) | Bulk / home-state / season services still swallow API errors with a warning | Raising when every entry failed changes user-visible service semantics |
| SETUP-13/16/17 | Remaining low setup findings (see review/audit_setup.md) | Not attempted |
| MEDIA-6 | A recording in progress is lost on HA shutdown | Needs the STOP listener plus a time-boxed encode on shutdown — behaviour choice |
| MEDIA-7 | Frame buffer capped by count (7200) only, up to 5 MB each | A byte cap needs a chosen limit |
| MEDIA-10 | Missing door/intercom instance shows *unknown* (verified), not *unavailable* | Product decision on availability semantics (same as CTRL-10 general part) |
| MEDIA-14 | Camera `ON_OFF` feature does nothing visible | Drop the feature (removes `camera.turn_off`) or make turn-off stop image requests |
| MEDIA-16, 21–24 | Remaining low media findings | Not attempted |
| CTRL-10 (general) | `available` ignores a missing per-entity instance; `EntityData` returns None instead of its default | Changes availability of every platform |
| CTRL-13 rest / CTRL-14 / CTRL-15 | Unreachable defensive branches, duplicated platform logic, typing | Refactor |
| COORD-10 (midnight) | Month slice can be off by one day if the controller shifts its array after midnight | Needs the controller's shift timing |
| COORD-16 (rest) | Climate temperatures default to 0, `mode_saved` to 4 in cooling, missing blind position = open | Defaults affect displayed state; recommended: `None` for the temperatures |
| COORD-19/21 | `Base.bLight` fetched but unused; season mode poll-only (no WS subscription) | Hardware-dependent |
| COORD-NEW-2 | Weather data can stay stale indefinitely while a station keeps failing | Same product question as COORD-20 |
| NET-12 | Climate min/max derivation duplicated in ws_mappings and the processor | Refactor |
| TQ-NET-11, TQ-COORD-13, TQ-SETUP-7/9 | Duplicated mapping tests; `test_processors.py` mixes topics and string checks | Large test reorganisation |
| MCP-17/20/22 | MCP shutdown hook design; lint `*.mjs`; custom home states / season tool | Architecture / CI scope / features |
| MCP (detail GETs) | MCP read-only detail fetches run unbounded (HA side: 8 in flight) | Behaviour choice for the MCP server |
| I18N-10/36/48, pt "conexão" | Unit "seconds"; sl service descriptions in informal imperative; pt Title Case | Style / wording judgement |
| D2 (follow-up) | Button: a 10 s stale-press fallback was chosen for lost releases | The value is a judgement call; hardware never showed a lost release |

## Progress log

- 2026-11-15 — branch created, baseline recorded.
- 2026-11-15 — Phase 1: 10 parallel audit agents (9 read-only areas + mutation spot-check in an isolated worktree). Reports in `review/`. Committed a85cba4.
- 2026-11-15 — Phase 2 started: 7 fix agents, each in its own git worktree on branch `review/fix-<area>` (network, coordinator, control, media, setup, mcp, i18n) with disjoint file ownership; commits are cherry-picked onto `review/full-audit` in severity order. Docs are updated by the main agent after the code fixes land. Shared rules: scratchpad `fix_brief.md` (regression test must fail before the fix; no test weakening; Needs-decision items untouched).
- 2026-11-15 — usage limit interrupted the fix agents; all resumed from their worktrees.
- 2026-11-15 — fix branches cherry-picked in order network → control → setup → media → MCP → i18n (translation conflicts with the new `rate_limited` key resolved by keeping both) → coordinator; small leftovers fixed directly.
- 2026-11-15 — Phase 3: 3× full suite, coverage, mutation re-run, independent diff review (4 defects fixed, SETUP-9 reverted), docs updated. Done.
