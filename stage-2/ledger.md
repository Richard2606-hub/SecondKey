# Stage 2 ledger — Exposure

Owner: @planner. Source: the stage-2 spec. All stage-1 entries (S1-01 … S1-45,
including S1-05a/S1-05b, see `stage-1/ledger.md`) continue to apply, read with
"package" meaning "package in its ecosystem". The contract is `contract.md` in this
folder. Where spec and contract disagree, the spec wins.

## Carry-forward

| ID | Requirement | Acceptance condition |
|---|---|---|
| S2-01 | `stage-2/` is `stage-1/` (at `stage-1-pass`) carried forward and extended: complete source, `Dockerfile`, `RUN.md`; `stage-1/` is never changed. | `git diff dfca0ba -- stage-1/` is empty at the handoff SHA (`dfca0ba` is stage 1's final commit: the tagged code plus scribe's proven `API.md`); `git diff stage-1-pass dfca0ba -- stage-1/` touches only `stage-1/API.md`; fresh clone → `stage-2/RUN.md` → `/health` 200. (Baseline amended after stage 2 opened: the stage-1 doc proof landed after the tag.) |
| S2-02 | Every stage-1 behaviour, limit and durability rule still holds, now per (ecosystem, package). | The shipped stage-1 and stage-2 checks both pass against `stage-2/`; checker's stage-1 probes, retargeted to ecosystem-bearing shapes, pass. |

## Ecosystems

| ID | Requirement | Acceptance condition |
|---|---|---|
| S2-03 | Ecosystems are `plain`, `wren`, `heron`, `crane`. A package is (ecosystem, name); the same name in two ecosystems is two packages, each with its own releases and advisories. | Release `libz 2.0` in `heron` and in `crane` → both `201`; an advisory on `heron libz` doesn't open exposures on `crane libz`. |
| S2-04 | Releases, advisories, yanks and scan entries take an optional `ecosystem`; absent means `plain`; any other value → `422`. | Omitted → record shows `"ecosystem": "plain"`; `"npm"`, `""`, `null`, `3` → `422`. |
| S2-05 | Every record naming a package carries `ecosystem` beside it: release, advisory, deployment `packages` entries, exposure, plan upgrade, yank. | Field-by-field shape match on every endpoint. |
| S2-06 | A deployment's `packages` are ordered by ecosystem, then package name (string order). | Scan with entries out of order → GET shows the ordered list. |
| S2-07 | `GET /exposures` takes an optional `ecosystem` filter; any value other than the four → `422`. | Filter returns only that ecosystem's exposures, in the usual order and paging; `ecosystem=npm` → `422`. |

## Versions

| ID | Requirement | Acceptance condition |
|---|---|---|
| S2-08 | Each ecosystem has its own version syntax; text that isn't a version of the package's ecosystem, or is longer than 64 characters, is `422` wherever a version is expected (release, range bound, scan, yank). Range bounds use the advisory's ecosystem. | Per-ecosystem valid and invalid tables (contract §V) → `201`/`422` as listed. |
| S2-09 | `plain`: as stage 1. | Stage-1 version tests pass in `plain`. |
| S2-10 | `wren`: core, then pre-release, then build; ordering per the four rules, build ignored. | `1.0.0-alpha < 1.0.0-alpha.beta < 1.0.0-alpha.1 < 1.0.0-beta < 1.0.0-beta.2 < 1.0.0-beta.11 < 1.0.0-rc.1 < 1.0.0-1 < 1.0.0` (numeric identifiers newer than alphanumeric, per spec rule 3); `1.0.0+a` same as `1.0.0+b`; `1.0.0-01` → `422`. |
| S2-11 | `heron`: optional epoch `N!`, release of 1–5 numbers, at most one suffix (`aN`, `bN`, `rcN`, `.postN`, `.devN`); ordering per the four rules, shorter release zero-padded. | `1.0.dev0 < 1.0a1 < 1.0b1 < 1.0rc1 < 1.0 < 1.0.post1`; `2.0` same as `2.0.0`; `1!0.1 > 9.9`; `1.0.0.0.0.0` and `1.0a1.post1` → `422`. |
| S2-12 | `crane`: optional epoch `N:`, upstream starting with a digit, optional `-revision`; dpkg-style run comparison with `~` < end < letters < `.` < `+`; missing revision is `0`; digit runs ≤ 9 digits, leading zeros allowed. | `1.0~rc1 < 1.0 < 1.0a < 1.0.1 < 1.0+b1`; `1.2` same as `1.2-0` and `1.02`; `2:0.1 > 1:9`; `a1.0`, `1.0-` → `422`. |
| S2-13 | "Same version" means neither is older; every comparison and every released-version rule uses it (duplicate release, `unknown_release`, newer-than, ranges). | Release `heron libz 2.0`, then `2.0.0` → `409 already_released`; scan `2.0.0` → accepted. |
| S2-14 | Records keep version text as written by the request that gave it: releases as released, ranges as published, deployment packages and exposure `version` as last scanned, upgrades as the plan wrote them. | Scan `2.0.0` against release `2.0` → GET shows `2.0.0`; a plan upgrading to that release writes `2.0`. |

