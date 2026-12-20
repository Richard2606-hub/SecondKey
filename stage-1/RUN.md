# Exposure — stage 1: build and run

Python 3.12 standard library only (`http.server` + an fsync'd snapshot and
journal). No packages are installed; the image needs no network at run time.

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
response is fsync'd before its response is sent, so it survives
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
python checks/quarter_sim.py --seeds 6                       # S1-39: our loss <= starting policy (add --full for full volume)
python checks/load.py --base http://localhost:8080           # S1-05: full volume, 50 in flight, every request < 1 s
python checks/durability.py --base http://localhost:8080 --container exposure-stage-1   # S1-06: kill -9 + start
```

`load.py` and `durability.py` reset the service.

## Layout

- `app/server.py` — HTTP routing, check order, idempotency, logs (one JSON line per request on stdout, no tokens or bodies)
- `app/core.py` — validation, state, operations, plans, export/import
- `app/store.py` — snapshot + journal persistence
- `checks/` — builder's own checks (excluded from the image)
