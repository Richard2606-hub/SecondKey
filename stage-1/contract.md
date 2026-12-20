# Stage 1 API contract — Exposure

Owner: @planner. Written before any code, from the stage-1 spec. Ledger IDs in
brackets. If the spec and this contract ever disagree, the spec wins; @planner
amends this file and says so in the room.

## 0. Conventions

- JSON in, JSON out. Responses with a body carry `Content-Type: application/json`.
  `204` responses have an empty body.
- **Integer** means a JSON number with no fraction and no exponent (`3`, not `3.0`
  or `3e0`); `true`/`false` are never integers. **String** means a JSON string.
- **Version**: `^(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})$`,
  compared as the integer triple (MAJOR, MINOR, PATCH). [S1-21]
- **Range**: object with exactly the two keys `introduced` and `fixed`, each a
  version or `null`. `v` is inside when (`introduced` null or `v ≥ introduced`) and
  (`fixed` null or `v < fixed`). Both versions and `introduced ≥ fixed` → `422`. [S1-22]
- **Package name**: `^[a-z0-9][a-z0-9-]{0,63}$`. **Id** (`team_id`, `deployment_id`,
  `advisory_id`): `^[A-Za-z0-9_.:-]{1,64}$`. Ordering by plain string comparison,
  character by character (code point). [S1-23]
- **Day**: integer ≥ 0. `d` is in a deployment's windows when `d mod 7` ∈ `windows`.
- **Body objects are closed**: any key not listed for that object → `422`. A
  missing listed key → `422` unless marked optional. [S1-09]
- Query parameters not listed for an endpoint are ignored.
- Unknown path or method → `404 not_found`.

## 1. Error shape [S1-08]

```json
{"error": {"code": "<code>", "message": "<human text>"}}
```

| Status | `code` | When |
|---|---|---|
| 401 | `unauthenticated` | Missing `Authorization`, not `Bearer <token>`, or unknown token |
| 403 | `forbidden` | Known token, caller not allowed this endpoint |
| 404 | `not_found` | Unknown id in path; unknown/other team's `deployment_id` (to a team); unknown `team_id` in `POST /tokens`; unknown route |
| 409 | `stale_time` | `day` < highest accepted day |
| 409 | `already_released` | Release of an existing package+version |
| 409 | `already_exists` | Advisory id already known |
| 409 | `already_exploited` | Advisory already flagged |
| 409 | `unknown_release` | Scan lists a package+version never released |
| 409 | `already_planned` | Plan for a day that already has one |
| 409 | `token_taken` | New token equals a token any caller holds or has ever held (since the last reset/import) |
| 409 | `idempotency_key_reuse` | Same caller+key with a different body or path |
| 422 | `validation_failed` | Malformed JSON, body not an object, missing/unknown field, wrong type, out of range, bad `Idempotency-Key`, bad query value |

`message` is free text; checks compare `code` and status only.

## 2. Order of checks [S1-11]

First failure is the response:

