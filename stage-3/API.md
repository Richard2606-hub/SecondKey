# Exposure API — Stage 3

Derived from stage-3/contract.md at 0231103ece72cfdbb75c1aad99f0bf7c9115a209 and the inherited stage-1/2 contracts. Draft: all stage-3 examples await live proof after Checker PASS. Earlier proof does not establish stage-3 behavior.

## Requests, types and responses

Send JSON bodies with `Content-Type: application/json`. Responses with bodies are JSON except `/dashboard`, which returns HTML; a 204 has no body. All object fields below are required unless explicitly optional; extra fields, including nested fields, fail validation. GET requests have no body. Unlisted query parameters are ignored.

| Type | Shape or constraint |
|---|---|
| Day | JSON integer >= 0 |
| Integer | No fraction or exponent; booleans are invalid |
| Id | String matching `^[A-Za-z0-9_.:-]{1,64}$` |
| Package | String matching `^[a-z0-9][a-z0-9-]{0,63}$` |
| Ecosystem | `plain`, `wren`, `heron`, `crane`; optional package input field defaults to plain, invalid explicit values fail with 422 |
| Version | At most 64 characters; ecosystem-specific syntax and comparison in the version reference below. Examples in the inherited sequence use plain versions |
| Range | `{introduced: Version&#124;null, fixed: Version&#124;null}`; introduced inclusive, fixed exclusive; when both set, introduced < fixed |
| PackageVersion | `{ecosystem: Ecosystem, package: Package, version: Version}` |
| Windows | Nonempty array of distinct integers 0–6; day is eligible when `day % 7` is in this array |
| Deployment | `{deployment_id: Id, team_id: Id, criticality: integer 1–5, windows: Windows, packages: PackageVersion[], last_scan_day: Day&#124;null}`; windows ascending, packages by ecosystem then name |
| Advisory | `{advisory_id: Id, ecosystem: Ecosystem, package: Package, ranges: Range[1–10], severity: integer 0–100, likelihood: integer 0–1000, published_day: Day, exploited_day: Day&#124;null}`; ranges preserve request order |
| Exposure | `{deployment_id: Id, advisory_id: Id, ecosystem: Ecosystem, package: Package, version: Version, via: string[], opened_day: Day, fix_by: Day, exploited: boolean, overdue: boolean}` |
| Plan | `{day: Day, slots: integer 0–1000, upgrades: [{deployment_id: Id, ecosystem: Ecosystem, package: Package, version: Version}]}`; upgrades ordered by deployment_id, ecosystem, then package |
| Export | Opaque service-produced JSON document. Recommended envelope: `{format: "exposure-state", version: 1, state: object, checksum: string of 64 hex characters}`; the envelope is advisory, not a required wire shape |

The schema notation above describes JSON fields; examples below use literal JSON. String ordering is by code point. Every endpoint except health, test endpoints and dashboard requires `Authorization: Bearer <token>`. A known token with the wrong role gets 403. Teams can read only their deployments; another team's deployment appears absent (404).

All nine authenticated POST routes require `Idempotency-Key`, a string of 1–200 characters. Keys belong to callers, not tokens. Repeating a key with equal parsed JSON and the same method/path returns the original status and body, including stored refusals, before the stale-day check. Different body or path returns 409 `idempotency_key_reuse`. Rotation and restart preserve keys. Validation and authentication failures are not stored.

Accepted 200/201 writes raise the highest day to `max(highest, day)`. A lower day returns 409 `stale_time`; equal days work. Reset starts at day 0. Reset and import are administrative state replacements and have no `day` field.

## Endpoint reference

| Method and path | Caller | Request | Success response | Endpoint-specific failures |
|---|---|---|---|---|
| `GET /health` | Public | None | 200 `{"status":"ok"}` | — |
| `POST /_test/reset` | Public | `{teams: [{team_id: Id, token: nonempty string}], deployments: [{deployment_id: Id, team_id: Id, criticality: integer 1–5, windows: Windows}], feed_token: nonempty string, scanner_token: nonempty string, ops_token: nonempty string}` | 204, empty | 422 invalid fixture |
| `GET /_test/export` | Public | None | 200 Export | — |
| `POST /_test/import` | Public | Unmodified Export from this service | 204, empty | 422 unrecognized, edited or inconsistent document |
| `POST /releases` | feed | `{ecosystem?: Ecosystem, package: Package, version: Version, day: Day, requires?: Requirement[]}` | 201 `{release: {ecosystem: Ecosystem, package: Package, version: Version, day: Day, requires: Requirement[]}}` | 409 `already_released` |
| `POST /advisories` | feed | `{advisory_id: Id, ecosystem?: Ecosystem, package: Package, ranges: Range[1–10], severity: integer 0–100, likelihood: integer 0–1000, day: Day}` | 201 `{advisory: Advisory}`; published_day = day, exploited_day = null | 409 `already_exists` |
| `POST /advisories/{advisory_id}/exploited` | feed | `{day: Day}` | 200 `{advisory: Advisory}`; exploited_day = day | 404 unknown advisory; 409 `already_exploited` |
| `GET /advisories/{advisory_id}` | ops | None | 200 `{advisory: Advisory}` | 404 unknown advisory |
| `POST /deployments/{deployment_id}/scans` | scanner | `{day: Day, packages: PackageVersion[]}` | 200 `{deployment: Deployment}` | 404 unknown deployment; 422 duplicate package; 409 `unknown_release` |
| `GET /deployments/{deployment_id}` | ops or own team | None | 200 `{deployment: Deployment}` | 404 unknown or inaccessible deployment |
| `POST /deployments/{deployment_id}/changes` | ops | `{day: Day, criticality?: integer 1–5, windows?: Windows}`; at least one optional field required | 200 `{deployment: Deployment}` | 404 unknown deployment; 422 neither change supplied |
| `GET /exposures` | ops or team | Optional query `as_of: Day`, `ecosystem: Ecosystem`, `deployment_id: Id`, `limit: decimal integer 1–500` (default 100), `after: "<deployment_id>/<advisory_id>"` | 200 `{exposures: Exposure[], has_more: boolean}` | 422 bad ecosystem/limit/cursor; 404 unknown or inaccessible deployment filter |
| `POST /plans` | ops | `{day: Day, slots: integer 0–1000}` | 201 `{plan: Plan}` | 409 `already_planned` |
| `POST /tokens` | ops | `{token: nonempty string, day: Day, role?: "feed"&#124;"scanner", team_id?: Id}`; exactly one target required | 200 `{token: {role: "feed"&#124;"scanner", day: Day}}` or `{token: {team_id: Id, day: Day}}`; token secret omitted | 422 invalid target; 404 unknown team; 409 `token_taken` |
| `GET /summary` | ops | None | 200 `{day: Day, open_exposures: integer, overdue: integer, exploited_open: integer, risk: integer}` | — |

