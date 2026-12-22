"""S3-13 in-process timing: POST /plans work (State.compute_plan) at full volume
with releases that carry requirements; no HTTP.

  python checks/plan3_timing.py [--requires 0.5] [--days 180] [--slots 1000] [--carry]

The world of plans_export_timing.py (300 deployments in window every day, 100
packages x 30 releases in four ecosystems, 600 advisories, 30 packages per
deployment at 1.0.0: 54,000 open exposures) with its --requires generator.
--carry carries each plan out (one scan per deployment), so later plans see a
changing fleet; otherwise every plan sees the same fleet, the heaviest case.
Every plan is checked for R3'' (plan3_fuzz.check3 without the brute force).
"""
import argparse
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "app"))
sys.path.insert(0, HERE)
import core  # noqa: E402
import plans_export_timing as P  # noqa: E402
from plan3_fuzz import check3  # noqa: E402


def build(p_req):
    P.REQUIRES[0] = p_req
    fx = {"teams": [{"team_id": f"T{i:02d}", "token": f"tok-T{i:02d}"} for i in range(20)],
          "deployments": [{"deployment_id": f"D{i:03d}", "team_id": f"T{i % 20:02d}", "criticality": i % 5 + 1,
                           "windows": list(range(7))} for i in range(300)],
          "feed_token": "F", "scanner_token": "S", "ops_token": "O"}
    st = core.State.from_fixture(core.validate_reset(fx))

    def op(name, body, params=None):
        s, o, _ = st.run_op(name, core.VALIDATORS[name](body), params or {})
        assert s in (200, 201), o

    rnd = random.Random(7)
    for p in range(100):
        for m in range(30):
            body = P.pk(p, m, {"day": 0})
            r = P.requires_for(rnd, p, m)
            if r:
                body["requires"] = r
            op("release", body)
    for i in range(600):
        a = P.pk(i % 100, 0, {"advisory_id": f"A{i:03d}", "severity": i % 101, "likelihood": 120, "day": 0})
        a["ranges"] = [{"introduced": a["version"], "fixed": P.pk(i % 100, 1 + i % 29)["version"]}]
        del a["version"]
        op("advisory", a)
    for i in range(300):
        op("scan", {"day": 0, "packages": [P.pk((i + j) % 100, 0) for j in range(30)]}, {"deployment_id": f"D{i:03d}"})
    assert len(st.open) == 54000
    return st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--requires", type=float, default=0.5)
    ap.add_argument("--days", type=int, default=180)
    ap.add_argument("--slots", type=int, default=1000)
    ap.add_argument("--carry", action="store_true")
    a = ap.parse_args()
    st = build(a.requires)
    times, sizes, sets = [], [], 0
    bad = 0
    for d in range(a.days):
        t0 = time.perf_counter()
        ups = st.compute_plan(d, a.slots)
        dt = time.perf_counter() - t0
        times.append(dt)
        sizes.append(len(ups))
        errs = [e for e in check3(st, d, a.slots, ups, brute_limit=0)[0] if e[0] != "brute force too large"]
        if errs:
            bad += 1
            print("day", d, errs[:2])
        s, o, _ = st.run_op("plan", {"day": d, "slots": a.slots}, {}, ups)
        assert s == 201
        by = {}
        for u in ups:
            by.setdefault(u["deployment_id"], {})[(u["ecosystem"], u["package"])] = u["version"]
        sets += sum(1 for v in by.values() if len(v) > 1)
        if a.carry:
            for did, ch in sorted(by.items()):
                pk = {q: st.deps[did].pk[q][0] for q in st.deps[did].pk}
                pk.update(ch)
                body = {"day": d, "packages": [dict({"package": q[1], "version": v},
                                                    **({"ecosystem": q[0]} if q[0] != "plain" else {}))
                                               for q, v in pk.items()]}
                s, o, _ = st.run_op("scan", core.validate_scan(body), {"deployment_id": did})
                assert s == 200, o
    srt = sorted(times)
    print(f"requires {a.requires} releases with requirements {len(st.reqs)} carry {a.carry}: {a.days} plans, "
          f"max {srt[-1] * 1000:.0f} ms p50 {srt[len(srt) // 2] * 1000:.0f} ms, upgrades first {sizes[0]} "
          f"last {sizes[-1]}, deployments upgraded together {sets}, R3'' violations {bad}")
    print("PASS" if srt[-1] < 1.0 and not bad else "FAIL")
    sys.exit(0 if srt[-1] < 1.0 and not bad else 1)


if __name__ == "__main__":
    main()
