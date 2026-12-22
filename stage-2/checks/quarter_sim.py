"""S1-39 own check: seeded simulated quarters, our plan policy vs the spec's starting policy.

Drives app/core.py State directly (no HTTP). Each day: feed publishes some
releases/advisories/exploit flags, teams carry out the previous plan's upgrades
plus some self-deploys (reported by scans), ops asks for a plan, the plan is
carried out, and the day's loss = sum of weights of exposures holding after it.
Both policies see the same event stream. Also times compute_plan at full volume.
Every day it also checks that the memoised compute_plan picks exactly what a
plain per-(deployment, package) evaluation picks, and every 15 days that the
cached export text equals canon(to_doc_state()) and round-trips through import.

  python checks/quarter_sim.py [--seeds 5] [--full]
"""
import argparse
import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import core  # noqa: E402
from core import State, in_ranges  # noqa: E402


def vs(t):
    return "%d.%d.%d" % t


def starting_policy(st, day, slots):
    items = []
    for (did, aid), (od, fb) in st.open.items():
        dep = st.deps[did]
        if day % 7 not in dep.wset:
            continue
        adv = st.advs[aid]
        r = dep.pk[adv.package][1]
        closing = [v for v in st.rel.get(adv.package, []) if v > r and not in_ranges(v, adv.ranges)]
        if not closing:
            continue
        w = dep.crit * adv.severity * (10 if adv.exploited_day is not None and adv.exploited_day <= day else 1) \
            * (5 if day > fb else 1)
        items.append((-w, did, aid, adv.package, closing[0]))
    items.sort()
    ups = {}
    for _, did, aid, pkg, v in items:
        if len(ups) >= slots:
            break
        if (did, pkg) not in ups:
            ups[(did, pkg)] = v
    return [{"deployment_id": d, "package": p, "version": vs(v)} for (d, p), v in sorted(ups.items())]


def reference_plan(st, day, slots):
    """Contract section 12 evaluated per (deployment, package) without memoising."""
    import bisect
    if slots == 0:
        return []
    cands = []
    for did in sorted(st.open_by_dep):
        dep = st.deps[did]
        if day % 7 not in dep.wset:
            continue
        g = core.next_window_gap(day, dep.wset)
        last = day + g - 1
        by_pkg = {}
        for aid in st.open_by_dep[did]:
            by_pkg.setdefault(st.advs[aid].package, []).append(aid)
        for pkg, aids in by_pkg.items():
            info = st.pkg_info(pkg)
            idx = bisect.bisect_right(info.versions, dep.pk[pkg][1])
            sevex = [st.advs[a].severity * (10 if st.advs[a].exploited_day is not None
                                            and st.advs[a].exploited_day <= day else 1) for a in info.aids]
            keep = {}
            for aid in aids:
                fb = st.open[(did, aid)][1]
                keep[info.bit[aid]] = sevex[info.bit[aid]] * (g + 4 * max(0, last - max(day, fb + 1) + 1))
            best = None
            for j in range(idx, len(info.versions)):
                cv = info.masks[j]
                if all(cv >> b & 1 for b in keep):
                    continue
                rem = sum(w for b, w in keep.items() if cv >> b & 1) + \
                    g * sum(sevex[b] for b in range(len(info.aids)) if cv >> b & 1 and b not in keep)
                if best is None or rem < best[0]:
                    best = (rem, j)
            if best is not None:
                cands.append((-dep.crit * (sum(keep.values()) - best[0]), did, pkg, info.vstrs[best[1]]))
    cands.sort()
    chosen = sorted(cands[:slots], key=lambda c: (c[1], c[2]))
    return [{"deployment_id": c[1], "package": c[2], "version": c[3]} for c in chosen]


def check_export(st, day):
    text = st.state_text()
    if text != core.canon(st.to_doc_state()):
        raise SystemExit(f"cached export text differs from canon(to_doc_state()) on day {day}")
    import json
    doc = json.loads(st.export_text())
    st2 = State.from_doc(doc)
    if st2.export_text() != st.export_text():
        raise SystemExit(f"export does not round-trip on day {day}")


def day_weight(st, d):
    tot = 0
    for (did, aid), (od, fb) in st.open.items():
        adv = st.advs[aid]
        w = st.deps[did].crit * adv.severity
        if adv.exploited_day is not None and adv.exploited_day <= d:
            w *= 10
        if d > fb:
            w *= 5
        tot += w
    return tot


