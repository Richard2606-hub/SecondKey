"""S1-05 own check, worst case for reads: every deployment runs 30 packages that
each have 6 advisories covering every version (300 x 30 x 6 = 54,000 open
exposures), then bursts of 50 concurrent requests on fresh connections.

  python checks/read_burst.py --base http://127.0.0.1:8080 [--rounds 3] [--no-setup]

Run it from a client container sharing the server's network namespace to keep
port forwarding out of the timing:
  docker run --rm --network container:<server> -v <stage-1>/checks:/c python:3.12-slim \
      python /c/read_burst.py --base http://127.0.0.1:8080
"""
import argparse
import http.client
import json
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

BASE = None


def req(method, path, body=None, token=None, key=None):
    u = urllib.parse.urlparse(BASE)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=30)
    h = {}
    if token:
        h["Authorization"] = "Bearer " + token
    if key:
        h["Idempotency-Key"] = key
    data = json.dumps(body).encode() if body is not None else None
    t0 = time.perf_counter()
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    txt = r.read()
    dt = time.perf_counter() - t0
    c.close()
    return r.status, txt, dt


def setup(pool):
    teams = [{"team_id": f"T{i:02d}", "token": f"tok-T{i}"} for i in range(20)]
    deps = [{"deployment_id": f"D{i:03d}", "team_id": f"T{i % 20:02d}", "criticality": 1 + i % 5,
             "windows": [i % 7, (i + 3) % 7]} for i in range(300)]
    fx = {"teams": teams, "deployments": deps, "feed_token": "F", "scanner_token": "S", "ops_token": "O"}
    assert req("POST", "/_test/reset", fx)[0] == 204
    pkgs = [f"pkg{i:03d}" for i in range(100)]
    rel = [(p, f"1.{j}.0") for p in pkgs for j in range(30)]
    list(pool.map(lambda pv: req("POST", "/releases", {"package": pv[0], "version": pv[1], "day": 0}, "F",
                                 f"r-{pv[0]}-{pv[1]}"), rel))
    advs = [{"advisory_id": f"A{i:03d}", "package": pkgs[i % 100],
             "ranges": [{"introduced": None, "fixed": None}], "severity": (i * 7) % 101,
             "likelihood": 5, "day": 0} for i in range(600)]
    list(pool.map(lambda a: req("POST", "/advisories", a, "F", "a-" + a["advisory_id"]), advs))

    def scan(i):
        ps = [{"package": pkgs[(i + j) % 100], "version": f"1.{(i + j) % 30}.0"} for j in range(30)]
        return req("POST", f"/deployments/D{i:03d}/scans", {"day": 0, "packages": ps}, "S", f"s-{i}")
    list(pool.map(scan, range(300)))
    s, txt, _ = req("GET", "/summary", token="O")
    print("summary", txt.decode(), flush=True)


def main():
    global BASE
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--no-setup", action="store_true")
    a = ap.parse_args()
    BASE = a.base
    pool = ThreadPoolExecutor(50)
    if not a.no_setup:
        setup(pool)
    paths = ["/summary", "/exposures?limit=500", "/deployments/D{:03d}"]
    worst = 0.0
    for rnd in range(a.rounds):
        def read(i):
            p = paths[i % 3].format(i % 300)
            if i % 7 == 0:
                p = f"/exposures?limit=500&after=D{i % 300:03d}/A000"
            s, txt, dt = req("GET", p, token="O")
            assert s == 200, (p, s)
            return dt, p
        res = list(pool.map(read, range(500)))
        ts = sorted(r[0] for r in res)
        worst = max(worst, ts[-1])
        print(f"round {rnd}: 500 GETs / 50 in flight: p50 {ts[250] * 1000:.0f} ms  p99 {ts[494] * 1000:.0f} ms  "
              f"max {ts[-1] * 1000:.0f} ms ({max(res)[1]})", flush=True)
        # mixed burst: writes invalidate caches between reads
        def mixed(i):
            if i % 10 == 0:
                ps = [{"package": f"pkg{(i + j) % 100:03d}", "version": f"1.{(i + j + rnd + 1) % 30}.0"}
                      for j in range(30)]
                s, txt, dt = req("POST", f"/deployments/D{i % 300:03d}/scans", {"day": rnd + 1, "packages": ps},
                                 "S", f"m-{rnd}-{i}")
                return dt, "scan"
            if i == 5:
                s, txt, dt = req("POST", "/plans", {"day": rnd + 1, "slots": 100}, "O", f"p-{rnd}")
                return dt, "plan"
            return read(i)
        res = list(pool.map(mixed, range(500)))
        ts = sorted(r[0] for r in res)
        worst = max(worst, ts[-1])
        print(f"round {rnd} mixed: p50 {ts[250] * 1000:.0f} ms  p99 {ts[494] * 1000:.0f} ms  "
              f"max {ts[-1] * 1000:.0f} ms ({max(res)[1]})", flush=True)
    print("PASS" if worst < 1.0 else f"FAIL worst {worst:.3f}s")
    sys.exit(0 if worst < 1.0 else 1)


if __name__ == "__main__":
    main()