Reset allows empty teams/deployments arrays. IDs must be unique within each kind, all deployment teams must be listed, and every token must be distinct across all callers. Reset erases releases, advisories, scans, changes, exposures, plans and stored keys, and resets token history to the fixture tokens. Invalid reset/import leaves state unchanged.

Export retains all state, including change history, closed exposures, token history, highest day and stored responses. The recommended envelope uses SHA-256 of the service's fixed salt followed by canonical state JSON (sorted keys, no whitespace). Its exact shape is service-defined: round-trip behavior and rejection of unproduced/edited documents are the requirements. Preserve the exported document intact rather than constructing one.

Scan PackageVersion inputs may omit ecosystem (default plain); response records always include it. Releases also return requires (empty when omitted); exposures return via as described below. Duplicate checks use (ecosystem, package). Scans replace the complete running-package list; empty means nothing runs. Before any scan, `last_scan_day` is null. Advisories may name unreleased packages. Publication and scans open exposures when the running version is in any advisory range. Leaving all ranges closes an exposure; returning opens a new one. Remaining in-range preserves opened_day/fix_by even after a version change. Exposure version always reflects what runs.

`fix_by` is opened_day plus 7 / 30 / 90 / 180 for severity >=90 / 70–89 / 40–69 / <40, respectively. It never changes. Overdue means highest day > fix_by; exploited means exploited_day exists. Changes affect criticality/windows from their day onward, preserving existing fix_by values.

Exposures returns only open records, ordered by deployment_id then advisory_id. The cursor contains exactly one slash and two valid IDs, need not exist, and excludes all records at or before its pair. `has_more` indicates additional records beyond the returned page. Ecosystem/limit/cursor validation precedes deployment filter lookup.

Plans never change running versions. Slot sharing, freezes and yanks continue. The stage-3 dependency rules R3''/R4'' below replace the earlier plan constraints. Selection is judged by mixed-ecosystem quarter loss, not an exact upgrade list.

Summary uses the highest accepted day. Risk sums `criticality(day) * severity * (10 if exploited_day <= day else 1) * (5 if day > fix_by else 1)` over open exposures.

Token rotation revokes the old token immediately; the new token assumes its caller and stored keys. Any currently or formerly held token since reset/import is taken. Ops itself cannot be rotated by this endpoint.

## Errors and precedence

Every error body is `{"error":{"code":"<code>","message":"<human text>"}}`; message wording is unspecified.

| Status | Codes |
|---|---|
| 401 | `unauthenticated` (missing, malformed or unknown bearer token) |
| 403 | `forbidden` |
| 404 | `not_found` |
| 409 | `stale_time`, `already_released`, `already_exists`, `already_exploited`, `unknown_release`, `already_planned`, `already_yanked`, `token_taken`, `idempotency_key_reuse` |
| 422 | `validation_failed` (malformed JSON, invalid object/field/type/range, header or query) |

Check order: token, permission, path IDs, idempotency header then body/query validation, repeated key, stale day, state requirements. Unknown team in `/tokens` is a state check after stale day. Successes and responses from repeated-key/stale/state stages are stored, except the key-reuse refusal does not replace the original record. Unknown routes/methods return 404 `not_found`.

## Example requests

Run these in order in a POSIX shell with curl, against a disposable instance from [RUN.md](RUN.md). Reset destroys existing data. All examples intentionally use day 0; use fresh keys if repeating writes outside a reset. Save exported files outside the result repository. The following expected statuses and JSON responses are contractual expectations awaiting stage-3 proof; JSON key order is immaterial. Run the continuation below after the inherited sequence.

