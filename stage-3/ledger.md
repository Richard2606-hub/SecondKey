# Stage 3 ledger — Exposure

Owner: @planner. Source: the stage-3 spec. Every stage-1 entry (S1-01 … S1-45,
including S1-05a and S1-05b) and every stage-2 entry (S2-01 … S2-30) still applies,
except that rule 4 is now S3-11. The contract is `contract.md` in this folder. Where
the spec and the contract disagree, the spec wins.

## Carry-forward

| ID | Requirement | Acceptance condition |
|---|---|---|
| S3-01 | `stage-3/` carries `stage-2/` forward from `stage-2-pass` and extends it: complete source, `Dockerfile`, `RUN.md`. `stage-1/` and `stage-2/` never change. | At the handoff SHA, `git diff c32a3d6 -- stage-1/ stage-2/` is empty. (`c32a3d6` is stage 2's final commit: the tagged code `ca10c02` plus scribe's proven records.) Fresh clone → `stage-3/RUN.md` → `/health` 200. |
| S3-02 | Every stage-1 and stage-2 behaviour, limit and durability rule still holds, with rule 3 extended (S3-09) and rule 4 replaced (S3-11). | The shipped checks pass against `stage-3/`: harness `--stage 1` and `--stage 2` on the same clone. Checker's stage-2 probes pass, including the dashboard and the stage-1 import. |

## Requirements on releases

| ID | Requirement | Acceptance condition |
|---|---|---|
| S3-03 | `POST /releases` takes an optional `requires`: a list of up to 10 requirements. Each is exactly `package` and `range`; the range is a §3 range with bounds in the release's ecosystem. | Valid lists of 0–10 → `201`. Each of these → `422`: `null`, a non-list, 11 items, a missing or extra key (including `ecosystem`), a bad package name, a range missing `introduced` or `fixed`, a bound invalid in the release's ecosystem or longer than 64 characters, `introduced` not older than `fixed`. |
| S3-04 | A requirement names a package other than the release's own, at most once per release. The named package need not be released. | Naming the release's own package → `422`. The same package twice → `422`. A package with no release → `201`. |
| S3-05 | The release record always shows `requires`: `[]` when absent, otherwise the requirements as published. | A release without `requires` answers `"requires": []`. With requirements, the answer echoes them in order, with the bound text as written (e.g. heron `2.0` stays `2.0`). |

## Top-level packages and `via`

| ID | Requirement | Acceptance condition |
|---|---|---|
| S3-06 | On a deployment, `A` requires `B` when both run there and the release of `A`'s running version (same version, yanked or not) lists `B`. A package is top-level when no other running package requires it, whether or not the requirement holds. | Covered by the S3-07 cases. A requirement on a package the deployment doesn't run adds no edge. A broken requirement still adds its edge. |
| S3-07 | Every exposure carries `via`, after `version`: the names of the top-level packages that reach the exposure's package through requirements between running packages, including the package itself when it is top-level. Names are in name order, without repeats; `[]` when none reaches it. | Spec example: `api` and `worker` both require `libz` → the `libz` exposure has `via: ["api","worker"]`. Chain `a → b → c` → `c` has `["a"]`. Cycle `a ↔ b` with nothing above → `[]`. An unrequired exposed package → `[itself]`. Diamond `a → b`, `a → c`, `b → d`, `c → d` → `d` has `["a"]`. |
| S3-08 | `via` follows the deployment's scan: a rescan that changes what runs changes `via`. | After a rescan to a version of `api` that no longer requires `libz`, the `libz` exposure's `via` updates on the next read. |

## Plans

