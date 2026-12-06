# evon-ha git history audit (398 commits, 2026-01-14 .. 2026-11-14, branch review/full-audit)

Method: read-only git (log/show/ls-tree/grep on historic revs). Scripts: churn.py, trends.py, fixes.py, hyg.py in this scratchpad.
394 non-merge commits, 4 merges (all 2026-11-02/03, PRs #34-#36), 50 tags.

## 1. Churn hotspots (code files; version-bump files flagged)

| commits | file | fix-commits |
|---|---|---|
| 77 | custom_components/evon/__init__.py | 30 |
| 65 | api.py | 31 |
| 64 | const.py | 19 |
| 60 | manifest.json (mostly version bumps) | 14 |
| 57 | coordinator/__init__.py (since 2026-01-30; + 21 as coordinator.py before) | 31 |
| 46 | package.json (version bumps/deps) | 10 |
| 41 | config_flow.py | 15 |
| 34 | climate.py / switch.py | 12 / 10 |
| 33 | light.py | 11 |
| 29 / 28 / 27 | sensor.py / cover.py / ws_client.py | 11 / 10 / 13 |
| 26 | src/index.ts | - |
| 18 | camera_recorder.py | 11 (61% of its commits are fixes) |
| 10 | src/ws-client.ts fixes | |

Fix ratio overall: 131/394 commits are fix-type. The three files with >30 fixes each (api.py, coordinator/__init__.py, __init__.py) are also the three largest Python files -> they are the defect magnets.

Top co-change pairs (source files, commits with <=12 src files):
__init__.py+const.py 28; __init__.py+coordinator 27; api.py+const.py 27; __init__.py+api.py 25; cover+light 18; climate+light 17; climate+cover 16; light+switch 15; config_flow+strings.json 13.
Reading: const.py is a hub everything touches; light/cover/climate/switch move together (the optimistic/recheck pattern is copy-implemented per platform, so every change to it is a 4-file change).

## 2. Architecture phases

| phase | dates | key commits |
|---|---|---|
| MCP server, HTTP only, single index.ts | 01-14 | 5b3590f |
| HA integration HTTP polling, single coordinator.py; 23 tags in ~36 h (v1.0.0-v1.8.2) | 01-15/16 | 58a459e, 500f7a7 (base_entity) |
| first tests (pytest-homeassistant-custom-component) | 01-26 | 42ebcce |
| MCP split into tools/ + resources/; coordinator package + processors | 01-30 (v1.12) | 6af33ea, 0cb353f |
| WebSocket push (v1.13), WS-first control + ws_control.py (v1.14) | 01-31 | 3b55a65, f8639cb |
| optimistic "settling period" | 02-02 | 0ec48cb |
| WS-native names canonical (Amzn* only in HTTP fallback) | 02-10 | 52e3fda |
| deep analysis sweep -> CODE_ANALYSIS_BACKLOG (74 issues, 68 fixed); conventional commits start; docs/plans | 02-13/14 | 2e1bb9c, f3b2672 |
| buttons + standalone ButtonPressDetector | 02-17 | 050d44a, 243aed5 |
| relay outputs: switch -> light platform migration (breaking, v1.20) | 02-22 | 57fa9c9 |
| refresh-after-command oscillation: settling (Feb) -> "always refresh" (04-22, 0762a9e) -> scheduled recheck + 5 s quiesce (05-28, 8319547..e6b9526, v1.22) -> skip recheck when device already reported (10-16, 031d087) | 02-04..10 | |
| copy-on-write WS/poll merge, RV review fixes | 05-29, 07-06 | 9e04f5d, 8554519, da74d6b |
| Python 3.14 / HA 2026.x | 08-06 | f24eec7 |
| HA-compliance (hassfest, deprecations), CHANGELOG split, relay host constant | 10-12 (v1.23) | 1618718, 0f2bc3c, a87a285, 2702f6f |
| controller-aware throttling: WS semaphore, cheap 120 s poll, poll-correction metrics; weather proxy; door opener | 10-13..16 (v1.24) | 5a6509a, b4c1c01, 8e07cdc, 77e0240 |
| security hardening, HA 2026.11, pytest-homeassistant | 11-02..14 (v1.25 unreleased) | 2fb3b1a, 1b94b86, 2fd6d09, 72b671a |

Converging or drifting? Converging on the AGENTS.md design: every AGENTS.md "Architecture Decision" and "Note #6/#7" maps to a dated commit, and later commits refine rather than replace (e.g. recheck pattern 05-28 -> device_reported_target 10-16). Evidence of drift/strain:
- coordinator/__init__.py grew 858 -> 1446 lines (v1.17.1 -> HEAD) after being split out of a 584-line coordinator.py; the processor split moved parsing out but poll scheduling, WS merge, energy, weather, button detection, poll-correction stats all re-accumulated in one module. Same for __init__.py (1013 lines: setup, services, migration, stale cleanup, stop hook).
- The post-command refresh policy flipped direction 3 times in 8 months. The user's memory file "design_state_check_timing.md" ("immediate refresh after command is intentional ... do not add artificial delay") describes the pre-v1.22 behaviour and is now contradicted by the code (5 s scheduled recheck) — stale memory worth correcting.

## 3. Half-finished migrations, abandoned approaches, reverts

Reverts: 46bdf6c Revert "Add camera support" (01-15; camera re-added 02-02 a3d72a2). fc4e47b pytest-asyncio floor revert (02-14). No other git reverts.
Added then removed:
- event.py: added 0697718 (v1.4.0), removed d30cf7e (v1.4.1, same day), re-added 9d20eac/050d44a (Feb).
- logbook.py: added 1f78c22 (v1.3.2), deleted c0d2493 (v1.9) — never re-added.
- device_trigger.py: deleted c0d2493, re-added 00b8302.
- "settling period" (0ec48cb) -> replaced by quiesce/recheck (05-28).
- WS_RECEIVE_TIMEOUT removal needed two commits (4e407d4 07-20, completed 0293c21 08-24 "complete ... removal").
- pytest-homeassistant-custom-component (01-26) -> pytest-homeassistant (72b671a, 11-14).
Half-finished:
- Relay switch -> light migration (02-22) left a dead path: coordinator/processors/switches.py `process_switches()` unconditionally `return []`, yet it is still called (coordinator/__init__.py:303), and switch.py:89 `EvonSwitch` (~110 lines) + ENTITY_TYPE_SWITCHES WS mappings remain. AGENTS.md declares this intentional ("retained for future switch classes"), but it is untestable live code paying maintenance in every light/switch co-change (15 co-changes).
- mypy: added to CI 02-07 (5351709) and still `continue-on-error` with ~100 errors (ci.yml:48); 9 months advisory.
- pip-audit advisory since introduction (ci.yml:41).
- Root-level probe scripts ws-security-door.mjs / ws-switch-listener.mjs are still tracked (last touched 06e68ec) while AGENTS.md says ad-hoc probes belong in gitignored scripts/.
- docs/plans + docs/superpowers: historical plans, labelled as such.
TODO/FIXME/XXX/HACK in custom_components, src, tests, tests-mcp: 0 at every one of the 61 sampled revs (all tags + 11 samples) and 0 at HEAD. Debt is tracked externally instead: docs/CODE_ANALYSIS_BACKLOG.md (5 open: 4 won't-fix, 1 deferred C-H7; its "suite size" note is stale: says 1337 tests at v1.23). Suppressions (noqa/type: ignore/pragma/eslint-disable) at HEAD: 5.

## 4. Trends
| point | date | #commit | py tests | mcp tests | HA py LOC | TS LOC | card JS | TODO/FIXME | npm deps | npm devDeps | req-txt lines | manifest reqs | 3 largest files (lines) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| #1 | 2026-01-14 | 1 | 0 | 0 | 0 | 464 | 0 | 0 | 4 | 0 | 0 | - | index.ts 464 |
| v1.0.0 | 2026-01-15 | 12 | 0 | 0 | 932 | 787 | 0 | 0 | 4 | 0 | 0 | 0 | index.ts 787; api.py 228; cover.py 155 |
| v1.3.0 | 2026-01-15 | 39 | 38 | 0 | 2480 | 1047 | 0 | 0 | 2 | 2 | 3 | 0 | index.ts 1047; sensor.py 555; coordinator.py 290 |
| #41 | 2026-01-15 | 41 | 38 | 0 | 2376 | 1047 | 0 | 0 | 2 | 2 | 3 | 0 | index.ts 1047; sensor.py 380; coordinator.py 290 |
| v1.10.1 | 2026-01-28 | 81 | 53 | 0 | 3334 | 1090 | 0 | 0 | 2 | 5 | 6 | 0 | index.ts 1090; coordinator.py 528; api.py 363 |
| #81 | 2026-01-28 | 81 | 53 | 0 | 3334 | 1090 | 0 | 0 | 2 | 5 | 6 | 0 | index.ts 1090; coordinator.py 528; api.py 363 |
| v1.12.0 | 2026-01-30 | 109 | 132 | 0 | 4658 | 1220 | 0 | 0 | 3 | 5 | 6 | 0 | config_flow.py 602; api.py 592; cover.py 402 |
| v1.13.0 | 2026-01-31 | 110 | 164 | 0 | 5569 | 2025 | 0 | 0 | 4 | 6 | 6 | 0 | ws-client.ts 772; config_flow.py 623; api.py 592 |
| v1.14.0 | 2026-01-31 | 111 | 259 | 0 | 6760 | 2025 | 0 | 0 | 4 | 6 | 6 | 0 | api.py 833; ws-client.ts 772; ws_client.py 626 |
| #121 | 2026-02-02 | 121 | 288 | 0 | 7778 | 2025 | 0 | 0 | 4 | 6 | 6 | 0 | api.py 900; ws-client.ts 772; ws_client.py 624 |
| v1.15.0 | 2026-02-02 | 129 | 430 | 0 | 8221 | 2025 | 0 | 0 | 4 | 6 | 6 | 0 | api.py 943; ws-client.ts 772; ws_client.py 695 |
| v1.16.0 | 2026-02-07 | 144 | 501 | 5 | 9290 | 2054 | 0 | 0 | 4 | 6 | 6 | 0 | api.py 954; ws-client.ts 801; ws_client.py 778 |
| #161 | 2026-02-08 | 161 | 498 | 8 | 9464 | 2176 | 0 | 0 | 4 | 6 | 7 | 0 | api.py 958; ws-client.ts 846; ws_client.py 791 |
| v1.17.1 | 2026-02-11 | 187 | 874 | 8 | 10469 | 2183 | 279 | 0 | 4 | 6 | 8 | 0 | api.py 967; ws_client.py 868; coordinator/__init__.py 858 |
| #201 | 2026-02-14 | 201 | 994 | 8 | 10446 | 2228 | 279 | 0 | 4 | 6 | 8 | 0 | api.py 1003; ws-client.ts 870; ws_client.py 868 |
| #241 | 2026-02-15 | 241 | 1136 | 14 | 10762 | 2452 | 279 | 0 | 4 | 6 | 7 | 0 | api.py 1007; ws-client.ts 972; ws_client.py 935 |
| v1.18.0 | 2026-02-15 | 242 | 1136 | 14 | 10762 | 2452 | 279 | 0 | 4 | 6 | 7 | 0 | api.py 1007; ws-client.ts 972; ws_client.py 935 |
| v1.20.0 | 2026-02-22 | 267 | 1160 | 14 | 11408 | 2452 | 279 | 0 | 4 | 6 | 7 | 0 | api.py 1012; ws-client.ts 972; coordinator/__init__.py 943 |
| #281 | 2026-03-12 | 281 | 1160 | 14 | 11518 | 2453 | 279 | 0 | 4 | 6 | 7 | 0 | api.py 1029; ws-client.ts 972; coordinator/__init__.py 947 |
| v1.21.0 | 2026-03-24 | 291 | 1171 | 14 | 11552 | 2472 | 279 | 0 | 4 | 6 | 7 | 0 | api.py 1029; ws-client.ts 972; coordinator/__init__.py 948 |
| #321 | 2026-07-06 | 321 | 1234 | 14 | 11854 | 2469 | 279 | 0 | 4 | 6 | 7 | 0 | coordinator/__init__.py 1045; ws-client.ts 970; ws_client.py 963 |
| v1.22.0 | 2026-08-07 | 334 | 1265 | 14 | 12125 | 2469 | 279 | 0 | 4 | 6 | 7 | 0 | coordinator/__init__.py 1118; ws_client.py 997; ws-client.ts 970 |
| v1.23.0 | 2026-10-12 | 357 | 1313 | 23 | 12287 | 2555 | 279 | 0 | 4 | 6 | 7 | 0 | coordinator/__init__.py 1121; ws-client.ts 1047; ws_client.py 1000 |
| #361 | 2026-10-13 | 361 | 1321 | 23 | 12395 | 2576 | 279 | 0 | 4 | 6 | 7 | 0 | coordinator/__init__.py 1129; ws-client.ts 1047; __init__.py 1012 |
| v1.24.0 | 2026-10-16 | 375 | 1425 | 25 | 13570 | 2576 | 530 | 0 | 4 | 6 | 7 | 0 | coordinator/__init__.py 1420; api.py 1065; ws-client.ts 1047 |
| #398 | 2026-11-14 | 398 | 1475 | 30 | 13762 | 2635 | 546 | 0 | 4 | 6 | 9 | 0 | coordinator/__init__.py 1446; api.py 1108; ws-client.ts 1047 |
Notes: py tests = `def test_`/`async def test_` lines (1475 at HEAD; AGENTS.md says 1532 incl. parametrization). tests/ LOC: 1616 (v1.10.1) -> 14168 (v1.17.1) -> 22705 (v1.22.0) -> 26275 (HEAD), i.e. tests ~1.9x the integration's 13.8k LOC. Dependencies flat: 4 npm deps, 6 devDeps since v1.13; manifest `requirements` empty throughout; requirements-*.txt 3 -> 9 lines (requirements-lint.txt added for pinned ruff/pip-audit). Test growth was step-wise around review sweeps (v1.12 +72, v1.15 +142, v1.17.1 +376, 02-14/15 +262), flat Feb 22 - Jul (1160 -> 1234) while code grew.
Largest files now: coordinator/__init__.py 1446, api.py 1108, src/ws-client.ts 1047, ws_client.py 1023, __init__.py 1013, config_flow.py 892, sensor.py 796, cover.py 618, card JS 546, camera_recorder.py 506.

## 5. fix commits without tests (last 150 commits)
59 fix-type commits; 42 touched tests in the same commit. The 17 that did not:

| commit | bug | regression test now? |
|---|---|---|
| 9d7e8bf | card: camera action buttons off-centre when wrapped (CSS) | none (CSS; card.test.js has no layout test) — acceptable |
| 37f3708 | ha-logs.sh read only last 100 journal lines | none (script) — acceptable |
| 263f0e6, f52f077, 5ee0fe7 | npm audit bumps (flatted, minimatch, hono) | n/a (npm audit in CI) |
| f6a658e | CI npm audit failure | n/a |
| 1b0b41e, 92f92ab | HA floor bumps; 92f92ab also: pass config_entry= to DataUpdateCoordinator | implicitly covered by HA harness (deprecation fixture) |
| 5e5f769 | ruff import order | n/a |
| 9d5cd7d, a86e2e3 | missing translations / py.typed / manifest keys | covered now by test_translations.py parity |
| 09a4ddc | connection-failed and WS-disconnect repair issue IDs shared across config entries (collision with 2 entries) | WS-disconnect per-entry ID covered (test_coordinator.py:670+); connection_failed_{entry_id} creation and async_remove_entry cleanup of both: NOT found in tests -> missing |
| dbc684a | MCP list_lights / light_control_all ignored relay, RGBW and group light classes (only LightDim) | deviceKindOf("SmartCOM.Light.Light") in tests-mcp/helpers.test.js:31, but filterLightDevices() itself and the list_lights output are not tested -> partial gap |
| c9bd978 | API built its own SSL context on the event loop (blocking) instead of HA session callback | covered now (test_api.py:106 get_session=callback) |
| c91155d | multi-fix: reauth flow, repair cleanup, WS notification, task names | reauth covered (test_config_flow.py); repair cleanup on remove_entry: same gap as 09a4ddc |
| 6e7d0db | non-dimmable dropdown listed non-dimmable lights | no options-flow test filtering the dropdown found (non_dimmable only in conftest/test_constants) -> likely missing |
| c59ebdb | (a) async_add_external_statistics wrongly run in executor; (b) empty-ID button instances collide; (c) missing strings | (a) test_statistics.py patches it but no assertion it runs on loop; (b) no empty-ID test in test_button_events/test_processors -> missing; (c) covered by translations parity |

## 6. Commit hygiene
- Size: median 4 files / 82 lines; p90 14 files / 588 lines; 25 commits >1000 lines, 15 commits >20 files. Biggest: f8639cb "Release v1.14.0" (46 files, 4004 lines: WS control + 2 processors + icons + release in one), 3b55a65 (WS, 3573), 42ebcce (tests, 2865).
- Conventional commits: 47% overall, 0% in January, 96% since f3b2672 (2026-02-14). Types: fix 80, docs 40, feat 21, chore 16, test 11, refactor 10, ci 6.
- Mixed commits (examples): 46529e2 "fix(camera): recordings dir; MCP light CallMethods; HA_SSH_KEY" (camera + MCP + scripts); 1b94b86 "restrict MCP control tools; harden CI and ha-logs.sh"; 2baf7c9 "switch WS race, brightness floor, settling period, dead bSwitch code"; c91155d, d9b378b, 41dcba2 "review follow-ups ...; remove the home-state ID shim" (23 files, breaking removal bundled with follow-ups); f8639cb release+feature. Pattern: review sweeps land as one "fix: review findings" commit -> bisect/revert granularity is poor and the fix-without-test list above hides inside them.
- Flow: 390 direct commits on main, 4 merges (only since 2026-11-02). Release cadence: 23 tags on 2026-01-15; v1.15.0 tagged before v1.14.2/1.14.3 (hotfix line); v1.8.2 tag without release.

## 7. Verdict
Right direction, with caveats. For: conventional commits 0% -> 96%; test suite 0 -> 1475 tests (+30 MCP) with coverage gate 76%; deps flat; design decisions documented and traceable to commits; late-2026 changes are evidence-driven (hardware measurements behind Note #6/#7, poll-correction metrics before changing intervals); fix commits with tests 42/59 in the recent window vs. none in January; PR flow started in November.
Against: defect concentration in three ~1000-1450-line modules that keep growing; the cross-platform optimistic/recheck logic is reimplemented in 4-6 platform files (co-change pairs 15-18); review findings land as bundled mega-commits; type checking has been advisory for 9 months.

Three course corrections:
1. Split coordinator/__init__.py (1446) and __init__.py (1013) along the seams already visible in history: WS merge/poll scheduling, energy/statistics, weather polling, poll diagnostics; services + migration + stale cleanup out of __init__.py. And pull the optimistic/recheck/quiesce sequence into one base-entity helper so light/cover/climate/switch stop co-changing.
2. Make mypy blocking (start per-module with a strict allowlist, ratchet) and require a regression test per fix commit (fill the gaps in section 5: connection_failed per-entry ID + remove_entry cleanup, empty-ID button guard, non-dimmable dropdown filter, MCP filterLightDevices).
3. Stop bundling: one review finding per commit (or at least per subsystem), keep breaking removals in their own commit, use PRs for everything (not only since Nov); and delete the dead relay-switch path (process_switches -> [], EvonSwitch, ENTITY_TYPE_SWITCHES mappings) or put it behind a test, plus untrack the root probe .mjs files.