```sh
BASE=http://localhost:8080
curl -sS "$BASE/health"
# 200 {"status":"ok"}

curl -sS -X POST "$BASE/_test/reset" -H 'Content-Type: application/json' \
  -d '{"teams":[{"team_id":"t1","token":"tok-t1"}],"deployments":[{"deployment_id":"d1","team_id":"t1","criticality":3,"windows":[0,3]}],"feed_token":"tok-feed","scanner_token":"tok-scan","ops_token":"tok-ops"}'
# 204, empty body

curl -sS -X POST "$BASE/releases" -H 'Authorization: Bearer tok-feed' \
  -H 'Idempotency-Key: docs-release-1' -H 'Content-Type: application/json' \
  -d '{"ecosystem":"plain","package":"libz","version":"1.0.0","day":0}'
# 201 {"release":{"ecosystem":"plain","package":"libz","version":"1.0.0","day":0,"requires":[]}}

# Second release supplies the newer fixed version used by the plan.
curl -sS -X POST "$BASE/releases" -H 'Authorization: Bearer tok-feed' \
  -H 'Idempotency-Key: docs-release-2' -H 'Content-Type: application/json' \
  -d '{"ecosystem":"plain","package":"libz","version":"1.2.0","day":0}'
# 201 {"release":{"ecosystem":"plain","package":"libz","version":"1.2.0","day":0,"requires":[]}}

curl -sS -X POST "$BASE/advisories" -H 'Authorization: Bearer tok-feed' \
  -H 'Idempotency-Key: docs-advisory' -H 'Content-Type: application/json' \
  -d '{"advisory_id":"A1","ecosystem":"plain","package":"libz","ranges":[{"introduced":"1.0.0","fixed":"1.2.0"}],"severity":75,"likelihood":120,"day":0}'
# 201 {"advisory":{"advisory_id":"A1","ecosystem":"plain","package":"libz","ranges":[{"introduced":"1.0.0","fixed":"1.2.0"}],"severity":75,"likelihood":120,"published_day":0,"exploited_day":null}}

curl -sS -X POST "$BASE/deployments/d1/scans" -H 'Authorization: Bearer tok-scan' \
  -H 'Idempotency-Key: docs-scan' -H 'Content-Type: application/json' \
  -d '{"day":0,"packages":[{"ecosystem":"plain","package":"libz","version":"1.0.0"}]}'
# 200 {"deployment":{"deployment_id":"d1","team_id":"t1","criticality":3,"windows":[0,3],"packages":[{"ecosystem":"plain","package":"libz","version":"1.0.0"}],"last_scan_day":0}}

curl -sS -X POST "$BASE/advisories/A1/exploited" -H 'Authorization: Bearer tok-feed' \
  -H 'Idempotency-Key: docs-exploited' -H 'Content-Type: application/json' -d '{"day":0}'
# 200 {"advisory":{"advisory_id":"A1","ecosystem":"plain","package":"libz","ranges":[{"introduced":"1.0.0","fixed":"1.2.0"}],"severity":75,"likelihood":120,"published_day":0,"exploited_day":0}}

curl -sS "$BASE/advisories/A1" -H 'Authorization: Bearer tok-ops'
# 200, same advisory object as the preceding response

curl -sS "$BASE/deployments/d1" -H 'Authorization: Bearer tok-t1'
# 200, same deployment object as the scan response

curl -sS -X POST "$BASE/deployments/d1/changes" -H 'Authorization: Bearer tok-ops' \
  -H 'Idempotency-Key: docs-change' -H 'Content-Type: application/json' \
  -d '{"day":0,"criticality":5}'
# 200 {"deployment":{"deployment_id":"d1","team_id":"t1","criticality":5,"windows":[0,3],"packages":[{"ecosystem":"plain","package":"libz","version":"1.0.0"}],"last_scan_day":0}}

curl -sS "$BASE/exposures?deployment_id=d1&limit=1&ecosystem=plain" -H 'Authorization: Bearer tok-t1'
# 200 {"exposures":[{"deployment_id":"d1","advisory_id":"A1","ecosystem":"plain","package":"libz","version":"1.0.0","opened_day":0,"fix_by":30,"exploited":true,"overdue":false,"via":["libz"]}],"has_more":false}

curl -sS -X POST "$BASE/plans" -H 'Authorization: Bearer tok-ops' \
  -H 'Idempotency-Key: docs-plan' -H 'Content-Type: application/json' -d '{"day":0,"slots":1}'
# 201 {"plan":{"day":0,"slots":1,"upgrades":[{"deployment_id":"d1","ecosystem":"plain","package":"libz","version":"1.2.0"}]}}

curl -sS "$BASE/summary" -H 'Authorization: Bearer tok-ops'
# 200 {"day":0,"open_exposures":1,"overdue":0,"exploited_open":1,"risk":3750}

curl -sS -X POST "$BASE/tokens" -H 'Authorization: Bearer tok-ops' \
  -H 'Idempotency-Key: docs-token' -H 'Content-Type: application/json' \
  -d '{"team_id":"t1","token":"new-t1","day":0}'
# 200 {"token":{"team_id":"t1","day":0}}

curl -sS "$BASE/_test/export" -o exposure-state.json
# 200 Export; save and preserve the actual service-produced document intact

curl -sS -X POST "$BASE/_test/import" -H 'Content-Type: application/json' \
  --data-binary @exposure-state.json
# 204, empty body; restores all exported state and stored replies
```

## Runtime guarantees

Every change, stored reply and highest day is durable before the response is sent. `$DATA_DIR` defaults to `/data` within the container and survives hard kill/start of that same container. `PORT` defaults to 8080. Runtime requires no outbound network. Startup target is under 60 seconds with 2 vCPU/3 GiB; requests under 1 second (reset/import under 10 seconds), including 50 concurrent requests at the contract's full volume.

Stdout contains one JSON object per line: a listening event at start and a request event with UTC timestamp, method, path, status, elapsed milliseconds and caller kind/identity. Tokens and request bodies are never logged.

## Stage-2 contract reference

The following shapes and rules are transcribed from the written stage-2 contract, including required dashboard elements and version comparisons. Package input ecosystem is optional where stated; records carry it explicitly. Body objects remain closed.

## E. Ecosystems [S2-03 … S2-07]

- `ecosystem` ∈ `plain`, `wren`, `heron`, `crane`. Optional in the bodies of
  `POST /releases`, `POST /advisories`, `POST /yanks` and in each `packages` entry of a
  scan; absent → `plain`. Present with any other value (incl. `""`, `null`, a number)
  → `422`.
- Package identity is (ecosystem, name) everywhere: releases, advisories, exposures,
  plans, yanks, duplicate-package checks in scans.
