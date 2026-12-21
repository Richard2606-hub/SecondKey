# Exposure API — Stage 1

Derived from [contract.md](contract.md), including amendment `1d812702f61e636431dc4b9881d1d8cc8669ea09` to original revision `8d9972e2f737db590a566abc2375f832af448c00`. The contract controls behavior. All 16 example requests covering the 15 endpoints were verified on 2026-12-21 against `stage-1-pass`, commit `04652eab495facd74aef0b5adb678022abce5001`, using Checker's RUN container at localhost:8080.

## Requests, types and responses

Send JSON bodies with `Content-Type: application/json`. Responses with bodies are JSON; a 204 has no body. All object fields below are required unless explicitly optional; extra fields, including nested fields, fail validation. GET requests have no body. Unlisted query parameters are ignored.

| Type | Shape or constraint |
|---|---|
| Day | JSON integer >= 0 |
| Integer | No fraction or exponent; booleans are invalid |
| Id | String matching `^[A-Za-z0-9_.:-]{1,64}$` |
| Package | String matching `^[a-z0-9][a-z0-9-]{0,63}$` |
| Version | Three dot-separated integers, each 0–999999999 without leading zeros; numerical triple comparison |
| Range | `{introduced: Version&#124;null, fixed: Version&#124;null}`; introduced inclusive, fixed exclusive; when both set, introduced < fixed |
| PackageVersion | `{package: Package, version: Version}` |
| Windows | Nonempty array of distinct integers 0–6; day is eligible when `day % 7` is in this array |
| Deployment | `{deployment_id: Id, team_id: Id, criticality: integer 1–5, windows: Windows, packages: PackageVersion[], last_scan_day: Day&#124;null}`; windows ascending, packages by name |
| Advisory | `{advisory_id: Id, package: Package, ranges: Range[1–10], severity: integer 0–100, likelihood: integer 0–1000, published_day: Day, exploited_day: Day&#124;null}`; ranges preserve request order |
| Exposure | `{deployment_id: Id, advisory_id: Id, package: Package, version: Version, opened_day: Day, fix_by: Day, exploited: boolean, overdue: boolean}` |
| Plan | `{day: Day, slots: integer 0–1000, upgrades: [{deployment_id: Id, package: Package, version: Version}]}`; upgrades ordered by deployment_id, then package |
| Export | Opaque service-produced JSON document. Recommended envelope: `{format: "exposure-state", version: 1, state: object, checksum: string of 64 hex characters}`; the envelope is advisory, not a required wire shape |

The schema notation above describes JSON fields; examples below use literal JSON. String ordering is by code point. Every authenticated endpoint requires `Authorization: Bearer <token>`. A known token with the wrong role gets 403. Teams can read only their deployments; another team's deployment appears absent (404).

All seven authenticated POST routes require `Idempotency-Key`, a string of 1–200 characters. Keys belong to callers, not tokens. Repeating a key with equal parsed JSON and the same method/path returns the original status and body, including stored refusals, before the stale-day check. Different body or path returns 409 `idempotency_key_reuse`. Rotation and restart preserve keys. Validation and authentication failures are not stored.

Accepted 200/201 writes raise the highest day to `max(highest, day)`. A lower day returns 409 `stale_time`; equal days work. Reset starts at day 0. Reset and import are administrative state replacements and have no `day` field.

## Endpoint reference

| Method and path | Caller | Request | Success response | Endpoint-specific failures |
|---|---|---|---|---|
| `GET /health` | Public | None | 200 `{"status":"ok"}` | — |
| `POST /_test/reset` | Public | `{teams: [{team_id: Id, token: nonempty string}], deployments: [{deployment_id: Id, team_id: Id, criticality: integer 1–5, windows: Windows}], feed_token: nonempty string, scanner_token: nonempty string, ops_token: nonempty string}` | 204, empty | 422 invalid fixture |
| `GET /_test/export` | Public | None | 200 Export | — |
| `POST /_test/import` | Public | Unmodified Export from this service | 204, empty | 422 unrecognized, edited or inconsistent document |
| `POST /releases` | feed | `{package: Package, version: Version, day: Day}` | 201 `{release: {package: Package, version: Version, day: Day}}` | 409 `already_released` |
| `POST /advisories` | feed | `{advisory_id: Id, package: Package, ranges: Range[1–10], severity: integer 0–100, likelihood: integer 0–1000, day: Day}` | 201 `{advisory: Advisory}`; published_day = day, exploited_day = null | 409 `already_exists` |
| `POST /advisories/{advisory_id}/exploited` | feed | `{day: Day}` | 200 `{advisory: Advisory}`; exploited_day = day | 404 unknown advisory; 409 `already_exploited` |
| `GET /advisories/{advisory_id}` | ops | None | 200 `{advisory: Advisory}` | 404 unknown advisory |
| `POST /deployments/{deployment_id}/scans` | scanner | `{day: Day, packages: PackageVersion[]}` | 200 `{deployment: Deployment}` | 404 unknown deployment; 422 duplicate package; 409 `unknown_release` |
| `GET /deployments/{deployment_id}` | ops or own team | None | 200 `{deployment: Deployment}` | 404 unknown or inaccessible deployment |
| `POST /deployments/{deployment_id}/changes` | ops | `{day: Day, criticality?: integer 1–5, windows?: Windows}`; at least one optional field required | 200 `{deployment: Deployment}` | 404 unknown deployment; 422 neither change supplied |
| `GET /exposures` | ops or team | Optional query `deployment_id: Id`, `limit: decimal integer 1–500` (default 100), `after: "<deployment_id>/<advisory_id>"` | 200 `{exposures: Exposure[], has_more: boolean}` | 422 bad limit/cursor; 404 unknown or inaccessible deployment filter |
| `POST /plans` | ops | `{day: Day, slots: integer 0–1000}` | 201 `{plan: Plan}` | 409 `already_planned` |
| `POST /tokens` | ops | `{token: nonempty string, day: Day, role?: "feed"&#124;"scanner", team_id?: Id}`; exactly one target required | 200 `{token: {role: "feed"&#124;"scanner", day: Day}}` or `{token: {team_id: Id, day: Day}}`; token secret omitted | 422 invalid target; 404 unknown team; 409 `token_taken` |
| `GET /summary` | ops | None | 200 `{day: Day, open_exposures: integer, overdue: integer, exploited_open: integer, risk: integer}` | — |

