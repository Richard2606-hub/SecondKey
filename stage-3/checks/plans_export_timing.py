"""S1-05a / S1-05b own check: 180 daily plans at slots 1000 and cold exports, full volume.

  python checks/plans_export_timing.py --base http://127.0.0.1:8080 [--burst 50] [--repeat 1]

Setup (not timed): reset with 20 teams and 300 deployments open every weekday
(so every deployment is in window every day: the heaviest plan), 100 packages
x 30 releases, 600 advisories, then 300 scans of 30 packages at 1.0.0
(54,000 open exposures).

Timed, from a client that is not the bottleneck:
- 180 consecutive POST /plans {"day": d, "slots": 1000}, d = 0..179, sent one
  after another on one pre-opened connection; each is timed from send to the
  last body byte, and the JSON is parsed after the timer stops.
- While the plans run, --burst separate worker processes (one connection each,
  opened before the timer) send a mix of GET /exposures?limit=500, GET /summary,
  GET /deployments/{id}, POST /releases and POST /deployments/{id}/scans at the
  current day, each followed by a 0-20 ms pause.
- Then three GET /_test/export, each preceded by a write so none is served
  from the export cache.
- Then the last export is imported back three times (POST /_test/import, the
  step of stage-2 FAIL 1), each followed by a GET /_test/export that must give
  the same bytes.
Stage 3 (S3-13): --requires P gives each release, with probability P, 1-3
requirements on other packages of its ecosystem (half "below a later
version", which holds at 1.0.0, half "from version k on", which a 1.0.0
deployment breaks, so many upgrades need a set), seeded.
Packages are spread over the four ecosystems (package i in ecosystem i mod 4;
--plain for the stage-1 shape). Prints per-kind max and the client's CPU
share; exits 1 if any request in the timed phases takes 1 s or more, or an
import takes --import-limit seconds or more (S1-05 allows 10 s; the FAIL 1
target is 4 s, the default).
"""
import argparse
import http.client
import json
import multiprocessing as mp
import os
import random
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

LIMIT = 1.0
ECOS = ["plain", "wren", "heron", "crane"]
REQUIRES = [0.0]


