"""S3-09..S3-11 own check: R3'' and R4'' by brute force on small random fleets
whose releases carry requirements (in-process, no HTTP).

  python checks/plan3_fuzz.py [--seeds 60] [--days 25]

Every plan the service makes (and the stage-3 starting policy's plan, built
by app/planner.py's walk) is checked against an independent reading of
contract section P:
  R3'   slots (plain: one per upgrade; wren/heron/crane: one per (package,
        version)), one upgrade per (deployment, package), eligible deployments,
        released / not yanked / newer targets (plan_fuzz.check_plan);
  R3''  for each deployment with upgrades, in post(D): every requirement of an
        upgraded package holds, and every requirement on an upgraded package
        holds (a requirement on a package not run never holds);
  R4''  when fewer slots are used: every assignment of the deployment's
        packages without an upgrade (each stays or moves to an allowed target)
        is enumerated for every eligible deployment; none may be valid with the
        plan, fit the remaining slots (with sharing) and close an open exposure.
Plus the spec example (slots 3 -> the three upgrades; slots 2 -> empty).
"""
import argparse
import itertools
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "app"))
sys.path.insert(0, HERE)
import core  # noqa: E402
import planner  # noqa: E402
import versions  # noqa: E402
from plan_fuzz import check_plan, gen_versions  # noqa: E402


def _holds(v, lo, hi):
    return v is not None and (lo is None or v >= lo) and (hi is None or v < hi)


def eligible(dep, day):
    return day % 7 in dep.wset and not dep.frozen(day)


def req_violations(st, dep, A):
    """A: {package: version key} upgrades of dep. Broken requirements in post(D)
    involving an upgraded package."""
    post = {p: r[1] for p, r in dep.pk.items()}
    post.update(A)
    bad = []
    for y, vt in post.items():
        for name, _, _, lo, hi in st.reqs.get((y, vt), ()):
            b = (y[0], name)
            if (y in A or b in A) and not _holds(post.get(b), lo, hi):
                bad.append((y, b))
    return bad


def allowed(st, dep, p):
    gone = st.yanked.get(p, ())
    r = dep.pk[p][1]
    return [v for v in st.rel.get(p, ()) if v > r and v not in gone]


def check3(st, day, slots, ups, brute_limit=200000):
    errs = [e for e in check_plan(st, day, slots, ups)[0] if not e[0].startswith("R4'")]
    by = {}
    groups, used = set(), 0
    for u in ups:
        p = (u["ecosystem"], u["package"])
        vt = versions.parse(p[0], u["version"])
        by.setdefault(u["deployment_id"], {})[p] = vt
        if p[0] == "plain":
            used += 1
        elif (p, vt) not in groups:
            groups.add((p, vt))
            used += 1
    for did, A in by.items():
        for v in req_violations(st, st.deps[did], A):
            errs.append(("R3'' requirement broken", did, v))
    if used >= slots or errs:
        return errs, used
    room = slots - used
    for did, dep in st.deps.items():
        if not eligible(dep, day) or did not in st.open_by_dep:
            continue
        A = by.get(did, {})
        free = [p for p in sorted(dep.pk) if p not in A]
        opts = [[None] + allowed(st, dep, p) for p in free]
        n = 1
        for o in opts:
            n *= len(o)
        if n > brute_limit:
            errs.append(("brute force too large", did, n))
            continue
        open_by_pkg = {}
        for aid in st.open_by_dep[did]:
            open_by_pkg.setdefault(st.advs[aid].package, []).append(aid)
        for combo in itertools.product(*opts):
            S = {p: v for p, v in zip(free, combo) if v is not None}
            if not S:
                continue
            if not any(p in open_by_pkg and any(not core.in_ranges(v, st.advs[a].ranges) for a in open_by_pkg[p])
                       for p, v in S.items()):
                continue
            cost = sum(1 for p, v in S.items() if p[0] == "plain" or (p, v) not in groups)
            if cost > room:
                continue
            if req_violations(st, dep, {**A, **S}):
                continue
            errs.append(("R4'' addable closing set", did,
                         {p[1]: st.rel_str[p][v] for p, v in S.items()}))
            break
    return errs, used


