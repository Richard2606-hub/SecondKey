"""S3-19 own check: as_of reads at full volume, 50 in flight; export and import with history.

  python checks/asof_burst.py --base http://127.0.0.1:8080 [--days 120] [--seconds 20] [--burst 50] [--requires 0.5]

Setup (not timed): the full-volume world of plans_export_timing.py (300
deployments, 100 packages x 30 releases with --requires requirements, 600
advisories, 54,000 open exposures), then a history of --days days: each day
40 deployments are rescanned with a few packages moved to other versions
(exposures close and reopen), 3 advisories are published, an advisory is
flagged exploited every 5th day, a deployment's criticality or windows change,
and a plan at slots 1000 is made (not carried out).

Timed: --burst client processes, each with its own connection opened before
the timer, send for --seconds a random mix of GET /exposures?as_of=d&limit=500
(with a random after), GET /exposures?as_of=d&deployment_id=..,
GET /exposures?as_of=d as a team, GET /summary?as_of=d and
GET /deployments/{id}?as_of=d, d uniform over 0..highest. Each is timed from
send to the last body byte. Then three GET /_test/export (each after a write)
and three POST /_test/import of the last export, each followed by an export
that must give the same bytes, and a sample of as_of answers compared before
and after. Exit 1 if any read or export takes 1 s or more, or an import 10 s.
"""
import argparse
import json
import multiprocessing as mp
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import plans_export_timing as P  # noqa: E402


def history(base, days, run):
    rnd = random.Random(11)
    c = P.connect(base)
    n = 0
    for d in range(1, days + 1):
        for i in rnd.sample(range(300), 40):
            pk = [P.pk((i + j) % 100, rnd.randrange(30) if rnd.random() < .15 else 0) for j in range(30)]
            st, raw, _ = P.send(c, "POST", f"/deployments/D{i:03d}/scans", {"day": d, "packages": pk}, "S", f"{run}-h{d}-{i}")
            assert st == 200, (st, raw[:200])
        for k in range(3):
            n += 1
            p = rnd.randrange(100)
            a = P.pk(p, 0, {"advisory_id": f"H{n:04d}", "severity": rnd.randrange(101), "likelihood": 5, "day": d})
            lo = rnd.randrange(25)
            a["ranges"] = [{"introduced": P.pk(p, lo)["version"], "fixed": P.pk(p, lo + 1 + rnd.randrange(4))["version"]}]
            del a["version"]
            st, raw, _ = P.send(c, "POST", "/advisories", a, "F", f"{run}-ha{n}")
            assert st == 201, (st, raw[:200])
        if d % 5 == 0:
            P.send(c, "POST", f"/advisories/H{rnd.randrange(1, n + 1):04d}/exploited", {"day": d}, "F", f"{run}-x{d}")
        i = rnd.randrange(300)
        ch = {"day": d, "criticality": rnd.randint(1, 5)} if d % 2 else {"day": d, "windows": sorted(rnd.sample(range(7), 3))}
        st, raw, _ = P.send(c, "POST", f"/deployments/D{i:03d}/changes", ch, "O", f"{run}-c{d}")
        assert st == 200, (st, raw[:200])
        st, raw, _ = P.send(c, "POST", "/plans", {"day": d, "slots": 1000}, "O", f"{run}-p{d}")
        assert st == 201, (st, raw[:200])
    c.close()


def worker(base, wid, hi, seconds, out):
    rnd = random.Random(wid)
    c = P.connect(base)
    worst, n = {}, 0
    t_end = time.perf_counter() + seconds
    while time.perf_counter() < t_end:
        d = rnd.randint(0, hi)
        kind = rnd.choice(("exposures", "exposures", "exposures_dep", "exposures_team", "summary", "deployment"))
        dep = rnd.randrange(300)
        if kind == "exposures":
            path, tok = f"/exposures?as_of={d}&limit=500" + (f"&after=D{dep:03d}/A000" if rnd.random() < .8 else ""), "O"
        elif kind == "exposures_dep":
            path, tok = f"/exposures?as_of={d}&deployment_id=D{dep:03d}", "O"
        elif kind == "exposures_team":
            path, tok = f"/exposures?as_of={d}&limit=500", f"tok-T{dep % 20:02d}"
        elif kind == "summary":
            path, tok = f"/summary?as_of={d}", "O"
        else:
            path, tok = f"/deployments/D{dep:03d}?as_of={d}", "O"
        st, raw, dt = P.send(c, "GET", path, None, tok)
        if st != 200:
            out.put(("error", path, st, raw[:200]))
        worst[kind] = max(worst.get(kind, 0.0), dt)
        n += 1
    out.put(("worst", worst, n, os.times()))
    c.close()