- Every record naming a package carries `"ecosystem"`, placed just before `"package"`:
  ```
  {"release": {"ecosystem": "heron", "package": "libz", "version": "2.0", "day": 0}}
  {"advisory": {"advisory_id": "A1", "ecosystem": "heron", "package": "libz", "ranges": [...], "severity": 75, "likelihood": 120, "published_day": 3, "exploited_day": null}}
  {"deployment": {..., "packages": [{"ecosystem": "heron", "package": "libz", "version": "1.9"}], ...}}
  {"deployment_id": "d1", "advisory_id": "A1", "ecosystem": "heron", "package": "libz", "version": "1.9", "opened_day": 4, "fix_by": 34, "exploited": false, "overdue": false}
  {"plan": {"day": 7, "slots": 12, "upgrades": [{"deployment_id": "d1", "ecosystem": "heron", "package": "libz", "version": "2.0"}]}}
  ```
- Deployment `packages` sorted by (ecosystem, package). Plan `upgrades` sorted by
  (deployment_id, ecosystem, package). Exposures stay sorted by (deployment_id,
  advisory_id).
- `GET /exposures?ecosystem=<e>`: only exposures on packages in `e`. Present with a value
  outside the four (including empty) → `422`, checked with `limit`/`after` before the
  `deployment_id` 404.

## V. Versions [S2-08 … S2-14]

Every version string is at most 64 characters, else `422`. **N** = a number: `0` or
`[1-9][0-9]{0,8}`.

| Ecosystem | Syntax | Order |
|---|---|---|
| `plain` | `N.N.N` | numeric triple |
| `wren` | `N.N.N` then optional `-PRE` then optional `+BUILD`; PRE and BUILD are dot-separated identifiers of `[0-9A-Za-z-]+`; an all-digit PRE identifier must be an N (no leading zero, ≤ 9 digits); BUILD identifiers are unrestricted | core triple; no PRE > PRE; PRE identifiers left to right: numeric vs numeric as numbers, alnum vs alnum as strings, numeric > alnum (a numeric identifier is newer, per the amended contract); equal prefix → shorter PRE is older; BUILD ignored |
| `heron` | optional `N!`, then 1–5 N's joined by `.`, then at most one of `aN`, `bN`, `rcN`, `.postN`, `.devN` | epoch; release zero-padded component-wise; suffix kind `.dev` < `a` < `b` < `rc` < none < `.post`; same kind by its N |
| `crane` | optional `N:`, then upstream `[0-9][0-9A-Za-z.+~]*`, then optional `-REV` with REV `[0-9A-Za-z.+~]+`; every digit run in upstream/REV ≤ 9 digits (leading zeros allowed) | epoch; upstream; REV (missing → `0`). A part compares as alternating (non-digit run, digit run) pairs from the left; digit runs as numbers (empty = 0); non-digit runs char by char with `~` < end-of-run < letters (as strings) < `.` < `+` |

- **Same version** = neither older. All comparisons use this: duplicate release
  (`409 already_released`), `unknown_release` in scans and yanks, "newer than running",
  ranges, and slot sharing.
- **Text is kept as written**: a release as released; ranges as published; a deployment's
  `packages` and an exposure's `version` as the latest scan wrote them; an upgrade with
  the text of the release it targets; a yank with the text of the release.
- Range bounds are versions of the advisory's ecosystem; both set → `introduced` older
  than `fixed`, else `422`.

Reference cases (all must hold):
- wren: `1.0.0-alpha < 1.0.0-alpha.beta < 1.0.0-alpha.1 < 1.0.0-beta < 1.0.0-beta.2 < 1.0.0-beta.11 < 1.0.0-rc.1 < 1.0.0-1 < 1.0.0` (numeric identifiers are newer than alphanumeric ones); `1.0.0+a` ≡ `1.0.0+b`. Invalid: `1.0.0-01`, `1.0`, `1.0.0-`, `1.0.0+`, `01.0.0`.
- heron: `1.0.dev0 < 1.0a1 < 1.0b1 < 1.0rc1 < 1.0 < 1.0.post1`; `2.0` ≡ `2.0.0`; `1!0.1 > 9.9`. Invalid: `1.0.0.0.0.0`, `1.0a1.post1`, `v1.0`, `1.0-1`, `01.0`.
- crane: `1.0~rc1 < 1.0 < 1.0a < 1.0.1 < 1.0+b1`; `1.2` ≡ `1.2-0` ≡ `1.02`; `2:0.1 > 1:9`. Invalid: `a1.0`, `1.0-`, `1.0-1-2` (`-` is allowed only once, as the revision separator), `01:1.0` (epoch with a leading zero), a digit run of 10 digits.

## P. Plans [S2-15 … S2-18]

- **Slots**: for `wren`/`heron`/`crane`, all upgrades of one (ecosystem, package) to the
  same version share one slot; each `plain` upgrade takes one slot.
- **Eligible deployment on day d**: `d mod 7` in its windows (as of d) and not frozen on d.
- **Allowed target**: a released, not-yanked version (as of the plan request) of a package
  the deployment runs, newer than the running version.
- **R3'**: slots used ≤ `slots`; ≤ 1 upgrade per (deployment, ecosystem, package); only
  eligible deployments and allowed targets.
- **R4'**: if slots used < `slots`, then no eligible (deployment, package) pair without an
  upgrade has an allowed target that closes one of its open exposures.
- Hard rules R3'/R4' are checked on every plan. Selection is the builder's: judged by
  S2-18 (quarter loss ≤ the stage-2 starting policy on seeded mixed-ecosystem quarters).
  Recommended: extend the stage-1 policy with slot sharing — once a group (package,
  version) is on the plan, further upgrades joining it cost no slot, so add every
  closing upgrade that can join an existing group, and prefer target versions that
  serve several deployments.

## Y. `POST /yanks` (feed, Idempotency-Key) [S2-19, S2-20]

```
{"ecosystem": "heron", "package": "libz", "version": "2.0.0", "day": 9}
→ 200 {"yank": {"ecosystem": "heron", "package": "libz", "version": "2.0", "day": 9}}
```
Body: `package`, `version`, `day`, optional `ecosystem`; nothing else. `version` must be
valid in the ecosystem (else `422`). State checks after `stale_time`: no release that
is the same version → `409 unknown_release`; that release already yanked →
`409 already_yanked`. The answer names the release as it was released. Yanked releases
stay released for scans; plans never target them from the yank on.

