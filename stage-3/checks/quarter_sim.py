"""S2-18 own check: seeded simulated quarters with mixed ecosystems, yanks and freezes.

Our plan policy (app/core.py compute_plan) against the spec's "A starting
policy" (spec_policy below); S2-18 passes when our loss <= its loss on every
seed. Two earlier readings are still reported for comparison, not judged:
  start1  the stage-1 starting policy restricted to contract section P, one
          slot per upgrade, stopping when slots run out;
  start2  start1 plus slot sharing (joining an existing group first).

Drives State directly (no HTTP). Each day: the feed publishes releases,
advisories, exploit flags and yanks; ops adds freezes; teams carry out the
previous plan's upgrades plus some self-deploys (reported by scans); ops asks
for a plan; the plan is carried out; the day's loss = sum of weights of the
exposures holding after it. All policies see the same event stream. Every plan
(ours and the baselines) is checked against R3'/R4' (plan_fuzz.check_plan for
ours; R3' for the baselines), the incremental summary against a brute-force
one, and every 15 days the cached export against canon(to_doc_state()) and an
import round trip.

  python checks/quarter_sim.py [--seeds 6] [--full]
"""
import argparse
import json
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "app"))
sys.path.insert(0, HERE)
import core  # noqa: E402
import versions  # noqa: E402
from core import State, in_ranges  # noqa: E402
from plan_fuzz import check_plan, gen_versions  # noqa: E402


def _weight(st, did, aid, day):
    dep, adv = st.deps[did], st.advs[aid]
    fb = st.open[(did, aid)][1]
    return dep.crit * adv.severity * (10 if adv.exploited_day is not None and adv.exploited_day <= day else 1) \
        * (5 if day > fb else 1)


def _closing(st, did, aid):
    dep, adv = st.deps[did], st.advs[aid]
    r = dep.pk[adv.package][1]
    gone = st.yanked.get(adv.package, ())
    return [v for v in st.rel.get(adv.package, []) if v > r and v not in gone and not in_ranges(v, adv.ranges)]


def starting_policy(st, day, slots, share):
    items = []
    for (did, aid) in st.open:
        dep = st.deps[did]
        if day % 7 not in dep.wset or dep.frozen(day):
            continue
        closing = _closing(st, did, aid)
        if closing:
            items.append((-_weight(st, did, aid, day), did, aid, st.advs[aid].package, closing))
    items.sort()
    ups, groups, used = {}, set(), 0
    for _, did, aid, pkg, closing in items:
        if (did, pkg) in ups:
            continue
        if share and pkg[0] != "plain":
            joined = [v for v in closing if (pkg, v) in groups]
            if joined:                       # joins a group already on the plan: no slot
                ups[(did, pkg)] = joined[0]
                continue
        if used >= slots:
            continue
        v = closing[0]
        ups[(did, pkg)] = v
        if share and pkg[0] != "plain":
            groups.add((pkg, v))
        used += 1
    return [{"deployment_id": d, "ecosystem": p[0], "package": p[1], "version": st.rel_str[p][v]}
            for (d, p), v in sorted(ups.items())]


def spec_policy(st, day, slots):
    """The spec's "A starting policy": §14 walked to the end of the list.

    Exposures in §14 order (weight descending, then deployment, advisory);
    eligible = in a window and not frozen; candidate versions = released, not
    yanked, newer than the running one, closing the exposure. The upgrade moves
    to the OLDEST such version that keeps the plan within `slots` slots (a
    wren/heron/crane upgrade joining a (package, version) already on the plan
    costs no slot; any other costs one). An exposure with no such version, or
    whose (deployment, package) already has an upgrade, is passed over; the walk
    never stops early. The upgrade names the release as released.
    """
    items = []
    for (did, aid) in st.open:
        dep = st.deps[did]
        if day % 7 not in dep.wset or dep.frozen(day):
            continue
        closing = _closing(st, did, aid)
        if closing:
            items.append((-_weight(st, did, aid, day), did, aid, st.advs[aid].package, closing))
    items.sort()
    ups, groups, used = {}, set(), 0
    for _, did, aid, pkg, closing in items:
        if (did, pkg) in ups:
            continue
        for v in closing:
            cost = 0 if pkg[0] != "plain" and (pkg, v) in groups else 1
            if used + cost <= slots:
                ups[(did, pkg)] = v
                used += cost
                if pkg[0] != "plain":
                    groups.add((pkg, v))
                break
    return [{"deployment_id": d, "ecosystem": p[0], "package": p[1], "version": st.rel_str[p][v]}
            for (d, p), v in sorted(ups.items())]


