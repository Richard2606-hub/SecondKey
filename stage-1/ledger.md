# Stage 1 ledger — Exposure

Owner: @planner. Source: the stage-1 spec only. Every entry names a requirement in
our own words and an acceptance condition a check can verify. The written API
contract is `contract.md` in this folder; where the two disagree, the spec wins and
the contract is amended.

## Delivery and runtime

| ID | Requirement | Acceptance condition |
|---|---|---|
| S1-01 | The folder is a complete service: source, `Dockerfile`, `RUN.md`. One command in `RUN.md` builds and starts it from a clean clone with no manual setup. | Fresh clone of the handed SHA → the `RUN.md` command builds the image and the container answers `GET /health` with `200`. |
| S1-02 | The image starts with `-e PORT=<port>` and listens on that port. | `docker run -e PORT=9123 -p 9123:9123 <img>` → `GET :9123/health` = `200`. |
| S1-03 | No outbound network at run time; every dependency is vendored or installed at `docker build`. | Container started with `--network none` (port check via `docker exec` or published port on an internal network) still boots and serves `/health`. |
| S1-04 | First healthy response within 60 s of start, inside 2 vCPU / 3 GiB. | Time from `docker run` to first `200` on `/health` < 60 s with `--cpus 2 --memory 3g`. |
| S1-05 | Every request answers within 1 s (10 s for `/_test/reset` and `/_test/import`) with up to 50 requests in flight, at full data volume (20 teams, 300 deployments, 100 packages, 3,000 releases, 600 advisories, 30 packages per deployment, 180 days). | A load probe at full volume with 50 concurrent clients: no request over its limit; `POST /plans` at full volume < 1 s. Timing is client-side wall time, measured by a client that is not itself the bottleneck: connection/opener set-up done before the timed loop, or one process per in-flight request. Report the client's CPU use and the service's logged `ms` alongside. Any request over its limit under such a client is a FAIL. (Amended after FAIL 2.) |
| S1-05a | (Narrowed from S1-05 after FAIL 3.) `POST /plans` with `slots: 1000` at full volume (about 54,000 open exposures, 300 deployments × 30 packages) answers in < 1 s for every one of 180 consecutive daily plans (days 0–179), including while 50-way read bursts run. | Checker's three full-volume trials: no `/plans` over 1 s in any trial. Builder's target for margin: every plan < 400 ms client-side, with the service's logged `ms` reported. |
| S1-05b | (Narrowed from S1-05 after FAIL 3.) `GET /_test/export` at full volume answers in < 1 s; the 10 s allowance covers only `POST /_test/reset` and `POST /_test/import`. | Checker's three full-volume trials: no export over 1 s. Builder's target: < 400 ms client-side. The export still round-trips (S1-14). |
| S1-06 | State survives a container restart, including a kill with no chance to shut down; every response already sent stays true. | Make writes, `docker kill -s KILL`, `docker start` the same container → every earlier response (records, exposures, idempotent replays, highest day) is unchanged. |
| S1-07 | `GET /health` returns `200` once ready. | As S1-01. |
| S1-08 | One error shape: `{"error": {"code", "message"}}` with the status the spec gives. | Every non-2xx probe returns exactly that shape with the contract's code. |
| S1-09 | Malformed JSON, missing field, wrong type, value out of range, or an unknown field in the body or in any object inside it → `422 validation_failed`. | Probes for each case on every POST endpoint → `422 validation_failed`, state unchanged. |
| S1-10 | Unknown id in a path → `404 not_found`. | Probe each path-id endpoint with an unknown id → `404 not_found`. |
| S1-11 | Checks run in this order, first failure wins: token → permission → path ids → body (incl. `Idempotency-Key` header) → repeated key → `stale_time` → state. | Probes combining two faults return the earlier one (e.g. bad token + bad body → `401`; forbidden + unknown path id → `403`; bad body + stale day → `422`; replay of a stored key with a stale day → the stored response). |

## Test endpoints

| ID | Requirement | Acceptance condition |
|---|---|---|
| S1-12 | `POST /_test/reset` replaces all state with the fixture (teams with tokens, deployments, feed/scanner/ops tokens) and returns `204`. After it: highest day 0, no releases, advisories, scans, plans, stored keys or token history. | Reset → old data gone, fixture tokens work, a `day: 0` write is accepted. |
| S1-13 | Reset validation: ids match the id pattern and are unique; tokens are non-empty and unique across all callers; `criticality` 1–5; `windows` non-empty, distinct, 0–6; each deployment's `team_id` is listed; no unknown fields. An invalid body → `422` and changes nothing. | Each invalid fixture → `422`, and the previous state still answers as before. |
| S1-14 | `GET /_test/export` returns a document; `POST /_test/import` restores from it (`204`), after which the service behaves exactly as the exporter would have, including stored idempotent responses, token history and highest day. | Export → reset to something else → import → every read and every replayed key matches the exporting service. |
| S1-15 | An import of a document the service did not produce (foreign JSON, edited export, non-JSON) → `422 validation_failed`, state unchanged. | Import `{}`, a hand-edited export and garbage → each `422`, state unchanged. |