Reset allows empty teams/deployments arrays. IDs must be unique within each kind, all deployment teams must be listed, and every token must be distinct across all callers. Reset erases releases, advisories, scans, changes, exposures, plans and stored keys, and resets token history to the fixture tokens. Invalid reset/import leaves state unchanged.

Export retains all state, including change history, closed exposures, token history, highest day and stored responses. The recommended envelope uses SHA-256 of the service's fixed salt followed by canonical state JSON (sorted keys, no whitespace). Its exact shape is service-defined: round-trip behavior and rejection of unproduced/edited documents are the requirements. Preserve the exported document intact rather than constructing one.

Scans replace the complete running-package list; empty means nothing runs. Before any scan, `last_scan_day` is null. Advisories may name unreleased packages. Publication and scans open exposures when the running version is in any advisory range. Leaving all ranges closes an exposure; returning opens a new one. Remaining in-range preserves opened_day/fix_by even after a version change. Exposure version always reflects what runs.

`fix_by` is opened_day plus 7 / 30 / 90 / 180 for severity >=90 / 70–89 / 40–69 / <40, respectively. It never changes. Overdue means highest day > fix_by; exploited means exploited_day exists. Changes affect criticality/windows from their day onward, preserving existing fix_by values.

Exposures returns only open records, ordered by deployment_id then advisory_id. The cursor contains exactly one slash and two valid IDs, need not exist, and excludes all records at or before its pair. `has_more` indicates additional records beyond the returned page. Limit/cursor validation precedes deployment filter lookup.

Plans never change running versions. Each upgrade requires an eligible window, a currently running package and a released newer version. At most one upgrade per deployment/package is returned. A candidate pair has a newer released version outside every range of at least one currently open advisory. Upgrade count is exactly min(slots, candidate count), and each chosen version closes at least one such exposure.

The contract's target selection policy uses the horizon from plan day until the day before the next window (1–7 days away). For each candidate version, sum the remaining exposure weights across that horizon, retaining fix_by for advisories containing both old/new versions and opening newly introduced exposures on plan day. Choose the lowest remaining sum, breaking ties toward the oldest version. Rank pairs by current horizon risk minus remaining risk, descending, then deployment_id/package ascending. Take the first slots. This policy is guidance rather than an exact-list guarantee: R3/R4 remain mandatory, and seeded-quarter loss must be no worse than the spec's starting policy (S1-39).

Summary uses the highest accepted day. Risk sums `criticality(day) * severity * (10 if exploited_day <= day else 1) * (5 if day > fix_by else 1)` over open exposures.

Token rotation revokes the old token immediately; the new token assumes its caller and stored keys. Any currently or formerly held token since reset/import is taken. Ops itself cannot be rotated by this endpoint.

## Errors and precedence

Every error body is `{"error":{"code":"<code>","message":"<human text>"}}`; message wording is unspecified.

| Status | Codes |
|---|---|
| 401 | `unauthenticated` (missing, malformed or unknown bearer token) |
| 403 | `forbidden` |
| 404 | `not_found` |
| 409 | `stale_time`, `already_released`, `already_exists`, `already_exploited`, `unknown_release`, `already_planned`, `token_taken`, `idempotency_key_reuse` |
| 422 | `validation_failed` (malformed JSON, invalid object/field/type/range, header or query) |

Check order: token, permission, path IDs, idempotency header then body/query validation, repeated key, stale day, state requirements. Unknown team in `/tokens` is a state check after stale day. Successes and responses from repeated-key/stale/state stages are stored, except the key-reuse refusal does not replace the original record. Unknown routes/methods return 404 `not_found`.