def requires_for(rnd, p, m):
    if rnd.random() >= REQUIRES[0]:
        return None
    out = []
    for q in rnd.sample([x for x in range(100) if x % 4 == p % 4 and x != p], rnd.randint(1, 3)):
        if rnd.random() < .5:
            rng = {"introduced": None, "fixed": pk(q, rnd.randint(m // 2 + 1, 29))["version"]}
        else:
            rng = {"introduced": pk(q, rnd.randint(0, m))["version"], "fixed": None}
        out.append({"package": f"p{q:03d}", "range": rng})
    return out


def pk(i, m, body=None):
    """Package i's m-th version, with its ecosystem field (none when plain)."""
    e = ECOS[i % 4]
    d = dict(body or {}, package=f"p{i:03d}", version=f"1.{m}" if e == "heron" else f"1.{m}.0")
    if e != "plain":
        d["ecosystem"] = e
    return d


def connect(base):
    u = urllib.parse.urlparse(base)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=60)
    c.connect()
    return c


def send(c, method, path, body=None, token=None, key=None):
    h = {}
    if token:
        h["Authorization"] = "Bearer " + token
    if key:
        h["Idempotency-Key"] = key
    data = json.dumps(body).encode() if body is not None else None
    if data is not None:
        h["Content-Type"] = "application/json"
    t0 = time.perf_counter()
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    raw = r.read()
    dt = time.perf_counter() - t0
    return r.status, raw, dt


def setup(base, run):
    fx = {"teams": [{"team_id": f"T{i:02d}", "token": f"tok-T{i:02d}"} for i in range(20)],
          "deployments": [{"deployment_id": f"D{i:03d}", "team_id": f"T{i % 20:02d}", "criticality": i % 5 + 1,
                           "windows": list(range(7))} for i in range(300)],
          "feed_token": "F", "scanner_token": "S", "ops_token": "O"}
    c = connect(base)
    st, raw, _ = send(c, "POST", "/_test/reset", fx)
    assert st == 204, (st, raw[:200])
    jobs = []
    rnd = random.Random(7)
    for p in range(100):
        for m in range(30):
            body = pk(p, m, {"day": 0})
            r = requires_for(rnd, p, m)
            if r:
                body["requires"] = r
            jobs.append(("POST", "/releases", body, "F", f"{run}-r{p}-{m}", 201))
    adv = []
    for i in range(600):
        a = pk(i % 100, 0, {"advisory_id": f"A{i:03d}", "severity": i % 101, "likelihood": 120, "day": 0})
        a["ranges"] = [{"introduced": a["version"], "fixed": pk(i % 100, 1 + i % 29)["version"]}]
        del a["version"]
        adv.append(("POST", "/advisories", a, "F", f"{run}-a{i}", 201))
    scans = []
    for i in range(300):
        scans.append(("POST", f"/deployments/D{i:03d}/scans",
                      {"day": 0, "packages": [pk((i + j) % 100, 0) for j in range(30)]},
                      "S", f"{run}-s{i}", 200))
    import threading
    local = threading.local()

    def do(job):
        m, p, b, t, k, want = job
        cc = getattr(local, "c", None)
        if cc is None:
            cc = local.c = connect(base)
        st, raw, _ = send(cc, m, p, b, t, k)
        assert st == want, (p, st, raw[:200])

    with ThreadPoolExecutor(16) as ex:
        for batch in (jobs, adv, scans):
            list(ex.map(do, batch))
    st, raw, _ = send(c, "GET", "/summary", token="O")
    s = json.loads(raw)
    assert s["open_exposures"] == 54000, s
    c.close()


def burst_worker(base, run, wid, day, stop, out):
    rnd = random.Random(wid)
    c = connect(base)
    worst = {}
    n = 0
    while not stop.is_set():
        d = day.value
        kind = rnd.choice(("exposures", "exposures", "summary", "deployment", "release", "scan"))
        if kind == "exposures":
            dep = rnd.randrange(300)
            args = ("GET", f"/exposures?limit=500&after=D{dep:03d}/A000", None, "O")
        elif kind == "summary":
            args = ("GET", "/summary", None, "O")
        elif kind == "deployment":
            dep = rnd.randrange(300)
            args = ("GET", f"/deployments/D{dep:03d}", None, f"tok-T{dep % 20:02d}")
        elif kind == "release":
            n += 1
            args = ("POST", "/releases", {"package": f"w{wid}", "version": f"{n}.0.0", "day": d}, "F")
        else:
            dep = rnd.randrange(300)
            args = ("POST", f"/deployments/D{dep:03d}/scans",
                    {"day": d, "packages": [pk((dep + j) % 100, 0) for j in range(30)]},
                    "S")
        key = f"{run}-w{wid}-{n}-{rnd.random()}" if args[0] == "POST" else None
        st, raw, dt = send(c, args[0], args[1], args[2], args[3], key)
        if st >= 500:
            out.put(("error", kind, st))
        worst[kind] = max(worst.get(kind, 0.0), dt)
        time.sleep(rnd.random() * 0.02)
    out.put(("worst", worst, os.times()))
    c.close()


def one_run(base, run, nburst, import_limit):
    setup(base, run)
    c = connect(base)
    ctx = mp.get_context("fork") if hasattr(os, "fork") else mp.get_context("spawn")
    day = ctx.Value("i", 0)
    stop = ctx.Event()
    out = ctx.Queue()
    procs = [ctx.Process(target=burst_worker, args=(base, run, w, day, stop, out)) for w in range(nburst)]
    for p in procs:
        p.start()
    time.sleep(1.0)  # workers connected and running
    cpu0, w0 = os.times(), time.perf_counter()
    plans = []
    for d in range(180):
        day.value = d
        st, raw, dt = send(c, "POST", "/plans", {"day": d, "slots": 1000}, "O", f"{run}-plan{d}")
        plans.append(dt)
        assert st == 201, (d, st, raw[:200])
        n = len(json.loads(raw)["plan"]["upgrades"])
    plan_wall = time.perf_counter() - w0
    cpu1 = os.times()
    stop.set()
    worst, errors, wcpu = {}, [], 0.0
    for _ in procs:
        while True:
            msg = out.get()
            if msg[0] == "error":
                errors.append(msg)
                continue
            for k, v in msg[1].items():
                worst[k] = max(worst.get(k, 0.0), v)
            wcpu += msg[2].user + msg[2].system
            break
    for p in procs:
        p.join()
    exports = []
    for i in range(3):
        send(c, "POST", "/releases", {"package": "zz-export", "version": f"{i}.0.0", "day": 179}, "F", f"{run}-x{i}")
        st, raw, dt = send(c, "GET", "/_test/export")
        assert st == 200
        exports.append((dt, len(raw)))
    doc = json.loads(raw)
    assert doc["format"] == "exposure-state"
    imports = []
    for i in range(3):
        t0 = time.perf_counter()
        c.request("POST", "/_test/import", body=raw, headers={"Content-Type": "application/json"})
        r = c.getresponse()
        r.read()
        imports.append(time.perf_counter() - t0)
        assert r.status == 204, r.status
        st, back, _ = send(c, "GET", "/_test/export")
        assert st == 200 and back == raw, "import of the export did not round-trip"
    c.close()
    main_cpu = (cpu1.user + cpu1.system) - (cpu0.user + cpu0.system)
    srt = sorted(plans)
    res = {
        "run": run, "requires": REQUIRES[0], "plans": 180, "upgrades_last_plan": n,
        "plan_max_s": round(srt[-1], 4), "plan_p50_s": round(srt[90], 4), "plan_p95_s": round(srt[170], 4),
        "slowest_plan_days": sorted(range(180), key=lambda i: -plans[i])[:5],
        "burst_workers": nburst, "burst_max_s": {k: round(v, 4) for k, v in sorted(worst.items())},
        "burst_errors": errors[:5],
        "exports_s": [round(e[0], 4) for e in exports], "export_bytes": exports[-1][1],
        "imports_s": [round(x, 4) for x in imports], "import_limit_s": import_limit,
        "plan_phase_wall_s": round(plan_wall, 2),
        "client_cpu_plan_loop_pct": round(100 * main_cpu / plan_wall, 1),
        "client_cpu_burst_workers_pct_of_one_core": round(100 * wcpu / plan_wall, 1),
    }
    over = [x for x in plans if x >= LIMIT] + [e[0] for e in exports if e[0] >= LIMIT] + \
        [v for v in worst.values() if v >= LIMIT] + [x for x in imports if x >= import_limit]
    res["result"] = "PASS" if not over and not errors else "FAIL"
    print(json.dumps(res), flush=True)
    return res["result"] == "PASS"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--burst", type=int, default=50)
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--run-tag", default="t")
    ap.add_argument("--import-limit", type=float, default=4.0)
    ap.add_argument("--plain", action="store_true", help="every package plain (the stage-1 shape)")
    ap.add_argument("--requires", type=float, default=0.0, help="share of releases with requirements (stage 3)")
    a = ap.parse_args()
    REQUIRES[0] = a.requires
    if a.plain:
        ECOS[:] = ["plain"] * 4
    ok = True
    for i in range(a.repeat):
        ok &= one_run(a.base, f"{a.run_tag}{i}", a.burst, a.import_limit)
    print("PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