## Callers and tokens

| ID | Requirement | Acceptance condition |
|---|---|---|
| S1-16 | Every endpoint except `/health` and `/_test/*` needs `Authorization: Bearer <token>`; missing or unknown → `401 unauthenticated`. | Each endpoint without / with a bogus token → `401`. |
| S1-17 | Permission matrix (feed, scanner, team, ops) as in the contract; a known token calling outside it → `403 forbidden`. | Every caller × every endpoint matches the contract's matrix. |
| S1-18 | A team reading another team's deployment (path or `deployment_id` query) gets `404 not_found`, not `403`. | Team t1 → `GET /deployments/<t2's>` = `404`; `GET /exposures?deployment_id=<t2's>` = `404`. |
| S1-19 | `POST /tokens` (ops) gives a new token to the feed, the scanner or a team: body has `token`, `day` and exactly one target (`role` = `feed`/`scanner`, or `team_id`). Unknown team → `404`; a token any caller holds or has held → `409 token_taken`. Old token becomes unknown, new one acts as that caller. Response does not repeat the token. | Rotate each kind → old token `401`, new token works with the same permissions; re-using any current/past token → `409 token_taken`; both / neither target → `422`. |

## Days, versions, names

| ID | Requirement | Acceptance condition |
|---|---|---|
| S1-20 | Every state-changing request carries `day` (integer ≥ 0). A `day` below the highest accepted day → `409 stale_time`, nothing changes. Highest accepted day rises only on `200`/`201`. Equal day is allowed. | Write at day 5, then day 4 → `409 stale_time`; a refused request at day 9 does not raise the highest day. |
| S1-21 | Versions are `MAJOR.MINOR.PATCH`, ≤ 9 digits each, no leading zero, nothing else; compare numerically per component. Anything else → `422`. | `1.10.0` > `1.9.0`; `01.0.0`, `1.0`, `1.0.0-rc1`, `v1.0.0`, `1.0.0 `, 10-digit component → `422`. |
| S1-22 | Ranges: `introduced`/`fixed` each a version or null; inside when `≥ introduced` (or null) and `< fixed` (or null); both versions → introduced < fixed else `422`. | Range `[1.0.0, 1.2.0)` contains `1.0.0`, `1.1.9`; not `1.2.0`, `0.9.9`; `{1.2.0, 1.2.0}` → `422`. |
| S1-23 | Package names match `^[a-z0-9][a-z0-9-]{0,63}$`; ids match `^[A-Za-z0-9_.:-]{1,64}$`; ordering by plain string (code-point) comparison. | `Libz`, `-x`, 65-char name → `422`; lists order `D10` before `D9`. |

## Releases and advisories

| ID | Requirement | Acceptance condition |
|---|---|---|
| S1-24 | `POST /releases` (feed) records a release → `201`; a repeated package+version → `409 already_released`. | Contract shapes match; duplicate → `409`. |
| S1-25 | `POST /advisories` (feed): `advisory_id`, `package`, 1–10 `ranges`, `severity` 0–100, `likelihood` 0–1000, `day`; package need not be released; known id → `409 already_exists`; `201` with `published_day`, `exploited_day: null`. | Contract shapes match; 0 or 11 ranges, severity 101, likelihood 1001 → `422`. |
| S1-26 | `POST /advisories/{id}/exploited` (feed) sets `exploited_day` → `200`; already flagged → `409 already_exploited`. | Flag → `200` with `exploited_day`; again with a new key → `409`. |
| S1-27 | `GET /advisories/{id}` (ops only) → `{"advisory": {...}}`. | Shape matches; unknown → `404`. |

## Deployments and scans

| ID | Requirement | Acceptance condition |
|---|---|---|
| S1-28 | `POST /deployments/{id}/scans` (scanner) replaces what the deployment runs (empty list = nothing) → `200 {"deployment"}`; duplicate package → `422`; unreleased package+version → `409 unknown_release`. | After a scan, `GET` shows exactly the scanned list; the three refusals behave as stated and change nothing. |
| S1-29 | What a deployment runs changes only through its latest scan (rule 1); plans never change it. | After `POST /plans`, `GET /deployments/{id}` still shows the scanned versions. |
| S1-30 | `GET /deployments/{id}` (own team, ops) returns the record; `packages` in package-name order; `last_scan_day` null before the first scan; `windows` ascending. | Shape and ordering match the contract. |
| S1-31 | `POST /deployments/{id}/changes` (ops): `day` + at least one of `criticality`, `windows` → `200 {"deployment"}`; the new values apply from that day on (record, weights, later plans); open exposures keep their `fix_by`. | Change → record updated; `/summary` risk uses new criticality; next plan uses new windows; `fix_by` unchanged; body with neither → `422`. |