def build_world(seed, n_dep, n_pkg, rel_per_pkg, n_adv, pk_per_dep, days):
    rnd = random.Random(seed)
    teams = [{"team_id": f"t{i:02d}", "token": f"tok-t{i}"} for i in range(max(1, n_dep // 15))]
    deps = [{"deployment_id": f"dep-{i:03d}", "team_id": teams[i % len(teams)]["team_id"],
             "criticality": rnd.randint(1, 5), "windows": sorted(rnd.sample(range(7), rnd.randint(1, 3)))}
            for i in range(n_dep)]
    fixture = {"teams": teams, "deployments": deps, "feed_token": "f", "scanner_token": "s", "ops_token": "o"}
    pkgs = [f"pkg-{i:03d}" for i in range(n_pkg)]
    versions = {}
    for p in pkgs:
        s = set()
        while len(s) < rel_per_pkg:
            s.add((rnd.randint(0, 4), rnd.randint(0, 20), rnd.randint(0, 9)))
        versions[p] = sorted(s)
    # releases: first third at day 0, rest spread over the quarter
    events = {d: [] for d in range(days)}
    for p in pkgs:
        for i, v in enumerate(versions[p]):
            d = 0 if i < rel_per_pkg // 3 else rnd.randrange(days)
            events[d].append(("release", {"package": p, "version": vs(v), "day": d}))
    for i in range(n_adv):
        p = rnd.choice(pkgs)
        rs = []
        for _ in range(rnd.randint(1, 3)):
            a, b = sorted(rnd.sample(versions[p], 2))
            rs.append({"introduced": vs(a) if rnd.random() < 0.85 else None,
                       "fixed": vs(b) if rnd.random() < 0.9 else None})
        d = 0 if i < n_adv // 4 else rnd.randrange(days)
        events[d].append(("advisory", {"advisory_id": f"ADV-{i:04d}", "package": p, "ranges": rs,
                                       "severity": rnd.randint(0, 100), "likelihood": rnd.randint(0, 1000), "day": d}))
        if rnd.random() < 0.15:
            ed = rnd.randrange(d, days)
            events[ed].append(("exploited", f"ADV-{i:04d}"))
    initial = {}
    for d in deps:
        sel = rnd.sample(pkgs, pk_per_dep)
        initial[d["deployment_id"]] = {p: rnd.choice(versions[p][: max(1, rel_per_pkg // 3)]) for p in sel}
    self_deploys = {d: [] for d in range(days)}
    for d in range(1, days):
        for _ in range(max(1, n_dep // 20)):
            dep = rnd.choice(deps)["deployment_id"]
            self_deploys[d].append((dep, rnd.random()))
    slots = [rnd.randint(n_dep // 20, n_dep // 4) for _ in range(days)]
    return fixture, events, initial, self_deploys, slots, versions


def run_quarter(world, policy, timing=None, crosscheck=False):
    fixture, events, initial, self_deploys, slots, versions = world
    st = State.from_fixture(core.validate_reset(fixture))
    days = len(slots)
    pending = []  # upgrades from yesterday's plan already carried out (same day)
    loss = 0
    worst = 0.0
    for day in range(days):
        for kind, body in events[day]:
            if kind == "release":
                st.run_op("release", core.validate_release(body), {})
            elif kind == "advisory":
                st.run_op("advisory", core.validate_advisory(body), {})
            else:
                st.run_op("exploited", {"day": day}, {"advisory_id": body})
        if day == 0:
            for did, pk in initial.items():
                body = {"day": 0, "packages": [{"package": p, "version": vs(v)} for p, v in pk.items()]}
                st.run_op("scan", core.validate_scan(body), {"deployment_id": did})
        for did, x in self_deploys[day]:
            dep = st.deps[did]
            if not dep.pk:
                continue
            p = sorted(dep.pk)[int(x * len(dep.pk))]
            rel = st.rel[p]
            v = rel[int(x * 997) % len(rel)]
            pk = {q: dep.pk[q][0] for q in dep.pk}
            pk[p] = vs(v)
            body = {"day": day, "packages": [{"package": q, "version": pk[q]} for q in sorted(pk)]}
            st.run_op("scan", core.validate_scan(body), {"deployment_id": did})
        t0 = time.perf_counter()
        if policy == "ours":
            ups = st.compute_plan(day, slots[day])
        else:
            ups = starting_policy(st, day, slots[day])
        worst = max(worst, time.perf_counter() - t0)
        if crosscheck:
            ref = reference_plan(st, day, slots[day])
            if ref != ups:
                raise SystemExit(f"memoised plan differs from the reference on day {day}")
            if day % 15 == 14:
                check_export(st, day)
        st.run_op("plan", {"day": day, "slots": slots[day]}, {}, ups)
        # carry out the plan the same day
        by_dep = {}
        for u in ups:
            by_dep.setdefault(u["deployment_id"], {})[u["package"]] = u["version"]
        for did, ch in sorted(by_dep.items()):
            dep = st.deps[did]
            pk = {q: dep.pk[q][0] for q in dep.pk}
            pk.update(ch)
            body = {"day": day, "packages": [{"package": q, "version": pk[q]} for q in sorted(pk)]}
            st.run_op("scan", core.validate_scan(body), {"deployment_id": did})
        loss += day_weight(st, day)
        if st.summary() != st.summary_bruteforce():
            raise SystemExit(f"incremental summary differs on day {day}: {st.summary()} vs {st.summary_bruteforce()}")
    if timing is not None:
        timing.append(worst)
    return loss, st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--full", action="store_true", help="full stage-1 volume (slow)")
    a = ap.parse_args()
    bad = 0
    for seed in range(a.seeds):
        if a.full:
            dims = (300, 100, 30, 600, 30, 180)
        else:
            dims = (60, 25, 12, 120, 8, 60)
        world = build_world(seed, *dims)
        t = []
        ours, st = run_quarter(world, "ours", t, crosscheck=True)
        base, _ = run_quarter(world, "start")
        ok = ours <= base
        bad += not ok
        print(f"seed {seed} dims {dims}: ours {ours} start {base} ratio {ours / max(base, 1):.3f} "
              f"open_now {len(st.open)} worst_plan_ms {t[0] * 1000:.1f} {'OK' if ok else 'WORSE'}")
    print("PASS" if not bad else f"FAIL {bad} seeds worse")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