## F. `POST /freezes` (own team, ops; Idempotency-Key) [S2-21, S2-22]

```
{"deployment_id": "d1", "from": 12, "until": 15, "day": 10}
→ 201 {"freeze": {"deployment_id": "d1", "from": 12, "until": 15, "day": 10}}
```
Body: exactly those four integers/ids. `from` ≥ `day` and `until` ≥ `from`, else `422`
(body step). Unknown `deployment_id`, or another team's to a team → `404 not_found`
(state step, after `stale_time`). Feed and scanner → `403`. Freezes accumulate; a
deployment is frozen on every day in any of its `[from, until]` ranges.

## T. State transfer [S2-23, S2-24]

- The stage-2 export carries all stage-2 state (ecosystems, version text, yanks,
  freezes, stored responses). Format is ours; the stage-1 recommendations still apply.
- `POST /_test/import` also accepts any document exported by the `stage-1-pass` service
  (its format and checksum). On import: every package is `plain`; the highest day,
  plans, tokens and exposures carry over; every stored response replays byte-for-byte as
  stage 1 sent it (without `ecosystem`); new responses use the stage-2 shapes.
- Anything else → `422`, unchanged.

## D. Dashboard [S2-25 … S2-30]

`GET /dashboard`: no token, `200`, `Content-Type: text/html; charset=utf-8`. One
self-contained page (inline CSS/JS, no external fonts, scripts, images or CDNs). It
calls only same-origin `GET /summary` and `GET /exposures` with
`Authorization: Bearer <token from dashboard-token>`.

| `data-testid` | Contract |
|---|---|
| `dashboard-token` | `<input type="text">` in the passed page, with CSS masking |
| `dashboard-open` | `<button>`: calls `GET /summary`; on 200, calls `GET /exposures?limit=50[&ecosystem=<sel>]` and shows both |
| `dashboard-refresh` | `<button>`: same reads, same token and selected ecosystem |
| `dashboard-error` | Shown with a human message when `/summary` (or `/exposures`) answers non-200 (a non-ops token gives `401`/`403`). While shown, every `summary-*` and `exposure-*` element is hidden or removed. Absent or hidden otherwise |
| `summary-day`, `summary-open-exposures`, `summary-overdue`, `summary-exploited-open`, `summary-risk` | Text = the integer from `/summary`, plain decimal, no separators |
| `exposures-ecosystem` | `<select>` with exactly five `<option>`s, values `""`, `plain`, `wren`, `heron`, `crane`; changing it re-reads exposures (omit the query parameter for `""`) |
| `exposures` | Container whose element children are exactly the rows, in API order, at most 50 |
| `exposure-{deployment_id}/{advisory_id}` | Row |
| `…-package` | `"{ecosystem} {package}"` |
| `…-version` | exposure `version` |
| `…-due` | `fix_by`, plain decimal |
| `…-state` | `exploited` if exploited, else `overdue` if overdue, else `open` |

- Before a successful open: no `summary-*` or `exposure-*` element visible.
- Empty-list and loading messages live outside the `exposures` container.
- Layout works at 390 px and 1280 px widths; states before-open, loading, error, loaded
  and empty are visually distinct.

## Unchanged

Health, reset, tokens, callers, days, idempotency, durability, logs, check order and the
resource limits (including S1-05a/S1-05b at full volume) are as in stage 1. The
permission matrix gains: `POST /yanks` feed only; `POST /freezes` team (own) and ops;
`GET /dashboard` no auth.

## Continuation examples for new endpoints

Run after the sequence above. All requests remain on day 0. The yank affects future plan targets; the existing plan still replays its original response. The freeze covers days 1 and 2 inclusively. GET /dashboard returns HTML rather than JSON and needs no token.

```sh
curl -sS -X POST "$BASE/yanks" -H 'Authorization: Bearer tok-feed' \
  -H 'Idempotency-Key: docs-yank' -H 'Content-Type: application/json' \
  -d '{"ecosystem":"plain","package":"libz","version":"1.2.0","day":0}'
# 200 {"yank":{"ecosystem":"plain","package":"libz","version":"1.2.0","day":0}}

curl -sS -X POST "$BASE/freezes" -H 'Authorization: Bearer tok-ops' \
  -H 'Idempotency-Key: docs-freeze' -H 'Content-Type: application/json' \
  -d '{"deployment_id":"d1","from":1,"until":2,"day":0}'
# 201 {"freeze":{"deployment_id":"d1","from":1,"until":2,"day":0}}

curl -sS "$BASE/dashboard"
# 200, Content-Type: text/html; charset=utf-8; self-contained HTML
```

To use the dashboard, open `/dashboard` in a browser and enter `tok-ops` in dashboard-token, then press dashboard-open. This fixture shows day 0, one exploited exposure, and risk 3750. Select plain to retain that row; select heron to show an empty exposure list while the fleet-wide summary remains unchanged. Refresh preserves the token/filter. A non-ops token produces a visible error and hides fleet data. Before open, loading, error, loaded and empty states remain required; the dashboard may ignore via.

## Import verification notes

Preserve service-produced bytes using `--data-binary @file`. Equivalent JSON with changed whitespace/key order also imports. Both readings preserve state/replies; changed content/checksums, truncation and foreign documents fail atomically. The ten-second import limit applies to both; export retains one second. Checker measured full-volume exact imports at 0.86–1.41 s and JSON-layout imports at 4.68–4.91 s; these are observed timings, not a reduced deadline. Legacy stage-1 imports retain byte-identical stored responses as described above.

## Stage-3 contract changes

