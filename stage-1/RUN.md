# Exposure — stage 1: build and run

Python 3.12 standard library only (an asyncio HTTP/1.1 server, an fsync'd
snapshot and a group-committed journal). No packages are installed; the image needs no network at run time.

## Build and start (one command, from this folder)

```sh
docker build -t exposure-stage-1 . && docker run -d --name exposure-stage-1 -e PORT=8080 -p 8080:8080 exposure-stage-1
```

Health check (answers `200 {"status":"ok"}` once ready, about 1–4 s after start):

```sh
curl -fsS http://localhost:8080/health
```

Any port works: `-e PORT=9123 -p 9123:9123`. The service reads only `PORT`
(default `8080`) and `DATA_DIR` (default `/data`).

## State and restarts

State lives in the container filesystem under `$DATA_DIR`
(`snapshot.json` + `journal.log`). Every state change and stored idempotent
response is on disk before any response that reflects it is sent (one fsync
covers every write queued while the previous one ran), so it survives
`docker kill -s KILL exposure-stage-1 && docker start exposure-stage-1`.
`docker rm` discards it; `POST /_test/reset` replaces it.

## Stop and remove

```sh
docker rm -f exposure-stage-1
```

## Builder's own checks (not the shipped tests)

Written from `ledger.md` and `contract.md`; they need only Python 3 on the host.

```sh
python checks/check_api.py --base http://localhost:8080      # contract probes, plan rules R3/R4 fuzz
python checks/quarter_sim.py --seeds 6                       # S1-39: our loss <= starting policy (add --full for full volume); also checks plans == a plain reference evaluation and export text == canon(state)
python checks/journal_replay.py                              # S1-06/S1-14/S1-15 in-process: restart and import replay every stored response byte-identical; bad imports refused
python checks/load.py --base http://localhost:8080           # S1-05: full volume, 50 in flight, every request < 1 s
python checks/read_burst.py --base http://localhost:8080     # S1-05 worst case: 54,000 open exposures, 50 concurrent GETs + mixed bursts
python checks/durability.py --base http://localhost:8080 --container exposure-stage-1   # S1-06: kill -9 + start
python checks/exposures_burst_mp.py                          # S1-05 exact burst: 500 x GET /exposures?limit=500, 50 in flight, 50 client processes (after read_burst.py setup)
python checks/plans_export_timing.py --base http://localhost:8080   # S1-05a/b: 180 daily plans at slots 1000 with 50 burst processes, then 3 cold exports
```

For S1-05a/b timings as the ledger measures them (server limited to 2 CPUs,
client in the server's network namespace, one process per burst connection):

```sh
docker run -d --name exp-timing --cpus 2 --memory 3g exposure-stage-1
docker run --rm --network container:exp-timing -v "$PWD/checks:/c:ro" python:3.12-slim \
    python /c/plans_export_timing.py --base http://127.0.0.1:8080 --burst 50
docker rm -f exp-timing
```

`load.py`, `read_burst.py` and `durability.py` reset the service. To keep Docker
port forwarding out of the timings, run a client inside the server's network
namespace:

```sh
docker run --rm --network container:exposure-stage-1 -v "$PWD/checks:/c:ro" python:3.12-slim \
    python /c/read_burst.py --base http://127.0.0.1:8080
```

Python clients that run 50 threads in one process time their own JSON parsing
(about 95 KB per 500-item page) and any per-request `urllib.request.build_opener()`
(which builds an SSL context and loads the CA bundle, ~40 ms of client CPU each on
3.12) into every concurrent request. `read_burst.py --client urllib` shows that
effect, while `exposures_burst_mp.py` measures with 50 separate client processes.

## Layout

- `app/server.py` — asyncio HTTP/1.1 (keep-alive, `Expect: 100-continue`), routing, check order, idempotency, group commit, logs (one JSON line per request on stdout, no tokens or bodies)
- `app/core.py` — validation, state, operations, plans, incremental risk summary, export/import
- `app/store.py` — snapshot + journal persistence (group commit)
- `checks/` — builder's own checks (excluded from the image)
