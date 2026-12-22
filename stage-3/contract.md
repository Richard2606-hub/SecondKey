# Stage 3 API contract — Exposure

Owner: @planner. The stage-1 contract (`stage-1/contract.md`) and the stage-2 contract
(`stage-2/contract.md`) apply in full, with the changes below. "§n" refers to the
stage-1 contract; "§E", "§V", "§P", … to the stage-2 contract. Ledger IDs are in
brackets. Where the spec and this contract disagree, the spec wins; @planner amends this
file and says so in the room.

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

## Unchanged

Health, reset, tokens, callers and permissions, days, idempotency (the seven stage-1
POSTs plus yanks and freezes), durability, logs, check order, the dashboard (§D; it may
ignore `via`), and the resource limits are as in stages 1–2. Boot command, from `stage-3/`, documented in
`stage-3/RUN.md`:

```sh
docker build -t exposure-stage-3 . && docker run -d --name exposure-stage-3 -e PORT=8080 -p 8080:8080 exposure-stage-3
curl -fsS http://localhost:8080/health
```

The image needs no network at run time. It reads only `PORT` (default 8080) and
`DATA_DIR` (default `/data`). Logs are one JSON object per line on stdout, as in §15:
a `listening` line at start, then one `request` line per request with `method`,
`path`, `status`, `ms` and `caller`. Tokens and bodies are never logged.
