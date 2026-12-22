"""S1-05 own check: full stage-1 volume over HTTP, then bursts of 50 concurrent requests.

  python checks/load.py --base http://127.0.0.1:9123

Volume: 20 teams, 300 deployments, 100 packages, 3,000 releases, 600 advisories,
30 packages per deployment, days up to 180. Reports the slowest request per kind
and exits non-zero if any request exceeds 1 s (10 s for reset).
"""
import argparse
import http.client
import json
import random
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

BASE = None
LOCAL = threading.local()
STATS = {}
SLOCK = threading.Lock()


def conn():
    c = getattr(LOCAL, "c", None)
    if c is None:
        u = urllib.parse.urlparse(BASE)
        c = http.client.HTTPConnection(u.hostname, u.port, timeout=30)
        LOCAL.c = c
    return c


def req(kind, method, path, body=None, token=None, key=None):
    h = {}
    if token:
        h["Authorization"] = "Bearer " + token
    if key:
        h["Idempotency-Key"] = key
    data = json.dumps(body).encode() if body is not None else None
    if data:
        h["Content-Type"] = "application/json"
    for attempt in range(2):
        c = conn()
        t0 = time.perf_counter()
        try:
            c.request(method, path, body=data, headers=h)
            r = c.getresponse()
            txt = r.read()
        except (http.client.HTTPException, OSError):
            LOCAL.c = None
            if attempt:
                raise
            continue
        dt = time.perf_counter() - t0
        with SLOCK:
            n, mx, tot = STATS.get(kind, (0, 0.0, 0.0))
            STATS[kind] = (n + 1, max(mx, dt), tot + dt)
        return r.status, (json.loads(txt) if txt else None)


KEY = [0]
KL = threading.Lock()


def key():
    with KL:
        KEY[0] += 1
        return f"load-{KEY[0]}"


def vs(t):
    return "%d.%d.%d" % t


def main():
    global BASE
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--days", type=int, default=180)
    a = ap.parse_args()
    BASE = a.base
    rnd = random.Random(7)
    teams = [{"team_id": f"team-{i:02d}", "token": f"tok-team-{i}"} for i in range(20)]
    deps = [{"deployment_id": f"dep-{i:03d}", "team_id": teams[i % 20]["team_id"], "criticality": rnd.randint(1, 5),
             "windows": sorted(rnd.sample(range(7), rnd.randint(1, 3)))} for i in range(300)]
    fx = {"teams": teams, "deployments": deps, "feed_token": "F", "scanner_token": "S", "ops_token": "O"}
    s, _ = req("reset", "POST", "/_test/reset", fx)
    assert s == 204
    pkgs = [f"pkg-{i:03d}" for i in range(100)]
    versions = {}
    for p in pkgs:
        st = set()
        while len(st) < 30:
            st.add((rnd.randint(0, 4), rnd.randint(0, 20), rnd.randint(0, 9)))
        versions[p] = sorted(st)
    pool = ThreadPoolExecutor(50)
    t0 = time.time()
    rel = [(p, v) for p in pkgs for v in versions[p]]
    list(pool.map(lambda pv: req("release", "POST", "/releases", {"package": pv[0], "version": vs(pv[1]), "day": 0},
                                 "F", key()), rel))
    advs = []
    for i in range(600):
        p = rnd.choice(pkgs)
        rs = []
        for _ in range(rnd.randint(1, 3)):
            x, y = sorted(rnd.sample(versions[p], 2))
            rs.append({"introduced": vs(x), "fixed": vs(y)})
        advs.append({"advisory_id": f"ADV-{i:04d}", "package": p, "ranges": rs, "severity": rnd.randint(0, 100),
                     "likelihood": rnd.randint(0, 1000), "day": 0})
    list(pool.map(lambda b: req("advisory", "POST", "/advisories", b, "F", key()), advs))
    running = {}
    for d in deps:
        running[d["deployment_id"]] = {p: rnd.choice(versions[p][:15]) for p in rnd.sample(pkgs, 30)}

    def scan(did, day):
        pk = running[did]
        return req("scan", "POST", f"/deployments/{did}/scans",
                   {"day": day, "packages": [{"package": p, "version": vs(v)} for p, v in pk.items()]}, "S", key())
    list(pool.map(lambda d: scan(d["deployment_id"], 0), deps))
    print(f"setup {time.time() - t0:.1f}s", flush=True)
    s, summ = req("summary", "GET", "/summary", token="O")
    print("summary at setup", summ, flush=True)

    # 180 days: each day a burst of 50 concurrent mixed requests, including the day's plan
    for day in range(1, a.days + 1):
        jobs = []
        jobs.append(lambda day=day: req("plan", "POST", "/plans", {"day": day, "slots": 40}, "O", key()))
        for _ in range(10):
            did = rnd.choice(deps)["deployment_id"]
            p = rnd.choice(list(running[did]))
            running[did][p] = rnd.choice(versions[p])
            jobs.append(lambda did=did, day=day: scan(did, day))
        for _ in range(12):
            jobs.append(lambda: req("summary", "GET", "/summary", token="O"))
        for _ in range(12):
            after = rnd.choice(deps)["deployment_id"] + "/ADV-0000"
            jobs.append(lambda after=after: req("exposures", "GET", f"/exposures?limit=500&after={after}", token="O"))
        for _ in range(8):
            t = rnd.choice(teams)
            jobs.append(lambda t=t: req("exposures_team", "GET", "/exposures?limit=500", token=t["token"]))
        for _ in range(4):
            d = rnd.choice(deps)
            jobs.append(lambda d=d: req("deployment", "GET", f"/deployments/{d['deployment_id']}", token="O"))
        if day % 15 == 0:
            aid = f"ADV-{rnd.randrange(600):04d}"
            jobs.append(lambda aid=aid, day=day: req("exploited", "POST", f"/advisories/{aid}/exploited",
                                                     {"day": day}, "F", key()))
        jobs = jobs[:50]
        res = list(pool.map(lambda f: f(), jobs))
        if day % 30 == 0:
            print(f"day {day} plan {res[0][0]} ups {len(res[0][1]['plan']['upgrades']) if res[0][0] == 201 else '-'}",
                  flush=True)
    s, summ = req("summary", "GET", "/summary", token="O")
    print("summary at end", summ)
    s, doc = req("export", "GET", "/_test/export")
    print("export bytes", len(json.dumps(doc)))
    s, _ = req("import", "POST", "/_test/import", doc)
    assert s == 204, s
    bad = []
    for kindname, (n, mx, tot) in sorted(STATS.items()):
        lim = 10.0 if kindname in ("reset", "import") else 1.0
        flag = "OK" if mx < lim else "OVER"
        if mx >= lim:
            bad.append(kindname)
        print(f"{kindname:15s} n={n:6d} max={mx * 1000:8.1f}ms avg={tot / n * 1000:7.1f}ms {flag}")
    print("PASS" if not bad else f"FAIL {bad}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