## Example requests

Run these in order in a POSIX shell with curl, against a disposable instance from [RUN.md](RUN.md). Reset destroys existing data. All examples intentionally use day 0; use fresh keys if repeating writes outside a reset. Save exported files outside the result repository. The expected statuses and JSON below matched the passed build; JSON key ordering is immaterial. Scribe executed the extracted curl argument lists with curl.exe on Windows. Proof script and per-request log are outside the repository at `C:/Users/asus/Downloads/SecondKey/band-work/logs/scribe/prove_api.py` and `api-proof-04652ea.log` in that directory. The check covered the two responses referenced by earlier examples, empty 204 bodies, and successful import of the actual exported document.

```sh
BASE=http://localhost:8080
curl -sS "$BASE/health"
# 200 {"status":"ok"}

curl -sS -X POST "$BASE/_test/reset" -H 'Content-Type: application/json' \
  -d '{"teams":[{"team_id":"t1","token":"tok-t1"}],"deployments":[{"deployment_id":"d1","team_id":"t1","criticality":3,"windows":[0,3]}],"feed_token":"tok-feed","scanner_token":"tok-scan","ops_token":"tok-ops"}'
# 204, empty body

curl -sS -X POST "$BASE/releases" -H 'Authorization: Bearer tok-feed' \
  -H 'Idempotency-Key: docs-release-1' -H 'Content-Type: application/json' \
  -d '{"package":"libz","version":"1.0.0","day":0}'
# 201 {"release":{"package":"libz","version":"1.0.0","day":0}}

# Second release supplies the newer fixed version used by the plan.
curl -sS -X POST "$BASE/releases" -H 'Authorization: Bearer tok-feed' \
  -H 'Idempotency-Key: docs-release-2' -H 'Content-Type: application/json' \
  -d '{"package":"libz","version":"1.2.0","day":0}'
# 201 {"release":{"package":"libz","version":"1.2.0","day":0}}

curl -sS -X POST "$BASE/advisories" -H 'Authorization: Bearer tok-feed' \
  -H 'Idempotency-Key: docs-advisory' -H 'Content-Type: application/json' \
  -d '{"advisory_id":"A1","package":"libz","ranges":[{"introduced":"1.0.0","fixed":"1.2.0"}],"severity":75,"likelihood":120,"day":0}'
# 201 {"advisory":{"advisory_id":"A1","package":"libz","ranges":[{"introduced":"1.0.0","fixed":"1.2.0"}],"severity":75,"likelihood":120,"published_day":0,"exploited_day":null}}

curl -sS -X POST "$BASE/deployments/d1/scans" -H 'Authorization: Bearer tok-scan' \
  -H 'Idempotency-Key: docs-scan' -H 'Content-Type: application/json' \
  -d '{"day":0,"packages":[{"package":"libz","version":"1.0.0"}]}'
# 200 {"deployment":{"deployment_id":"d1","team_id":"t1","criticality":3,"windows":[0,3],"packages":[{"package":"libz","version":"1.0.0"}],"last_scan_day":0}}

curl -sS -X POST "$BASE/advisories/A1/exploited" -H 'Authorization: Bearer tok-feed' \
  -H 'Idempotency-Key: docs-exploited' -H 'Content-Type: application/json' -d '{"day":0}'
# 200 {"advisory":{"advisory_id":"A1","package":"libz","ranges":[{"introduced":"1.0.0","fixed":"1.2.0"}],"severity":75,"likelihood":120,"published_day":0,"exploited_day":0}}

curl -sS "$BASE/advisories/A1" -H 'Authorization: Bearer tok-ops'
# 200, same advisory object as the preceding response

curl -sS "$BASE/deployments/d1" -H 'Authorization: Bearer tok-t1'
# 200, same deployment object as the scan response

curl -sS -X POST "$BASE/deployments/d1/changes" -H 'Authorization: Bearer tok-ops' \
  -H 'Idempotency-Key: docs-change' -H 'Content-Type: application/json' \
  -d '{"day":0,"criticality":5}'
# 200 {"deployment":{"deployment_id":"d1","team_id":"t1","criticality":5,"windows":[0,3],"packages":[{"package":"libz","version":"1.0.0"}],"last_scan_day":0}}

curl -sS "$BASE/exposures?deployment_id=d1&limit=1" -H 'Authorization: Bearer tok-t1'
# 200 {"exposures":[{"deployment_id":"d1","advisory_id":"A1","package":"libz","version":"1.0.0","opened_day":0,"fix_by":30,"exploited":true,"overdue":false}],"has_more":false}

curl -sS -X POST "$BASE/plans" -H 'Authorization: Bearer tok-ops' \
  -H 'Idempotency-Key: docs-plan' -H 'Content-Type: application/json' -d '{"day":0,"slots":1}'
# 201 {"plan":{"day":0,"slots":1,"upgrades":[{"deployment_id":"d1","package":"libz","version":"1.2.0"}]}}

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
