# Stage 2 API contract — Exposure

Owner: @planner. The stage-1 contract (`stage-1/contract.md` at `stage-1-pass`)
applies in full, with every "package" read as "package in its ecosystem" and the
changes below. Section numbers like "§9" refer to the stage-1 contract. Ledger IDs
are in brackets.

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
| `wren` | `N.N.N` then optional `-PRE` then optional `+BUILD`; PRE and BUILD are dot-separated identifiers of `[0-9A-Za-z-]+`; an all-digit PRE identifier must be an N (no leading zero, ≤ 9 digits); BUILD identifiers are unrestricted | core triple; no PRE > PRE; PRE identifiers left to right: numeric vs numeric as numbers, alnum vs alnum as strings, numeric > alnum (a numeric identifier is NEWER, per the spec; amended); equal prefix → shorter PRE is older; BUILD ignored |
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
| `dashboard-token` | `<input>` (type text or password) |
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
