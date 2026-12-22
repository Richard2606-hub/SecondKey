# Exposure — stage 3: build and run

Python 3.12 standard library only (an asyncio HTTP/1.1 server, an fsync'd
snapshot and a group-committed journal). No packages are installed; the image needs no network at run time.
Stage 2 added ecosystems (`plain`, `wren`, `heron`, `crane`), yanks, freezes,
shared upgrade slots, import of a stage-1 export, and the dashboard at `/dashboard`.
Stage 3 adds requirements on releases (`requires`), `via` on exposures, plans
that keep every requirement holding (rule 3 extended, rule 4 replaced), reading
the past with `as_of` on `GET /exposures`, `/summary` and `/deployments/{id}`,
and import of a stage-2 export.

## Build and start (one command, from this folder)

```sh
docker build -t exposure-stage-3 . && docker run -d --name exposure-stage-3 -e PORT=8080 -p 8080:8080 exposure-stage-3
```

Health check (answers `200 {"status":"ok"}` once ready, about 1–4 s after start):

```sh
curl -fsS http://localhost:8080/health
```

Dashboard: open `http://localhost:8080/dashboard` in a browser (no token needed
to load the page; enter the ops token and choose Open). The page is one
self-contained HTML file served by the service and loads nothing from any other host.

Any port works: `-e PORT=9123 -p 9123:9123`. The service reads only `PORT`
(default `8080`) and `DATA_DIR` (default `/data`).

## State and restarts

State lives in the container filesystem under `$DATA_DIR`
(`snapshot.json` + `journal.log`). Every state change and stored idempotent
response is on disk before any response that reflects it is sent (one fsync
covers every write queued while the previous one ran), so it survives
`docker kill -s KILL exposure-stage-3 && docker start exposure-stage-3`.
`docker rm` discards it; `POST /_test/reset` replaces it.

`POST /_test/import` takes a stage-3 export (`"version": 3`, history and the
`as_of` floor included), a document exported by the stage-2 service
(`"version": 2`: releases require nothing, stored responses replay with their
stage-2 bytes) or by the stage-1 service (`"version": 1`, every package becomes
`plain`). After a stage-2 or stage-1 import, `as_of` starts at that document's
highest day (the floor); a stage-3 round trip keeps the floor; a reset sets it to 0.

## Stop and remove

```sh
docker rm -f exposure-stage-3
```

## Builder's own checks (not the shipped tests)

Written from `ledger.md` and `contract.md`; they need only Python 3 on the host
(`dashboard_probe.mjs` needs Node 22+ and a local Chrome/Edge).

```sh
python checks/check_versions.py                              # S2-04..S2-10: contract section V reference cases, chains, invalid texts
python checks/check_api.py --base http://localhost:8080      # contract probes (stage-1 routes with stage-3 shapes), plan rules fuzz
python checks/check_stage2.py --base http://localhost:8080   # S2-01..S2-29 over HTTP (stage-3 shapes): ecosystems, versions, slots, yanks, freezes, export round trip, dashboard page
python checks/check_stage3.py --base http://localhost:8080   # S3-03..S3-19, S3-22 over HTTP: requires, via, spec example plan, as_of errors/order, per-day as_of snapshots, export round trip
python checks/plan3_fuzz.py --seeds 300                      # S3-09..S3-11: R3''/R4'' by brute force on small fleets with requirements; the planner's walk vs a plain reading of the starting policy
python checks/quarter_sim3.py --seeds 20 --naive             # S3-12: our loss vs the stage-3 starting policy (plain reading) on seeded quarters with requirements
python checks/plan3_timing.py --requires 0.5 --carry         # S3-13 in process: 180 full-volume plans with requirements, carried out
python checks/asof_burst.py --base http://localhost:8080 --days 179   # S3-19: 50 concurrent as_of reads at full volume with 179 days of history; export/import with history
python checks/import_mutations.py s3-export.json              # S3-22: edited stage-3 documents (scans, closed exposures) with a recomputed checksum are refused
python checks/stage2_import.py --s2 http://localhost:8082 --s3 http://localhost:8080      # S3-20: stage-2-pass service on 8082, see below
python checks/plan_fuzz.py --seeds 60 --days 30              # S2-15..S2-17, S2-20, S2-22: R3'/R4' on random mixed-ecosystem fleets without requirements (in-process)
python checks/quarter_sim.py --seeds 6                       # S2-18: our loss <= the stage-2 starting policy (no requirements)
python checks/journal_replay.py                              # S1-06/S1-14/S1-15 in-process: restart and import replay every stored response byte-identical
python checks/plan_atomicity.py                              # plans stay atomic against concurrent scans, changes, yanks and freezes (starts its own server)
python checks/durability.py --base http://localhost:8080 --container exposure-stage-3   # S1-06/S3-19: kill -9 + start, with yanks, freezes, requirements in flight; as_of answers survive a second kill
python checks/stage1_import.py --s1 http://localhost:8081 --s2 http://localhost:8080      # S2-24/S3-21: stage-1-pass service on 8081, see below
node checks/dashboard_probe.mjs --base http://localhost:8080 --chrome "<chrome.exe>" --out shots   # S2-25..S2-30 in headless Chrome + screenshots
python checks/load.py --base http://localhost:8080           # S1-05: full volume, 50 in flight, every request < 1 s
python checks/read_burst.py --base http://localhost:8080     # S1-05 worst case: 54,000 open exposures, 50 concurrent GETs + mixed bursts
python checks/exposures_burst_mp.py                          # S1-05 exact burst: 500 x GET /exposures?limit=500, 50 in flight, 50 client processes (after read_burst.py setup)
python checks/plans_export_timing.py --base http://localhost:8080 --requires 0.5   # S1-05a/b, S3-13: 180 daily mixed-ecosystem plans at slots 1000 with 50 burst processes, 3 cold exports, then 3 imports of the last export (< 4 s each, byte-identical re-export)
python checks/fullvolume_state.py --out fv.json --idem       # a full-volume export document built in process (--stage1 <stage-1 app dir>: the stage-1-pass shape)
python checks/import_profile.py --load fv.json [--profile]  # in-process import timing of a document (fast reading, JSON reading with --slow)
python checks/import_timing.py --base http://localhost:8080 --file fv.json   # client-side POST /_test/import timings + byte-identical round trip
python checks/import_equivalence.py fv.json [...]            # fast and JSON import readings give the same state; altered documents refused
```