def naive_spec(st, day, slots):
    """The stage-3 starting policy written out plainly (no shared code with
    app/planner.py): full walks; the smallest closing set by enumeration.
    Returns (plan {(did, package): version key}, ambiguous) where ambiguous
    means some set step had more than one smallest set (then the policy's
    choice among them is open and plans may differ legitimately)."""
    items = []
    for (did, aid), (od, fb) in st.open.items():
        dep = st.deps[did]
        if not eligible(dep, day):
            continue
        adv = st.advs[aid]
        p = adv.package
        cl = [v for v in allowed(st, dep, p) if not core.in_ranges(v, adv.ranges)]
        if not cl:
            continue
        w = dep.crit * adv.severity * (10 if adv.exploited_day is not None and adv.exploited_day <= day else 1) \
            * (5 if day > fb else 1)
        items.append((-w, did, aid, p, cl))
    items.sort(key=lambda t: t[:3])
    ups, groups = {}, set()
    used = [0]
    ambiguous = False

    def cost(p, v):
        return 0 if p[0] != "plain" and (p, v) in groups else 1

    def mine(did):
        return {p: v for (d, p), v in ups.items() if d == did}

    def add(did, p, v):
        used[0] += cost(p, v)
        if p[0] != "plain":
            groups.add((p, v))
        ups[(did, p)] = v

    if slots == 0:
        return ups, False
    while True:
        added = False
        for _, did, aid, p, cl in items:
            if (did, p) in ups:
                continue
            dep = st.deps[did]
            for v in cl:
                if used[0] + cost(p, v) <= slots and not req_violations(st, dep, {**mine(did), p: v}):
                    add(did, p, v)
                    added = True
                    break
        if added:
            continue
        done = True
        for _, did, aid, p, cl in items:
            if (did, p) in ups:
                continue
            dep = st.deps[did]
            A = mine(did)
            free = [q for q in sorted(dep.pk) if q not in A and q != p]
            best = None
            for k in range(0, len(free) + 1):
                found = []
                for qs in itertools.combinations(free, k):
                    for v in cl:
                        for combo in itertools.product(*[allowed(st, dep, q) for q in qs]):
                            S = dict(zip(qs, combo))
                            S[p] = v
                            c = sum(cost(q, x) for q, x in S.items())
                            if used[0] + c <= slots and not req_violations(st, dep, {**A, **S}):
                                found.append(S)
                if found:
                    best = found
                    break
            if best is None:
                continue
            if len(best) > 1:
                ambiguous = True
            for q, x in sorted(best[0].items()):
                add(did, q, x)
            done = False
            break
        if done:
            return ups, ambiguous