These override the inherited reference above. A Requirement is exactly `{package: Package, range: Range}` in its release's ecosystem; no ecosystem field is permitted inside it.

## R. Requirements on releases [S3-03 … S3-05]

```
POST /releases (feed)   Idempotency-Key
{"ecosystem": "wren", "package": "app", "version": "2.1.0", "day": 3,
 "requires": [{"package": "libz", "range": {"introduced": "1.2.0", "fixed": "2.0.0"}}]}
→ 201 {"release": {"ecosystem": "wren", "package": "app", "version": "2.1.0", "day": 3,
        "requires": [{"package": "libz", "range": {"introduced": "1.2.0", "fixed": "2.0.0"}}]}}
```

- `requires` is optional. Absent means none. Present, it must be an array of 0–10
  **requirement** objects. Anything else (`null`, an object, a string, 11 items) → `422`.
- A requirement has exactly the keys `package` and `range` (closed object, §0).
  - `package` is a package name (§0), different from the release's own `package`.
  - `range` is a §0 range: exactly `introduced` and `fixed`, each a version of the
    **release's ecosystem** or `null`. When both are set, `introduced` must be older than
    `fixed` in that ecosystem's order. Text over 64 characters or invalid in the
    ecosystem → `422`.
  - The requirement names a package in the release's own ecosystem. It carries no
    `ecosystem` key; an `ecosystem` key inside a requirement → `422` (unknown key).
- One release names a package at most once; a second requirement on the same package →
  `422`. The named package need not have any release.
- All of these are body checks (step 4, `422`). `409 already_released` stays a state
  check.
- The release record always carries `requires`, placed after `day`: `[]` when there is
  none, otherwise the requirements in the order given, with bound text as published (§V
  "text is kept as written").
- A release's requirements never change. Yanking a release does not change them.

## G. Requires, holds, top-level, `via` [S3-06 … S3-08]

For a deployment `D` and its current scan (or, under `as_of`, its scan as of that day):

- **Release of a running package**: the release, in the package's ecosystem, that is
  the same version (§V) as the version `D` runs. Every running version has one, because
  scans accept only released versions. Yanked releases count.
- **Requires**: package `A` requires package `B` on `D` when `D` runs both and the
  release of `A`'s running version lists `B` (same ecosystem). An edge `A → B`. A
  requirement naming a package `D` does not run adds no edge.
- **Holds**: a requirement of `A` on `B` holds on `D` when `D` runs `B` at a version
  inside the requirement's range (in the ecosystem's order). A requirement on a package
  `D` does not run never holds.
- **Top-level**: a package `D` runs is top-level when no other package `D` runs requires
  it (no incoming edge). Whether a requirement holds does not matter here.
- **`via`**: for an exposure on package `P` of `D`, the names of the top-level packages
  `T` from which `P` can be reached by following edges (including `P` itself when `P` is
  top-level), sorted by name (§0 string order), without repeats. `[]` when no
  top-level package reaches `P`, for example when `P` lies only on a cycle.
  All are in `P`'s ecosystem, so the bare names are unambiguous.

Every exposure record gains `via`, placed after `version`:

```json
{"deployment_id": "d1", "advisory_id": "A1", "ecosystem": "wren", "package": "libz",
 "version": "1.4.0", "via": ["api", "worker"], "opened_day": 4, "fix_by": 34,
 "exploited": false, "overdue": false}
```

`via` reflects the deployment's current scan (or its scan as of `as_of`). It changes
only when a scan of that deployment changes what it runs.

## P. Plans [S3-09 … S3-13]

Stage-2 §P holds, with rule 3 extended and rule 4 replaced:

- **Carried out together**: all of a deployment's upgrades in one plan are carried out
  at the same time. `post(D)` is what `D` runs with every upgrade of `D` in the plan
  applied and every other package unchanged.
- **R3''** = R3' (§P: slots, at most one upgrade per deployment and package, eligible
  deployments, allowed targets) **plus**: for every deployment `D` with at least one
  upgrade, in `post(D)`:
  1. every requirement of an upgraded package (the requirements of the release it moves
     to) holds, and
  2. every requirement on an upgraded package (by any package `D` runs in `post(D)`,
     using the release of its `post(D)` version) holds.

  Requirements that involve no upgraded package are not checked. An already-broken
  requirement between two packages that are not upgraded does not block a plan.