The service checks reset it. S3-20 and S3-21 against the real stage-2 and stage-1 services, from the repository root:

```sh
mkdir -p /tmp/s2pass && git archive stage-2-pass stage-2 | tar -x -C /tmp/s2pass
docker build -t exposure-stage-2-pass /tmp/s2pass/stage-2 && docker run -d --name s2pass -p 8082:8080 exposure-stage-2-pass
python stage-3/checks/stage2_import.py --s2 http://localhost:8082 --s3 http://localhost:8080
docker rm -f s2pass
mkdir -p /tmp/s1pass && git archive stage-1-pass stage-1 | tar -x -C /tmp/s1pass
docker build -t exposure-stage-1-pass /tmp/s1pass/stage-1 && docker run -d --name s1pass -p 8081:8080 exposure-stage-1-pass
python stage-3/checks/stage1_import.py --s1 http://localhost:8081 --s2 http://localhost:8080
docker rm -f s1pass
```

For S1-05a/b timings as the ledger measures them (server limited to 2 CPUs,
client in the server's network namespace, one process per burst connection):

```sh
docker run -d --name exp-timing --cpus 2 --memory 3g exposure-stage-3
docker run --rm --network container:exp-timing -v "$PWD/checks:/c:ro" python:3.12-slim \
    python /c/plans_export_timing.py --base http://127.0.0.1:8080 --burst 50 --requires 0.5
docker rm -f exp-timing
```

To keep Docker port forwarding out of the timings, run a client inside the
server's network namespace:

```sh
docker run --rm --network container:exposure-stage-3 -v "$PWD/checks:/c:ro" python:3.12-slim \
    python /c/read_burst.py --base http://127.0.0.1:8080
```

Python clients that run 50 threads in one process time their own JSON parsing
(about 95 KB per 500-item page) and any per-request `urllib.request.build_opener()`
(which builds an SSL context and loads the CA bundle, ~40 ms of client CPU each on
3.12) into every concurrent request. `read_burst.py --client urllib` shows that
effect, while `exposures_burst_mp.py` measures with 50 separate client processes.

## Layout

- `app/server.py` — asyncio HTTP/1.1 (keep-alive, `Expect: 100-continue`), routing, check order, idempotency, group commit, logs (one JSON line per request on stdout, no tokens or bodies), `/dashboard`
- `app/core.py` — validation, state, operations (incl. yanks, freezes, requirements), `via`, history and `as_of` reads, incremental risk summary, export/import (stage-3, stage-2 and stage-1 documents)
- `app/planner.py` — plans: rule 3 with requirements, rule 4 by sets of upgrades (the stage-3 starting policy)
- `app/versions.py` — per-ecosystem version syntax and ordering keys
- `app/store.py` — snapshot + journal persistence (group commit)
- `app/dashboard.html` — the self-contained dashboard page
- `checks/` — builder's own checks (excluded from the image)