## Plans

| ID | Requirement | Acceptance condition |
|---|---|---|
| S2-15 | Slots: upgrades of one `wren`/`heron`/`crane` package to the same version share one slot across deployments; every `plain` upgrade takes its own slot. | Plan with three deployments on `heron libz → 2.0` and `slots: 1` → all three upgrades in one plan. |
| S2-16 | Rule 3 (amended): slots used ≤ `slots`; at most one upgrade per deployment and package; only deployments in a window and not frozen on the day; only packages they run; only released, not-yanked versions newer than the running one. | On random fleets every plan satisfies all of it. |
| S2-17 | Rule 4 (amended): a plan uses fewer than `slots` slots only when no further upgrade allowed by rule 3 would close an open exposure. | On random fleets: if slots used < `slots`, no eligible pair has a closing version left out. |
| S2-18 | The plan lowers the quarter's loss at least as well as the stage-2 starting policy (spec "A starting policy"). | Seeded simulated quarter with mixed ecosystems, yanks and freezes: our loss ≤ the starting policy's. |

## Yanks and freezes

| ID | Requirement | Acceptance condition |
|---|---|---|
| S2-19 | `POST /yanks` (feed, Idempotency-Key): yank a released version (same-version match) → `200 {"yank"}` naming the release as released; unreleased → `409 unknown_release`; already yanked → `409 already_yanked`. | Shapes and codes as stated; yank `2.0.0` of release `2.0` → answer shows `2.0`. |
| S2-20 | From the yank on, no plan upgrades to the yanked release; scans may still report it. | After the yank, plans never pick it; a scan reporting it → `200`. |
| S2-21 | `POST /freezes` (own team, ops; Idempotency-Key): `deployment_id`, `from` ≥ `day`, `until` ≥ `from`, `day` → `201 {"freeze"}`; unknown or another team's deployment → `404`. | Shapes and codes as stated; `from < day` or `until < from` → `422`. |
| S2-22 | A deployment is frozen on every day of each of its freezes; on such a day no plan upgrades it, whatever its windows. | Freeze 12–15 → plans on days 12–15 have no upgrade of it; day 16 can. |

## State transfer

| ID | Requirement | Acceptance condition |
|---|---|---|
| S2-23 | Export/import round-trips all stage-2 state (ecosystems, yanks, freezes, stored responses). | Export → reset → import → reads and replays match. |
| S2-24 | `POST /_test/import` also accepts a document exported by the stage-1 service (`stage-1-pass`): every package `plain`, the quarter continues, and every response completed before the export replays exactly as it was (stage-1 bytes, without `ecosystem`). | Run `stage-1-pass` image, build state, export → stage-2 import `204` → replays byte-identical to the stage-1 responses; new requests carry `ecosystem: "plain"`; next plan respects stage-1 plans and the highest day. |

## Dashboard

| ID | Requirement | Acceptance condition |
|---|---|---|
| S2-25 | `GET /dashboard` serves a page with no token, from the service itself, loading nothing from any other host. | `200 text/html`; the page and its requests touch only the service origin (browser network log). |
| S2-26 | The page exposes every `data-testid` in the spec table with the stated element types and contents. | Browser probe finds each id; select has exactly five option values `""`, `plain`, `wren`, `heron`, `crane`. |
| S2-27 | `dashboard-open` reads the fleet with the token; `dashboard-refresh` re-reads, keeping the token and the filter; choosing an ecosystem shows the matching exposures. | After open, summary and rows equal `GET /summary` and `GET /exposures?limit=50[&ecosystem=]`; after writes, refresh shows the new values; the filter persists. |
| S2-28 | Summary fields are plain decimal integers; rows are the first 50 exposures in the chosen ecosystem, in API order; cells: `heron libz`, `version`, `fix_by`, state `exploited` > `overdue` > `open`. | Text equality against the API for every cell. |
| S2-29 | A token that isn't the ops token → `dashboard-error` visible with a message and no part of the fleet shown; error absent or hidden otherwise. Before a successful open, no `summary-*` or `exposure-*` element is visible. | Probe with team, feed, unknown and empty tokens → error visible, no summary/exposure visible; then the ops token → error hidden, fleet visible. |
| S2-30 | The UI is coherent and presentation-ready: responsive (desktop and phone width), and clear in the states the spec names (before open, error, loaded, empty list, loading). | Screenshots at 1280 px and 390 px for each state, attached to the handoff. |