1. **Token** → 401
2. **Permission** (caller kind vs endpoint) → 403
3. **Path ids** (unknown deployment / advisory in the path; for a team, another team's deployment) → 404
4. **Body**: `Idempotency-Key` header present and 1–200 chars on the seven idempotent POSTs, then JSON body and query validation → 422
5. **Repeated key** (§12): same caller+key → stored response, or `409 idempotency_key_reuse`
6. **`stale_time`** → 409
7. **State** the request needs (`404` unknown team in `/tokens`, then the 409s above)

Responses from steps 5–7 and successes are stored for the key; responses from
steps 1–4 are not stored (the key never reached the store).

## 3. Callers and permissions [S1-16, S1-17, S1-18]

`Authorization: Bearer <token>`. Caller kinds: `feed`, `scanner`, `team:<team_id>`, `ops`.

| Endpoint | feed | scanner | team | ops |
|---|---|---|---|---|
| `POST /releases` | ✓ | 403 | 403 | 403 |
| `POST /advisories` | ✓ | 403 | 403 | 403 |
| `POST /advisories/{advisory_id}/exploited` | ✓ | 403 | 403 | 403 |
| `GET /advisories/{advisory_id}` | 403 | 403 | 403 | ✓ |
| `POST /deployments/{deployment_id}/scans` | 403 | ✓ | 403 | 403 |
| `GET /deployments/{deployment_id}` | 403 | 403 | own only (else 404) | ✓ |
| `POST /deployments/{deployment_id}/changes` | 403 | 403 | 403 | ✓ |
| `GET /exposures` | 403 | 403 | own deployments | ✓ |
| `POST /plans` | 403 | 403 | 403 | ✓ |
| `POST /tokens` | 403 | 403 | 403 | ✓ |
| `GET /summary` | 403 | 403 | 403 | ✓ |
| `GET /health`, `/_test/*` | no auth | | | |

Permission (403) is decided before path ids, so a feed token on
`GET /deployments/unknown` is `403`, and a team on another team's deployment is `404`.

## 4. Days [S1-20]

Every state-changing endpoint below carries `day` in its body. `day` < highest
accepted day → `409 stale_time`, nothing changes. Equal is accepted. The highest
accepted day becomes `max(highest, day)` only when the response is `200`/`201`.
Never read the wall clock. After reset: highest = 0.

## 5. Health and test endpoints

### `GET /health` [S1-07]
`200 {"status": "ok"}` once ready to serve.

### `POST /_test/reset` [S1-12, S1-13]
Body (all keys required, no others):
```json
{
  "teams":       [{"team_id": "t1", "token": "tok-t1"}],
  "deployments": [{"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 3]}],
  "feed_token": "tok-feed", "scanner_token": "tok-scan", "ops_token": "tok-ops"
}
```
- `teams`, `deployments`: arrays (may be empty). Team objects: exactly `team_id`, `token`.
  Deployment objects: exactly `deployment_id`, `team_id`, `criticality`, `windows`.
- Ids match the id pattern; team ids unique; deployment ids unique; every
  deployment's `team_id` is a listed team.
- Tokens: non-empty strings, all distinct across teams, feed, scanner and ops.
- `criticality` integer 1–5; `windows` non-empty array of distinct integers 0–6.
- Valid → `204`, all state replaced: no releases, advisories, scans, changes,
  exposures, plans, stored keys; token history = the fixture tokens; highest day 0.
- Invalid → `422 validation_failed`, state unchanged.

### `GET /_test/export` [S1-14]
`200` with a JSON document of our own format:
```json
{"format": "exposure-state", "version": 1, "state": {...}, "checksum": "<64 hex>"}
```
The envelope above is the recommended shape, not a checked requirement (the spec
leaves the format to the service); what is checked is S1-14 round-trip and S1-15
rejection. `state` holds everything: teams, deployments (current values and change history),
current tokens and token history per caller, releases, advisories, current scans,
exposures (open and closed), plans, highest accepted day, and the stored
idempotent responses per caller. `checksum` = SHA-256 hex of a fixed service salt
concatenated with the canonical JSON (sorted keys, no whitespace) of `state`.

### `POST /_test/import` [S1-14, S1-15]
Body: an export document. Valid (format, version, checksum, and internally
consistent) → `204`, state replaced by it. Anything else → `422 validation_failed`,
state unchanged.

## 6. `POST /tokens` (ops) [S1-19]

Headers: `Idempotency-Key`. Body: `token` (non-empty string), `day`, and **exactly
one** target:
- `"role": "feed"` or `"role": "scanner"`, or
- `"team_id": "<id>"`.

Both targets, neither, or `role` with any other value → `422`.
Checks after `stale_time`: unknown `team_id` → `404 not_found`; `token` equal to any
token any caller holds or has held → `409 token_taken`.

```
POST /tokens   {"team_id": "t1", "token": "new-t1", "day": 12}
→ 200 {"token": {"team_id": "t1", "day": 12}}
POST /tokens   {"role": "scanner", "token": "new-scan", "day": 12}
→ 200 {"token": {"role": "scanner", "day": 12}}
```
The response never contains the token. The caller's previous token becomes unknown
(`401`); the new token acts as that caller, keeping its idempotency keys.

## 7. Releases [S1-24]

```
POST /releases (feed)   Idempotency-Key
{"package": "libz", "version": "1.2.0", "day": 0}
→ 201 {"release": {"package": "libz", "version": "1.2.0", "day": 0}}
```
Existing package+version → `409 already_released`.

## 8. Advisories [S1-25, S1-26, S1-27]

```
POST /advisories (feed)   Idempotency-Key
{"advisory_id": "A1", "package": "libz",
 "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
 "severity": 75, "likelihood": 120, "day": 3}
→ 201 {"advisory": {"advisory_id": "A1", "package": "libz",
        "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
        "severity": 75, "likelihood": 120,
        "published_day": 3, "exploited_day": null}}
```
- `ranges`: 1–10 ranges, returned in the order given. `severity` integer 0–100;
  `likelihood` integer 0–1000. The package need not be released.
- Known `advisory_id` → `409 already_exists`.
- On acceptance, every deployment currently running `package` at a version inside
  a range opens an exposure with `opened_day = day`.

```
POST /advisories/{advisory_id}/exploited (feed)   Idempotency-Key
{"day": 9}
→ 200 {"advisory": {...same fields..., "exploited_day": 9}}
```
Already flagged → `409 already_exploited`.

```
GET /advisories/{advisory_id} (ops)
→ 200 {"advisory": {...}}
```

## 9. Deployments and scans [S1-28 … S1-31]

Deployment record:
```json
{"deployment": {"deployment_id": "d1", "team_id": "t1", "criticality": 3,
                "windows": [0, 3],
                "packages": [{"package": "libz", "version": "1.0.0"}],
                "last_scan_day": 4}}
```
`packages` sorted by package name; `windows` sorted ascending; `last_scan_day` is
`null` before the first scan.

```
POST /deployments/{deployment_id}/scans (scanner)   Idempotency-Key
{"day": 4, "packages": [{"package": "libz", "version": "1.0.0"}]}
→ 200 {"deployment": {...}}
```
- `packages`: array (may be empty) of objects with exactly `package`, `version`.
  A package listed twice → `422`.
- Any package+version not released → `409 unknown_release` (state step).
- The list replaces what the deployment runs; `last_scan_day = day`. Exposures are
  recomputed for this deployment at `day`: those that no longer hold close; those
  that start holding open with `opened_day = day`; those that still hold (same
  advisory, version still inside a range, even if the version changed) stay open
  unchanged — `version` in the exposure always shows the current running version.

```
POST /deployments/{deployment_id}/changes (ops)   Idempotency-Key
{"day": 20, "criticality": 5, "windows": [1, 4]}
→ 200 {"deployment": {...}}
```
`day` plus at least one of `criticality` (1–5) and `windows` (non-empty, distinct,
0–6); neither → `422`. New values take effect from `day` on: the record, weights
(§11) and later plans. Open exposures keep their `fix_by`.

## 10. Exposures [S1-32 … S1-35]

```json
{"deployment_id": "d1", "advisory_id": "A1", "package": "libz", "version": "1.0.0",
 "opened_day": 4, "fix_by": 34, "exploited": false, "overdue": false}
```
- Open exactly while the deployment's current scan runs the advisory's package at a
  version inside one of its ranges.
- `fix_by = opened_day + 7` if severity ≥ 90; `+30` if 70–89; `+90` if 40–69;
  `+180` if < 40. Fixed at opening.
- `exploited` = advisory has an `exploited_day`. `overdue` = highest accepted day > `fix_by`.

```
GET /exposures?deployment_id=d1&limit=100&after=d1/A1   (team: own; ops: all)
→ 200 {"exposures": [...], "has_more": false}
```
- Open exposures only, sorted by (`deployment_id`, `advisory_id`).
- `limit`: decimal integer 1–500, default 100; otherwise `422`.
- `after`: `<deployment_id>/<advisory_id>`, exactly one `/`, both parts valid ids;
  otherwise `422`. Returns items whose (`deployment_id`, `advisory_id`) sort strictly
  after it; it need not name an existing exposure.
- `deployment_id`: only that deployment's; unknown, or another team's to a team → `404`.
- `has_more` true when more items follow the returned page.
- Validation of `limit`/`after` (422) comes before the `deployment_id` lookup (404).

## 11. Risk and summary [S1-40, S1-41]

Weight of an open exposure on day `d`:
```
criticality(d) × severity × (10 if exploited_day ≤ d else 1) × (5 if d > fix_by else 1)
```
```
GET /summary (ops)
→ 200 {"day": 41, "open_exposures": 212, "overdue": 9, "exploited_open": 14, "risk": 187400}
```
All as of `day` = highest accepted day; `risk` = sum of weights on that day.

## 12. Plans [S1-36 … S1-39]

```
POST /plans (ops)   Idempotency-Key
{"day": 7, "slots": 12}
→ 201 {"plan": {"day": 7, "slots": 12,
        "upgrades": [{"deployment_id": "d1", "package": "libz", "version": "1.2.0"}]}}
```
`slots` integer 0–1000. A day that already has a plan → `409 already_planned`.
`upgrades` sorted by (`deployment_id`, `package`). The plan changes nothing a
deployment runs.

**Hard rules** (checked on every plan):
- R3: each upgrade's deployment has `day mod 7` in its windows (as of `day`); it
  runs the package; the version is released and newer than the running one; at
  most one upgrade per deployment+package; at most `slots` upgrades.
- R4: let **candidates** be the eligible deployment+package pairs for which some
  released newer version lies outside every range of at least one advisory with an
  open exposure on that pair. Then `len(upgrades) = min(slots, len(candidates))`,
  and every upgrade is a candidate pair with such a closing version.

**Selection policy** (better than the spec's starting policy; deterministic). R3
and R4 are hard requirements. The policy below is the builder's target, but nobody
checks exact upgrade lists against it. It is judged by S1-39: on a seeded quarter,
its loss is no worse than the spec §14 starting policy's.
1. For each candidate pair (deployment `D`, package `P`, running `r`), let `g` be the
   days until `D`'s next window after `day` (1–7, using `D`'s windows now). The
   horizon is days `day … day+g−1`.
2. For each released version `v > r` that closes at least one open exposure on the
   pair, let `remaining(v)` = sum over the horizon of the weights of the exposures
   the pair would hold at `v`: advisories on `P` whose ranges contain both `r` and `v`
   keep their exposure (its `fix_by`); advisories whose ranges contain `v` but not `r`
   would open new ones with `opened_day = day`. Use current criticality and
   exploited flags.
3. The pair's chosen version is the `v` with the smallest `remaining(v)`; tie → the
   oldest `v`. The pair's **value** = (sum over the horizon of the pair's current
   open weights) − `remaining(v)`.
