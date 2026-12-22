"""S3-12 own check: seeded simulated quarters whose releases carry requirements,
with mixed ecosystems, yanks and freezes. Our plans (POST /plans, app/core.py
compute_plan) against the stage-3 starting policy; S3-12 passes when our loss
<= its loss on every seed.

Our plans are the starting policy itself (app/planner.py), so the default
reference (the same walk, built directly) is a consistency check. The
independent comparison is --naive: the reference is plan3_fuzz.naive_spec, a
plain reading of the spec text that shares no code with app/planner.py and
enumerates sets (small dimensions only). Where two smallest sets tie, the two
readings may pick different ones, and the quarters may then differ.

Drives State directly (no HTTP); the world is quarter_sim.build_world plus
requirements: a release requires 1-2 other packages of its ecosystem with
probability --req (ranges drawn from their versions, either bound sometimes
open). Each day: the feed publishes, ops freezes, teams self-deploy (scans),
ops plans, each deployment carries out its upgrades together (one scan), and
the day's loss = sum of the weights of the exposures still holding. Every
plan of ours is checked for R3'' (requirements in post(D)) and R3'.

  python checks/quarter_sim3.py [--seeds 8] [--req 0.5] [--full] [--naive]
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
import planner  # noqa: E402
import versions  # noqa: E402
from core import State  # noqa: E402
from plan3_fuzz import check3, naive_spec  # noqa: E402
from quarter_sim import build_world, day_weight, _scan  # noqa: E402


def add_requires(world, seed, p_req):
    fixture, events, initial, self_deploys, slots = world
    rnd = random.Random(seed * 7919 + 1)
    vers = {}
    for d in sorted(events):
        for kind, body in events[d]:
            if kind == "release":
                p = (body["ecosystem"], body["package"])
                vers.setdefault(p, []).append(body["version"])
    for p in vers:
        vers[p].sort(key=lambda t, e=p[0]: versions.parse(e, t))
    pkgs = sorted(vers)
    for d in sorted(events):
        for kind, body in events[d]:
            if kind != "release" or rnd.random() >= p_req:
                continue
            p = (body["ecosystem"], body["package"])
            same = [q for q in pkgs if q[0] == p[0] and q != p]
            reqs = []
            for q in rnd.sample(same, min(len(same), rnd.randint(1, 2))):
                vs = vers[q]
                a, b = sorted(rnd.sample(range(len(vs)), 2))
                reqs.append({"package": q[1], "range": {"introduced": vs[a] if rnd.random() < .5 else None,
                                                        "fixed": vs[b] if rnd.random() < .6 else None}})
            body["requires"] = reqs
    return world


def spec_plan(st, day, slots, naive=False):
    if naive:
        ups, _ = naive_spec(st, day, slots)
        return [{"deployment_id": did, "ecosystem": p[0], "package": p[1], "version": st.rel_str[p][v]}
                for (did, p), v in sorted(ups.items())]
    if slots == 0:
        return []
    items, dep_items = planner.build_items(st, day)
    b = planner.Builder(st, day, slots, items, dep_items)
    b.run()
    return [{"deployment_id": did, "ecosystem": p[0], "package": p[1], "version": st.pkg_info(p).vstrs[j]}
            for (did, p), j in sorted(b.ups.items())]


def run_quarter(world, policy, timing=None, check=False, naive=False):
    fixture, events, initial, self_deploys, slots = world
    st = State.from_fixture(core.validate_reset(fixture))
    days = len(slots)
    loss, worst, n_ups, together = 0, 0.0, 0, 0
    for day in range(days):
        for kind, body in events[day]:
            if kind == "release":
                s, o, _ = st.run_op("release", core.validate_release(body), {})
            elif kind == "advisory":
                s, o, _ = st.run_op("advisory", core.validate_advisory(body), {})
            elif kind == "exploited":
                s, o, _ = st.run_op("exploited", {"day": day}, {"advisory_id": body})
            elif kind == "yank":
                s, o, _ = st.run_op("yank", core.validate_yank(dict(body, day=day)), {})
                s = 200 if s == 409 else s
            else:
                s, o, _ = st.run_op("freeze", core.validate_freeze(body), {"team": None})
            assert s in (200, 201), (kind, s, o)
        if day == 0:
            for did, pk in initial.items():
                _scan(st, did, pk, 0)
        for did, x in self_deploys[day]:
            dep = st.deps[did]
            if not dep.pk:
                continue
            p = sorted(dep.pk)[int(x * len(dep.pk))]
            rel = st.rel[p]
            pk = {q: dep.pk[q][0] for q in dep.pk}
            pk[p] = st.rel_str[p][rel[int(x * 997) % len(rel)]]
            _scan(st, did, pk, day)
        t0 = time.perf_counter()
        if policy == "ours":
            ups = st.compute_plan(day, slots[day])
        else:
            ups = spec_plan(st, day, slots[day], naive)
        worst = max(worst, time.perf_counter() - t0)
        if check:
            errs = [e for e in check3(st, day, slots[day], ups, brute_limit=0)[0]
                    if e[0] != "brute force too large"]
            if errs:
                raise SystemExit(f"{policy} day {day}: {errs[:3]}")
        s, o, _ = st.run_op("plan", {"day": day, "slots": slots[day]}, {}, ups)
        assert s == 201, o
        by_dep = {}
        for u in ups:
            by_dep.setdefault(u["deployment_id"], {})[(u["ecosystem"], u["package"])] = u["version"]
        n_ups += len(ups)
        together += sum(1 for ch in by_dep.values() if len(ch) > 1)
        for did, ch in sorted(by_dep.items()):
            dep = st.deps[did]
            pk = {q: dep.pk[q][0] for q in dep.pk}
            pk.update(ch)
            _scan(st, did, pk, day)
        loss += day_weight(st, day)
    if check:   # S3-16 in process: summary as_of from the day-end snapshots = from the exposure history
        for d in range(st.floor, st.highest):
            if st.summary_asof(d) != st.summary_asof_bruteforce(d):
                raise SystemExit(f"summary as_of {d} differs from the history: {st.summary_asof(d)} "
                                 f"{st.summary_asof_bruteforce(d)}")
    if timing is not None:
        timing.append(worst)
    return loss, st, n_ups, together


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--req", type=float, default=0.5)
    ap.add_argument("--full", action="store_true", help="full stage-1 volume (slow)")
    ap.add_argument("--naive", action="store_true", help="reference = plain reading (small dims)")
    a = ap.parse_args()
    bad = 0
    tot = {"ours": 0, "spec": 0}
    for seed in range(a.seeds):
        if a.full:
            dims = (300, 100, 30, 600, 30, 180)
        elif a.naive:
            dims = (16, 12, 6, 40, 4, 40)
        else:
            dims = (60, 24, 12, 120, 8, 60)
        world = add_requires(build_world(seed, *dims), seed, a.req)
        t, ts = [], []
        ours, st, n_ups, together = run_quarter(world, "ours", t, check=True)
        sp, _, sp_ups, sp_tog = run_quarter(world, "spec", ts, naive=a.naive)
        ok = ours <= sp
        bad += not ok
        tot["ours"] += ours
        tot["spec"] += sp
        print(f"seed {seed} dims {dims} req {a.req}: ours {ours} spec {sp} ({ours / max(sp, 1):.3f}) "
              f"upgrades {n_ups} (spec {sp_ups}), deployments upgraded together {together} (spec {sp_tog}), "
              f"releases with requirements {len(st.reqs)}, worst_plan_ms ours {t[0] * 1000:.1f} "
              f"spec {ts[0] * 1000:.1f} {'OK' if ok else 'WORSE'}")
    print(f"total: ours {tot['ours']} spec {tot['spec']} ({tot['ours'] / max(tot['spec'], 1):.4f})")
    print("PASS" if not bad else f"FAIL {bad} seeds worse")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