## Exposures

| ID | Requirement | Acceptance condition |
|---|---|---|
| S1-32 | An exposure (deployment × advisory) is open exactly while the deployment runs the advisory's package at a version inside one of its ranges (rule 2). It opens on the day that starts holding (scan day or advisory `published_day`) and closes the day it stops; holding again later is a new exposure with a new `opened_day`. | Scan in-range → open at scan day; publish over an existing scan → open at publish day; rescan same version → same exposure; rescan out of range → gone; back in range → new `opened_day`. |
| S1-33 | `fix_by = opened_day + 7` (severity ≥ 90), `+30` (70–89), `+90` (40–69), `+180` (< 40); set when it opens and never changes (rule 5). | Each band's boundary (39/40, 69/70, 89/90) gives the stated offset; later changes don't move it. |
| S1-34 | Exposure fields: `deployment_id`, `advisory_id`, `package`, `version` (running), `opened_day`, `fix_by`, `exploited` (advisory flagged), `overdue` (highest accepted day > `fix_by`). | Field-by-field match; `overdue` flips the first day after `fix_by`. |
| S1-35 | `GET /exposures` (team: own deployments; ops: all) lists open exposures ordered by `deployment_id` then `advisory_id`, with `has_more`; query `deployment_id`, `limit` (1–500, default 100), `after` (`<deployment_id>/<advisory_id>`, continue strictly after it). Bad `limit`/`after` → `422`; unknown or other team's `deployment_id` → `404`. | Paging through with `after` visits every open exposure exactly once in order; `has_more` false on the last page; errors as stated. |

## Plans

| ID | Requirement | Acceptance condition |
|---|---|---|
| S1-36 | `POST /plans` (ops) `{"day", "slots" 0–1000}` → `201 {"plan": {"day", "slots", "upgrades"}}`; a day that already has a plan → `409 already_planned`. | Shape matches; second plan for the same day (new key) → `409`. |
| S1-37 | Rule 3: every upgrade is for a deployment whose windows (as of the plan's day) include `day mod 7`, for a package it runs, to a released version newer than the one it runs; at most `slots` upgrades; at most one per deployment+package. | On random fleets, every plan satisfies all five conditions. |
| S1-38 | Rule 4: the plan has fewer than `slots` upgrades only when no further allowed upgrade would close an open exposure (an upgrade closes an exposure when its version lies outside every range of that advisory). | On random fleets, `len(upgrades) == min(slots, number of eligible deployment+package pairs with a closing version)`. |
| S1-39 | The plan chooses upgrades that lower the quarter's loss (sum over days of the weights of exposures still holding after each day's plan), at least as well as the spec's starting policy. | On a seeded simulated quarter, our loss ≤ the starting policy's loss. |

## Risk

| ID | Requirement | Acceptance condition |
|---|---|---|
| S1-40 | Weight on day d = criticality(d) × severity × (10 if exploited_day ≤ d else 1) × (5 if d > fix_by else 1). | Hand-computed weights match `/summary` risk for exploited / overdue / both / neither. |
| S1-41 | `GET /summary` (ops) → `{"day", "open_exposures", "overdue", "exploited_open", "risk"}` as of the highest accepted day. | Counts and risk match a hand computation. |

## Retries

| ID | Requirement | Acceptance condition |
|---|---|---|
| S1-42 | The seven POSTs (`/releases`, `/advisories`, `/advisories/{id}/exploited`, `/deployments/{id}/scans`, `/deployments/{id}/changes`, `/tokens`, `/plans`) require `Idempotency-Key` of 1–200 characters; missing/empty/longer → `422`. | Each endpoint without the header → `422`. |
| S1-43 | Same caller + same key + same path + same body → the first response again (status and body, refusals included), nothing changes; recognised before `stale_time`. Same key with a different body or path → `409 idempotency_key_reuse`. Keys belong to the caller, not its token, and survive token rotation and restarts. | Replay → identical bytes-equivalent JSON and status, no duplicate effects; replay after a higher day → stored response, not `stale_time`; changed body → `409`; rotate token then replay → stored response; kill/start then replay → stored response. |

## Process

| ID | Requirement | Acceptance condition |
|---|---|---|
| S1-44 | Built from these requirements only: no source, API docs or schemas from existing products in this domain; never written to the shipped tests. | Commit messages cite ledger IDs; @builder states no shipped test was read or run. |
| S1-45 | One JSON log line per request on stdout, no tokens in logs (contract §Logs). | `docker logs` shows one line per request with the contract's fields and no bearer values. |