- **R4''** (replaces R4'): if the plan's upgrades take fewer than `slots` slots, then
  for no eligible deployment `D` is there a set `S` of new upgrades of `D` such that:
  - `S` names only packages `D` has no upgrade for yet in the plan;
  - the plan plus `S` satisfies R3'', counting slots with sharing, so an upgrade in `S`
    that joins an existing (package, version) group costs no slot;
  - some upgrade in `S` closes an open exposure of `D`.
- Spec example: `D` runs plain `libz`, `api` and `worker` at `1.0.0`. `api 1.0.0` and
  `worker 1.0.0` each require `libz` `{"introduced": null, "fixed": "1.1.0"}`. An
  advisory covers `libz` below `1.1.0`. Released: `api 2.0.0` requiring `libz`
  `{"introduced": "1.1.0", "fixed": null}`; `worker 2.0.0` requiring `libz`
  `{"introduced": "1.1.0", "fixed": "2.0.0"}`; `libz 1.1.0`; `libz 2.0.0`.
  - On a day in `D`'s window with `slots: 3`, the plan must close the exposure. The only
    allowed set is `{api→2.0.0, worker→2.0.0, libz→1.1.0}`. `libz→2.0.0` breaks
    worker's requirement, and `libz→1.1.0` alone breaks both clients' requirements.
  - With `slots: 2` no set fits, so a plan with no upgrades is valid.
- **Selection** is the builder's choice. R3'' and R4'' are hard rules, checked on every
  plan. Quality is judged by S3-12 against the stage-3 starting policy, quoted from the
  spec:

  > The policy of §14 applies, with one change: an upgrade is added only when rule 3
  > allows it to be added to the plan; the version it moves to is the oldest that closes
  > the exposure and that rule 3 allows. An exposure that no such version closes is
  > passed over. When a walk adds an upgrade, walk the list again. When a walk adds
  > nothing, take the first exposure on the list that a set of upgrades of its
  > deployment, which rule 3 allows to be added to the plan together, would close; add
  > such a set with the fewest upgrades and walk again. Stop when there is none.

- Plans stay atomic with respect to concurrent writes and stay within S1-05a (< 1 s at
  full volume), now with releases that carry requirements.

## H. Reading the past: `as_of` [S3-14 … S3-19]

`GET /exposures`, `GET /summary` and `GET /deployments/{deployment_id}` accept the
query parameter `as_of`.

- **Syntax and range**: one or more ASCII digits read as a decimal integer (the same
  lexical rule as `limit`), with value from the **floor** to the highest accepted day
  inclusive. The floor is 0, or the import floor (§T). Anything else is
  `422 validation_failed`: empty, sign, fraction, letters, above the highest day, below
  the floor.
- **Check order**:
  - `GET /exposures`: `limit`, `after`, `ecosystem`, then `as_of`, all at step 4 (`422`),
    before the `deployment_id` lookup (`404`).
  - `GET /summary`: `as_of` at step 4.
  - `GET /deployments/{id}`: path id `404` at step 3 comes first, then `as_of` `422`.
  - Token and permission checks come first, as before.
- **Meaning**: the state at the end of day `as_of` is the state after every accepted
  request whose `day` ≤ `as_of`, and none later. Requests are accepted in non-decreasing
  `day` order, so this is a prefix of the accepted history.

### `GET /exposures?as_of=d`

- Items are the exposures open at the end of day `d`, in the usual order, with
  `deployment_id`, `limit`, `after` and `ecosystem` applied as without `as_of`. A team
  still sees only its own.
- Each item shows:
  - `version`: what the deployment ran at the end of `d`, as that scan wrote it;
  - `via`: from that scan;
  - `opened_day` and `fix_by` as recorded at opening;
  - `exploited`: whether the advisory's `exploited_day` ≤ `d`;
  - `overdue`: whether `d > fix_by`.
- An exposure that closed and reopened later is a new exposure. `as_of` shows the one
  open at the end of `d`.

### `GET /summary?as_of=d`

`{"day": d, "open_exposures": …, "overdue": …, "exploited_open": …, "risk": …}`,
computed from the exposures open at the end of `d`. Weights are those on day `d` (§11):
criticality in effect on `d`, ×10 if `exploited_day` ≤ `d`, ×5 if `d > fix_by`.

### `GET /deployments/{id}?as_of=d`

The record as it stood at the end of `d`:

- `criticality` and `windows` in effect on `d` (changes with `day` ≤ `d`);
- `packages` from the latest scan with `day` ≤ `d`, as that scan wrote them;
- `last_scan_day`: that scan's `day`, or `null` when there was none (then `packages`
  is `[]`).

`team_id` never changes.

### Consistency

- Without `as_of`, every response is exactly as before (plus `via` on exposures).
- `as_of` = the highest accepted day gives byte-identical bodies to no `as_of`.
- History is durable: it survives `docker kill -s KILL` and restart (S1-06) and
  export/import (S1-14). Every `as_of` answer is the same after either.
- `as_of` reads meet S1-05 (< 1 s at full volume, 50 in flight).

## T. State transfer [S3-20 … S3-22]

- The stage-3 export carries all stage-3 state: requirements, the full history `as_of`
  needs, the import floor and the stored responses. The format is ours.
- `POST /_test/import` also accepts a document exported by the `stage-2-pass` service
  (`ca10c02`):
  - every release requires nothing (`"requires": []`);
  - every package keeps its ecosystem;
  - the highest day, plans, tokens, yanks, freezes and exposures carry over;
  - every stored response replays byte-for-byte as stage 2 sent it, without `requires`
    or `via`;
  - new responses use the stage-3 shapes.
- After such an import, the **import floor** is the highest `day` the document records,
  meaning its highest accepted day. `as_of` below the floor → `422`.
- `POST /_test/import` still accepts a `stage-1-pass` document (S2-24 continues), with
  the same floor rule. The spec states the floor only for stage-2 documents; it is
  applied to stage-1 documents too because they carry no history either.
- A stage-3 export → import keeps the floor it had (0 after a reset).
- `POST /_test/reset` sets the floor to 0 and clears all history.
- Anything else → `422`, state unchanged (S1-15).


## Historical-read examples

Run after the inherited request sequence (highest day remains 0). These responses equal the corresponding current reads, with via on exposures; summary remains risk3750 and deployment criticality5. The prior plan did not change running versions.

```sh
curl -sS "$BASE/exposures?as_of=0&ecosystem=plain&limit=50" -H 'Authorization: Bearer tok-ops'
# 200; one A1 exposure on d1/libz1.0.0, via["libz"], opened_day0,fix_by30,exploitedtrue,overduefalse
curl -sS "$BASE/summary?as_of=0" -H 'Authorization: Bearer tok-ops'
# 200 {"day":0,"open_exposures":1,"overdue":0,"exploited_open":1,"risk":3750}
curl -sS "$BASE/deployments/d1?as_of=0" -H 'Authorization: Bearer tok-ops'
# 200; current d1 record: criticality5,windows[0,3],plain libz1.0.0,last_scan_day0
```

## Dependency-plan example (api/worker/libz)

This resets the service to a fresh fixture. All writes use day0. Plain upgrades cost one slot each. The two-slot plan cannot close the exposure; the three-slot plan on the next day must upgrade all three packages together. Requirements need not name an already released package.