def sample(base, hi):
    c = P.connect(base)
    out = {}
    for d in range(0, hi + 1, max(1, hi // 12)):
        for path in (f"/summary?as_of={d}", f"/exposures?as_of={d}&limit=500", f"/exposures?as_of={d}&limit=500&after=D150/A000",
                     f"/deployments/D007?as_of={d}", f"/exposures?as_of={d}&deployment_id=D042"):
            out[path] = P.send(c, "GET", path, None, "O")[:2]
    c.close()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--days", type=int, default=120)
    ap.add_argument("--seconds", type=float, default=20)
    ap.add_argument("--burst", type=int, default=50)
    ap.add_argument("--requires", type=float, default=0.5)
    ap.add_argument("--run-tag", default="ab")
    a = ap.parse_args()
    P.REQUIRES[0] = a.requires
    t0 = time.perf_counter()
    P.setup(a.base, a.run_tag)
    history(a.base, a.days, a.run_tag)
    setup_s = time.perf_counter() - t0
    c = P.connect(a.base)
    hi = json.loads(P.send(c, "GET", "/summary", None, "O")[1])["day"]
    ctx = mp.get_context("spawn")
    out = ctx.Queue()
    procs = [ctx.Process(target=worker, args=(a.base, w, hi, a.seconds, out)) for w in range(a.burst)]
    w0 = time.perf_counter()
    for p in procs:
        p.start()
    worst, errors, n, wcpu = {}, [], 0, 0.0
    for _ in procs:
        while True:
            msg = out.get()
            if msg[0] == "error":
                errors.append(msg)
                continue
            for k, v in msg[1].items():
                worst[k] = max(worst.get(k, 0.0), v)
            n += msg[2]
            wcpu += msg[3].user + msg[3].system
            break
    for p in procs:
        p.join()
    wall = time.perf_counter() - w0
    before = sample(a.base, hi)
    exports = []
    for i in range(3):
        P.send(c, "POST", "/releases", {"package": "zz-export", "version": f"{i}.0.0", "day": hi}, "F", f"{a.run_tag}-ex{i}")
        st, raw, dt = P.send(c, "GET", "/_test/export")
        assert st == 200
        exports.append(dt)
    imports, same = [], True
    for i in range(3):
        t1 = time.perf_counter()
        c.request("POST", "/_test/import", body=raw, headers={"Content-Type": "application/json"})
        r = c.getresponse()
        r.read()
        imports.append(time.perf_counter() - t1)
        assert r.status == 204, r.status
        st, back, _ = P.send(c, "GET", "/_test/export")
        same &= back == raw
    after = sample(a.base, hi)
    c.close()
    res = {"requires": a.requires, "history_days": a.days, "highest_day": hi, "setup_s": round(setup_s, 1),
           "burst_workers": a.burst, "reads": n, "reads_per_s": round(n / wall, 1),
           "read_max_s": {k: round(v, 4) for k, v in sorted(worst.items())}, "errors": errors[:5],
           "client_cpu_pct_of_one_core": round(100 * wcpu / wall, 1),
           "exports_s": [round(x, 4) for x in exports], "export_bytes": len(raw),
           "imports_s": [round(x, 4) for x in imports], "reexport_identical": same,
           "asof_sample_equal_after_import": before == after, "asof_sample_reads": len(before)}
    bad = [v for v in worst.values() if v >= 1.0] + [x for x in exports if x >= 1.0] + [x for x in imports if x >= 10.0]
    res["result"] = "PASS" if not bad and not errors and same and before == after else "FAIL"
    print(json.dumps(res), flush=True)
    sys.exit(0 if res["result"] == "PASS" else 1)


if __name__ == "__main__":
    main()
