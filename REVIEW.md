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

## Needs decision

| ID | Item | Why not fixed directly |
|---|---|---|
| CTRL-1 | Blind-group open/close/stop use `Base.bBlind.*All` (moves every blind) while position/tilt target the group | Correct target depends on hardware behaviour of `<group>.Open`; needs a check on the controller by the maintainer (probing undocumented calls on the live controller is off-limits, see memory note on WS RPCs) |
| CTRL-5 | Climate HVAC mode is commanded via presets but confirmed via `IsOn` | Needs real data on what `IsOn` means for `WriteFreezeMode`; changes user-visible HVAC semantics |
| CTRL-7 | Colour-temperature-only `turn_on` on an off RGBW light never sends `SwitchOn` | Depends on whether `SetColorTemp` powers the light on |
| COORD-2 | Possible phantom `single_press` on every WS (re)subscribe from initial `IsOn=False` values | Depends on whether the controller sends initial values for `SmartCOM.Switch`; check the journal for `Button event fired … single_press` right after `Subscribed to N instances`. The obvious fix (ignore orphan `False`) would break the documented "swallowed first True" double-press pattern |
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

## Progress log

- 2026-11-15 — branch created, baseline recorded.
- 2026-11-15 — Phase 1: 10 parallel audit agents (9 read-only areas + mutation spot-check in an isolated worktree). Reports in `review/`. Committed a85cba4.
- 2026-11-15 — Phase 2 started: 7 fix agents, each in its own git worktree on branch `review/fix-<area>` (network, coordinator, control, media, setup, mcp, i18n) with disjoint file ownership; commits are cherry-picked onto `review/full-audit` in severity order. Docs are updated by the main agent after the code fixes land. Shared rules: scratchpad `fix_brief.md` (regression test must fail before the fix; no test weakening; Needs-decision items untouched).