```sh
curl -sS -X POST "$BASE/_test/reset" -H 'Content-Type: application/json' -d '{"teams":[{"team_id":"t1","token":"tok-t1"}],"deployments":[{"deployment_id":"d1","team_id":"t1","criticality":3,"windows":[0,1]}],"feed_token":"tok-feed","scanner_token":"tok-scan","ops_token":"tok-ops"}'
# 204
curl -sS -X POST "$BASE/releases" -H 'Authorization: Bearer tok-feed' -H 'Content-Type: application/json' -H 'Idempotency-Key: dep-api1' -d '{"package":"api","version":"1.0.0","day":0,"requires":[{"package":"libz","range":{"introduced":null,"fixed":"1.1.0"}}]}'
# 201; release includes the requires array as given and ecosystem plain
curl -sS -X POST "$BASE/releases" -H 'Authorization: Bearer tok-feed' -H 'Content-Type: application/json' -H 'Idempotency-Key: dep-worker1' -d '{"package":"worker","version":"1.0.0","day":0,"requires":[{"package":"libz","range":{"introduced":null,"fixed":"1.1.0"}}]}'
# 201
curl -sS -X POST "$BASE/releases" -H 'Authorization: Bearer tok-feed' -H 'Content-Type: application/json' -H 'Idempotency-Key: dep-lib1' -d '{"package":"libz","version":"1.0.0","day":0}'
# 201; requires[]
curl -sS -X POST "$BASE/releases" -H 'Authorization: Bearer tok-feed' -H 'Content-Type: application/json' -H 'Idempotency-Key: dep-api2' -d '{"package":"api","version":"2.0.0","day":0,"requires":[{"package":"libz","range":{"introduced":"1.1.0","fixed":null}}]}'
# 201
curl -sS -X POST "$BASE/releases" -H 'Authorization: Bearer tok-feed' -H 'Content-Type: application/json' -H 'Idempotency-Key: dep-worker2' -d '{"package":"worker","version":"2.0.0","day":0,"requires":[{"package":"libz","range":{"introduced":"1.1.0","fixed":"2.0.0"}}]}'
# 201
curl -sS -X POST "$BASE/releases" -H 'Authorization: Bearer tok-feed' -H 'Content-Type: application/json' -H 'Idempotency-Key: dep-lib11' -d '{"package":"libz","version":"1.1.0","day":0}'
# 201
curl -sS -X POST "$BASE/releases" -H 'Authorization: Bearer tok-feed' -H 'Content-Type: application/json' -H 'Idempotency-Key: dep-lib2' -d '{"package":"libz","version":"2.0.0","day":0}'
# 201
curl -sS -X POST "$BASE/advisories" -H 'Authorization: Bearer tok-feed' -H 'Content-Type: application/json' -H 'Idempotency-Key: dep-adv' -d '{"advisory_id":"A1","package":"libz","ranges":[{"introduced":null,"fixed":"1.1.0"}],"severity":75,"likelihood":120,"day":0}'
# 201
curl -sS -X POST "$BASE/deployments/d1/scans" -H 'Authorization: Bearer tok-scan' -H 'Content-Type: application/json' -H 'Idempotency-Key: dep-scan' -d '{"day":0,"packages":[{"package":"api","version":"1.0.0"},{"package":"worker","version":"1.0.0"},{"package":"libz","version":"1.0.0"}]}'
# 200
curl -sS "$BASE/exposures" -H 'Authorization: Bearer tok-ops'
# 200; A1 via["api","worker"]
curl -sS -X POST "$BASE/plans" -H 'Authorization: Bearer tok-ops' -H 'Content-Type: application/json' -H 'Idempotency-Key: dep-plan2' -d '{"day":0,"slots":2}'
# 201 {"plan":{"day":0,"slots":2,"upgrades":[]}}
curl -sS -X POST "$BASE/plans" -H 'Authorization: Bearer tok-ops' -H 'Content-Type: application/json' -H 'Idempotency-Key: dep-plan3' -d '{"day":1,"slots":3}'
# 201 {"plan":{"day":1,"slots":3,"upgrades":[{"deployment_id":"d1","ecosystem":"plain","package":"api","version":"2.0.0"},{"deployment_id":"d1","ecosystem":"plain","package":"libz","version":"1.1.0"},{"deployment_id":"d1","ecosystem":"plain","package":"worker","version":"2.0.0"}]}}
```

## Legacy-import floor example

Use a separate genuine stage-2-pass or stage-1-pass service at localhost:8082 as SOURCE. This resets SOURCE to no deployments and publishes one release at day7, then imports its actual export into stage3 at BASE. It replaces the prior dependency fixture. Run separately for each legacy version; saved files stay outside the result repo. Both versions accept this body because ecosystem/requires are omitted.

```sh
SOURCE=http://localhost:8082
curl -sS -X POST "$SOURCE/_test/reset" -H 'Content-Type: application/json' -d '{"teams":[],"deployments":[],"feed_token":"tok-feed","scanner_token":"tok-scan","ops_token":"tok-ops"}'
# 204
curl -sS -X POST "$SOURCE/releases" -H 'Authorization: Bearer tok-feed' -H 'Content-Type: application/json' -H 'Idempotency-Key: floor-release' -d '{"package":"anchor","version":"1.0.0","day":7}'
# 201; legacy response shape
curl -sS "$SOURCE/_test/export" -o legacy-floor.json
# 200
curl -sS -X POST "$BASE/_test/import" -H 'Content-Type: application/json' --data-binary @legacy-floor.json
# 204
curl -sS "$BASE/summary?as_of=6" -H 'Authorization: Bearer tok-ops'
# 422 {"error":{"code":"validation_failed","message":"<free text>"}}
curl -sS "$BASE/summary?as_of=7" -H 'Authorization: Bearer tok-ops'
# 200 {"day":7,"open_exposures":0,"overdue":0,"exploited_open":0,"risk":0}
```