def spec_example():
    fx = {"teams": [{"team_id": "t1", "token": "tt"}],
          "deployments": [{"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 1, 2, 3, 4, 5, 6]}],
          "feed_token": "f", "scanner_token": "s", "ops_token": "o"}
    out = []
    for slots in (3, 2):
        st = core.State.from_fixture(core.validate_reset(fx))

        def op(n, b, pa=None):
            s, o, _ = st.run_op(n, core.VALIDATORS[n](b), pa or {})
            assert s in (200, 201), o
            return o
        below = [{"package": "libz", "range": {"introduced": None, "fixed": "1.1.0"}}]
        for pk, v, req in [("libz", "1.0.0", None), ("api", "1.0.0", below), ("worker", "1.0.0", below),
                           ("api", "2.0.0", [{"package": "libz", "range": {"introduced": "1.1.0", "fixed": None}}]),
                           ("worker", "2.0.0", [{"package": "libz", "range": {"introduced": "1.1.0", "fixed": "2.0.0"}}]),
                           ("libz", "1.1.0", None), ("libz", "2.0.0", None)]:
            op("release", dict({"package": pk, "version": v, "day": 1}, **({"requires": req} if req else {})))
        op("scan", {"day": 1, "packages": [{"package": p, "version": "1.0.0"} for p in ("libz", "api", "worker")]},
           {"deployment_id": "d1"})
        op("advisory", {"advisory_id": "A1", "package": "libz", "ranges": [{"introduced": None, "fixed": "1.1.0"}],
                        "severity": 50, "likelihood": 10, "day": 1})
        ups = op("plan", {"day": 2, "slots": slots})["plan"]["upgrades"]
        got = sorted((u["package"], u["version"]) for u in ups)
        want = [("api", "2.0.0"), ("libz", "1.1.0"), ("worker", "2.0.0")] if slots == 3 else []
        out.append((slots, got, got == want, check3(st, 2, slots, ups)[0]))
    return out


def gen_requires(rnd, p, pkgs, vers):
    same = [q for q in pkgs if q[0] == p[0] and q != p]
    if not same or rnd.random() < .45:
        return None
    reqs = []
    for q in rnd.sample(same, min(len(same), rnd.randint(1, 2))):
        vs = vers[q]
        a, b = sorted(rnd.sample(range(len(vs)), 2)) if len(vs) > 1 else (0, None)
        lo = vs[a] if rnd.random() < .6 else None
        hi = vs[b] if b is not None and rnd.random() < .7 else None
        reqs.append({"package": q[1], "range": {"introduced": lo, "fixed": hi}})
    return reqs


stats = {"same": 0, "ambiguous": 0}


def run(seed, days, spec_too):
    rnd = random.Random(seed)
    n_dep = rnd.randint(3, 9)
    deps = [{"deployment_id": f"d{i:02d}", "team_id": "t1", "criticality": rnd.randint(1, 5),
             "windows": sorted(rnd.sample(range(7), rnd.randint(2, 6)))} for i in range(n_dep)]
    st = core.State.from_fixture(core.validate_reset({"teams": [{"team_id": "t1", "token": "T1"}], "deployments": deps,
                                                      "feed_token": "F", "scanner_token": "S", "ops_token": "O"}))
    ecos = rnd.sample(versions.ECOSYSTEMS, rnd.randint(1, 2))
    pkgs = [(rnd.choice(ecos), f"p{i}") for i in range(rnd.randint(3, 6))]
    vers = {p: sorted(gen_versions(rnd, p[0], rnd.randint(3, 5)), key=lambda t, e=p[0]: versions.parse(e, t))
            for p in pkgs}

    def op(name, body, params=None):
        return st.run_op(name, core.VALIDATORS[name](body), params or {})

    for p in pkgs:
        for t in vers[p]:
            body = {"ecosystem": p[0], "package": p[1], "version": t, "day": 0}
            req = gen_requires(rnd, p, pkgs, vers)
            if req:
                body["requires"] = req
            s, o, _ = op("release", body)
            assert s == 201, o
    for i in range(rnd.randint(3, 10)):
        p = rnd.choice(pkgs)
        a, b = sorted(rnd.sample(vers[p], 2), key=lambda t: versions.parse(p[0], t))
        op("advisory", {"advisory_id": f"A{i}", "ecosystem": p[0], "package": p[1],
                        "ranges": [{"introduced": a if rnd.random() < .6 else None,
                                    "fixed": b if rnd.random() < .8 else None}],
                        "severity": rnd.randint(0, 100), "likelihood": 1, "day": 0})
    for d in deps:
        sel = rnd.sample(pkgs, rnd.randint(2, len(pkgs)))
        op("scan", {"day": 0, "packages": [{"ecosystem": p[0], "package": p[1], "version": rnd.choice(vers[p][:2])}
                                           for p in sel]}, {"deployment_id": d["deployment_id"]})
    bad, plans, nups, sets = [], 0, 0, 0
    for day in range(days):
        if rnd.random() < .2:
            p = rnd.choice(pkgs)
            op("yank", {"ecosystem": p[0], "package": p[1], "version": rnd.choice(vers[p]), "day": day})
        if rnd.random() < .2:
            f = day + rnd.randint(0, 2)
            op("freeze", {"deployment_id": rnd.choice(deps)["deployment_id"], "from": f,
                          "until": f + rnd.randint(0, 3), "day": day}, {"team": None})
        slots = rnd.randint(0, 7)
        if spec_too:
            items, dep_items = planner.build_items(st, day)
            b = planner.Builder(st, day, slots, items, dep_items)
            if slots:
                b.run()
            sp = [{"deployment_id": did, "ecosystem": p[0], "package": p[1],
                   "version": st.pkg_info(p).vstrs[j]} for (did, p), j in sorted(b.ups.items())]
            errs, _ = check3(st, day, slots, sp)
            bad.extend((seed, day, "spec policy") + e for e in errs)
            nv, amb = naive_spec(st, day, slots)
            if amb:
                stats["ambiguous"] += 1
            elif nv != {k: st.pkg_info(k[1]).versions[j] for k, j in b.ups.items()}:
                bad.append((seed, day, "spec policy differs from its plain reading", sorted(nv.items())))
            else:
                stats["same"] += 1
        s, o, _ = op("plan", {"day": day, "slots": slots})
        assert s == 201, o
        ups = o["plan"]["upgrades"]
        errs, used = check3(st, day, slots, ups)
        plans += 1
        nups += len(ups)
        by = {}
        for u in ups:
            by.setdefault(u["deployment_id"], []).append(u)
        sets += sum(1 for v in by.values() if len(v) > 1)
        bad.extend((seed, day) + e for e in errs)
        if ups != sorted(ups, key=lambda u: (u["deployment_id"], u["ecosystem"], u["package"])):
            bad.append((seed, day, "order"))
        # carry out the plan per deployment (all or nothing), plus a random rescan
        for did, us in sorted(by.items()):
            if rnd.random() < .85:
                pk = {p: st.deps[did].pk[p][0] for p in st.deps[did].pk}
                for u in us:
                    pk[(u["ecosystem"], u["package"])] = u["version"]
                op("scan", {"day": day, "packages": [{"ecosystem": p[0], "package": p[1], "version": t}
                                                     for p, t in pk.items()]}, {"deployment_id": did})
        if rnd.random() < .4:
            d = rnd.choice(deps)["deployment_id"]
            p = rnd.choice(pkgs)
            pk = {q: st.deps[d].pk[q][0] for q in st.deps[d].pk}
            pk[p] = rnd.choice(vers[p])
            op("scan", {"day": day, "packages": [{"ecosystem": q[0], "package": q[1], "version": t}
                                                 for q, t in pk.items()]}, {"deployment_id": d})
    return bad, plans, nups, sets


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=60)
    ap.add_argument("--days", type=int, default=25)
    a = ap.parse_args()
    allbad = []
    for slots, got, ok, errs in spec_example():
        print(f"spec example slots {slots}: {got} {'OK' if ok and not errs else 'WRONG'} {errs}")
        if not ok or errs:
            allbad.append(("spec example", slots, got, errs))
    plans = nups = sets = 0
    for seed in range(a.seeds):
        b, p, n, s = run(seed, a.days, spec_too=True)
        allbad += b
        plans += p
        nups += n
        sets += s
    for b in allbad[:20]:
        print("FAIL", b)
    print(f"{plans} plans on {a.seeds} random fleets with requirements: {nups} upgrades, "
          f"{sets} deployments upgraded together; violations: {len(allbad)}")
    print(f"starting policy (app/planner.py walk) equal to its plain reading on {stats['same']} plans; "
          f"{stats['ambiguous']} plans with a tie between smallest sets not compared")
    print("PASS" if not allbad else "FAIL")
    sys.exit(1 if allbad else 0)


if __name__ == "__main__":
    main()