| ID | Requirement | Acceptance condition |
|---|---|---|
| S3-09 | Rule 3 extended: a deployment's upgrades in a plan are carried out together. Afterwards, every requirement of an upgraded package holds, and so does every requirement on an upgraded package. A requirement on a package the deployment doesn't run never holds. | On seeded random fleets with requirements, every plan passes this check over each deployment's post-plan state. In the spec example, `libz → 1.1.0` alone and `libz → 2.0.0` with both clients never appear. |
| S3-10 | Requirements are checked over the deployment's whole upgrade set in the plan, not upgrade by upgrade. | Spec example with `slots: 3`: the plan holds `api → 2.0.0`, `worker → 2.0.0` and `libz → 1.1.0` together. |
| S3-11 | Rule 4 replaced: a plan takes fewer than `slots` slots only when no set of new upgrades of one deployment, which rule 3 allows to be added to the plan together, would close an open exposure. Slots count with stage-2 sharing. | Spec example: with `slots: 3` the exposure closes; with `slots: 2` an empty plan is valid. On small seeded fleets, a brute-force search finds no addable closing set whenever slots remain. |
| S3-12 | Plans lower the quarter's loss at least as well as the stage-3 starting policy (spec "A starting policy", quoted in the contract §P). | Seeded simulated quarters with requirements, mixed ecosystems, yanks and freezes: our loss ≤ the starting policy's on every seed. |
| S3-13 | Plans with requirements stay atomic and within S1-05a. | At full volume, with releases carrying requirements, all 180 daily plans finish in under 1 s each, during bursts too. The plan-atomicity probe passes. |

## Reading the past

| ID | Requirement | Acceptance condition |
|---|---|---|
| S3-14 | `GET /exposures`, `GET /summary` and `GET /deployments/{id}` accept `as_of`: a day from the floor (0, or the import floor of S3-20) to the highest accepted day. Anything else → `422`. On `/exposures` it is checked after `limit`, `after` and `ecosystem` and before the `deployment_id` 404. On `/deployments/{id}` the path 404 comes first. | `as_of` of `-1`, `abc`, `1.5`, empty, or highest + 1 → `422`. `deployment_id=unknown&as_of=x` → `422`. `GET /deployments/unknown?as_of=x` → `404`. |
| S3-15 | `GET /exposures?as_of=d`: the exposures open at the end of day `d`, after every request with `day` ≤ `d` and nothing later. Each shows its `version` and `via` from then, its recorded `opened_day` and `fix_by`, `exploited` if its `exploited_day` ≤ `d`, and `overdue` if `d > fix_by`. Other parameters apply as usual. | Snapshot each day's `GET /exposures` (all pages, ops and a team) while the highest day is `d`. Later, `as_of=d` returns the identical body for every `d`, including exposures closed or reopened since. |
| S3-16 | `GET /summary?as_of=d`: `day` is `d`, and counts and `risk` come from the exposures open at the end of `d`, weighted on `d` (criticality, exploitation and overdue as on `d`). | Equal to the per-day snapshots of `GET /summary`. |
| S3-17 | `GET /deployments/{id}?as_of=d`: criticality and windows in effect on `d`, packages from the latest scan with day ≤ `d`, and that scan's day as `last_scan_day` (`null` and `[]` when there was none). | Equal to the per-day snapshots. `as_of` before the first scan → `packages: []`, `last_scan_day: null`. |
| S3-18 | Without `as_of`, responses are as before. `as_of` = the highest accepted day gives the same body as no `as_of`. | Byte equality on all three endpoints. |
| S3-19 | History is durable and fast. `as_of` answers survive kill -9 and restart and an export/import round trip, and meet S1-05 at full volume. | After KILL and restart, and after export → reset → import, the `as_of` answers for every day are unchanged. Under 50 concurrent `as_of` reads at full volume, every answer takes under 1 s. |

## State transfer

| ID | Requirement | Acceptance condition |
|---|---|---|
| S3-20 | `POST /_test/import` also accepts a document exported by the stage-2 service (`stage-2-pass`): releases require nothing, ecosystems are kept, the quarter continues, and every response completed before the export replays exactly. After it, `as_of` below the document's highest recorded day → `422`. | Run the `stage-2-pass` image, build mixed-ecosystem state, export. Import into stage 3 → `204`. Replays are byte-identical to the stage-2 responses, with no `requires` or `via`. New releases show `requires`, exposures show `via`. `as_of` below the floor → `422`; at the floor → `200`. |
| S3-21 | A `stage-1-pass` document is still accepted (S2-24 continues), with the same `as_of` floor. | Stage-1 import → `204`; replays are byte-identical; `as_of` below its highest day → `422`. |
| S3-22 | A stage-3 export round-trips all stage-3 state: requirements, history, the floor and stored responses. | Export → reset → import → every read, every `as_of` read and every replay matches. Edited or foreign documents → `422`, state unchanged. |