def baseline_r3(st, day, slots, ups):
    """R3' only: baselines need not satisfy R4' (they are reference policies)."""
    errs, used = check_plan(st, day, slots, ups)
    return [e for e in errs if not e[0].startswith("R4'")]


def check_export(st, day):
    if st.state_text() != core.canon(st.to_doc_state()):
        raise SystemExit(f"cached export text differs from canon(to_doc_state()) on day {day}")
    st2 = State.from_doc(json.loads(st.export_text()))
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
    pkgs = [(versions.ECOSYSTEMS[i % 4], f"pkg-{i:03d}") for i in range(n_pkg)]
    vers = {}
    for p in pkgs:
        vs = gen_versions(rnd, p[0], rel_per_pkg)
        vers[p] = sorted(vs, key=lambda t, e=p[0]: versions.parse(e, t))
    events = {d: [] for d in range(days)}
    for p in pkgs:
        n = len(vers[p])
        for i, v in enumerate(vers[p]):
            d = 0 if i < max(1, n // 3) else rnd.randrange(days)
            events[d].append(("release", {"ecosystem": p[0], "package": p[1], "version": v, "day": d}))
    for i in range(n_adv):
        p = rnd.choice(pkgs)
        rs = []
        for _ in range(rnd.randint(1, 3)):
            a, b = sorted(rnd.sample(range(len(vers[p])), 2))
            rs.append({"introduced": vers[p][a] if rnd.random() < 0.85 else None,
                       "fixed": vers[p][b] if rnd.random() < 0.9 else None})
        d = 0 if i < n_adv // 4 else rnd.randrange(days)
        events[d].append(("advisory", {"advisory_id": f"ADV-{i:04d}", "ecosystem": p[0], "package": p[1],
                                       "ranges": rs, "severity": rnd.randint(0, 100),
                                       "likelihood": rnd.randint(0, 1000), "day": d}))
        if rnd.random() < 0.15:
            events[rnd.randrange(d, days)].append(("exploited", f"ADV-{i:04d}"))
    for _ in range(max(1, n_pkg // 3)):              # yanks: a release some days after it could appear
        p = rnd.choice(pkgs)
        events[rnd.randrange(1, days)].append(("yank", {"ecosystem": p[0], "package": p[1],
                                                        "version": rnd.choice(vers[p])}))
    for _ in range(max(1, n_dep // 5)):              # freezes, announced up to 3 days ahead
        d = rnd.randrange(days)
        f = d + rnd.randint(0, 3)
        events[d].append(("freeze", {"deployment_id": rnd.choice(deps)["deployment_id"], "from": f,
                                     "until": f + rnd.randint(0, 6), "day": d}))
    initial = {}
    for d in deps:
        sel = rnd.sample(pkgs, pk_per_dep)
        initial[d["deployment_id"]] = {p: rnd.choice(vers[p][: max(1, len(vers[p]) // 3)]) for p in sel}
    self_deploys = {d: [] for d in range(days)}
    for d in range(1, days):
        for _ in range(max(1, n_dep // 20)):
            self_deploys[d].append((rnd.choice(deps)["deployment_id"], rnd.random()))
    slots = [rnd.randint(n_dep // 20, n_dep // 4) for _ in range(days)]
    return fixture, events, initial, self_deploys, slots


def _scan(st, did, pk, day):
    body = {"day": day, "packages": [{"ecosystem": p[0], "package": p[1], "version": t} for p, t in sorted(pk.items())]}
    s, o, _ = st.run_op("scan", core.validate_scan(body), {"deployment_id": did})
    assert s == 200, o


def run_quarter(world, policy, timing=None, crosscheck=False):
    fixture, events, initial, self_deploys, slots = world
    st = State.from_fixture(core.validate_reset(fixture))
    days = len(slots)
    loss, worst, used_total, ups_total = 0, 0.0, 0, 0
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
                s = 200 if s == 409 else s           # not yet released / already yanked: skipped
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
        elif policy == "spec":
            ups = spec_policy(st, day, slots[day])
        else:
            ups = starting_policy(st, day, slots[day], share=(policy == "start2"))
        worst = max(worst, time.perf_counter() - t0)
        if crosscheck:
            errs, used = check_plan(st, day, slots[day], ups)
            if errs:
                raise SystemExit(f"{policy} day {day}: R3'/R4' {errs[:3]}")
            used_total += used
            ups_total += len(ups)
            if day % 15 == 14:
                check_export(st, day)
        elif baseline_r3(st, day, slots[day], ups):
            raise SystemExit(f"{policy} day {day}: baseline breaks R3' {baseline_r3(st, day, slots[day], ups)[:3]}")
        s, o, _ = st.run_op("plan", {"day": day, "slots": slots[day]}, {}, ups)
        assert s == 201, o
        by_dep = {}
        for u in ups:
            by_dep.setdefault(u["deployment_id"], {})[(u["ecosystem"], u["package"])] = u["version"]
        for did, ch in sorted(by_dep.items()):
            dep = st.deps[did]
            pk = {q: dep.pk[q][0] for q in dep.pk}
            pk.update(ch)
            _scan(st, did, pk, day)
        loss += day_weight(st, day)
        if crosscheck and st.summary() != st.summary_bruteforce():
            raise SystemExit(f"incremental summary differs on day {day}")
    if timing is not None:
        timing.append(worst)
    return loss, st, used_total, ups_total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=6)
    ap.add_argument("--full", action="store_true", help="full stage-1 volume (slow)")
    a = ap.parse_args()
    bad = 0
    tot = {"ours": 0, "spec": 0, "start1": 0, "start2": 0}
    for seed in range(a.seeds):
        dims = (300, 100, 30, 600, 30, 180) if a.full else (60, 24, 12, 120, 8, 60)
        world = build_world(seed, *dims)
        t = []
        ours, st, used, n_ups = run_quarter(world, "ours", t, crosscheck=True)
        s1 = run_quarter(world, "start1")[0]
        s2 = run_quarter(world, "start2")[0]
        sp = run_quarter(world, "spec")[0]
        ok = ours <= sp                      # S2-18 is judged against the spec's policy
        tot["spec"] += sp
        bad += not ok
        tot["ours"] += ours
        tot["start1"] += s1
        tot["start2"] += s2
        print(f"seed {seed} dims {dims}: ours {ours} spec {sp} ({ours / max(sp, 1):.3f}) start1 {s1} ({ours / max(s1, 1):.3f}) start2 {s2} "
              f"({ours / max(s2, 1):.3f}) upgrades {n_ups} on {used} slots, yanked {sum(map(len, st.yanked.values()))}, "
              f"freezes {sum(len(d.freezes) for d in st.deps.values())}, worst_plan_ms {t[0] * 1000:.1f} "
              f"{'OK' if ok else 'WORSE'}")
    print(f"total: ours {tot['ours']} spec {tot['spec']} ({tot['ours'] / max(tot['spec'], 1):.4f}) start1 {tot['start1']} start2 {tot['start2']}")
    print("PASS" if not bad else f"FAIL {bad} seeds worse")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