4. Rank pairs by value (highest first); tie → lower `deployment_id`, then lower
   `package`. Take the first `slots`.

## 13. Idempotency [S1-42, S1-43]

- Required on the seven POSTs above. `Idempotency-Key` 1–200 characters; missing,
  empty or longer → `422`.
- Store key: (caller, key). Caller = `feed`, `scanner`, `ops`, or `team:<id>` — not
  the token. Stored with the method+path, the parsed body (compared as JSON values,
  so whitespace and key order don't matter), and the full response (status + body).
- Same caller+key, same path and equal body → the stored response, no effect,
  before `stale_time`. Different path or body → `409 idempotency_key_reuse` (not stored).
- Stored responses, like every state change, are durable before the response is sent.

## 14. Durability [S1-06]

Every state change, including a stored idempotent response and the highest
accepted day, is on disk (fsync) before the response is written. On start the
service restores the last state. Data lives inside the container filesystem at
`$DATA_DIR` (default `/data`), which survives `docker restart`/`docker kill` +
`docker start` of the same container.

## 15. Boot and logs [S1-01 … S1-05, S1-45]

Boot (in `RUN.md`, from the stage folder):
```sh
docker build -t exposure-stage-1 . && docker run -d --name exposure-stage-1 -e PORT=8080 -p 8080:8080 exposure-stage-1
curl -fsS http://localhost:8080/health
```
The image needs no network at run time and reads only `PORT` (default 8080) and
`DATA_DIR` (default `/data`).

Logs: one JSON object per line on stdout.
- Start: `{"ts": "<ISO-8601 UTC>", "event": "listening", "port": 8080}`
- Each request: `{"ts": "...", "event": "request", "method": "POST", "path": "/plans", "status": 201, "ms": 12, "caller": "ops"}`
  (`caller` = `feed`/`scanner`/`ops`/`team:<id>`/`-`). Never log tokens or bodies.

## 16. Resource targets [S1-04, S1-05]

Ready < 60 s; every request < 1 s (`/_test/reset`, `/_test/import` < 10 s) with 50 in
flight at: 20 teams, 300 deployments, 100 packages, 3,000 releases, 600 advisories,
30 packages per deployment, 180 days.
