"""S2-15..S2-17, S2-20, S2-22 own check: R3'/R4' on random mixed-ecosystem fleets (in-process).

  python checks/plan_fuzz.py [--seeds 40] [--days 30]

Every plan is checked against an independent reading of contract section P:
slots used (plain: one per upgrade; wren/heron/crane: one per (package, target
version)) <= slots; at most one upgrade per (deployment, package); only
deployments in a window and not frozen; only released, not-yanked targets of a
package the deployment runs, newer than its running version; and, when fewer
slots are used than allowed, no eligible pair without an upgrade has an allowed
target that closes one of its open exposures.
"""
import argparse
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import core  # noqa: E402
import versions  # noqa: E402


def gen_versions(rnd, eco, n):
    out = set()
    while len(out) < n:
        a, b, c = rnd.randint(0, 3), rnd.randint(0, 6), rnd.randint(0, 4)
        if eco == "plain":
            out.add(f"{a}.{b}.{c}")
        elif eco == "wren":
            pre = rnd.choice(["", "-alpha", "-alpha.1", "-beta.2", "-rc.1", "-1"])
            out.add(f"{a}.{b}.{c}{pre}")
        elif eco == "heron":
            suf = rnd.choice(["", "", "a1", "b2", "rc1", ".post1", ".dev3"])
            out.add(f"{a}.{b}{suf}" if rnd.random() < .5 else f"{a}.{b}.{c}{suf}")
        else:
            up = rnd.choice([f"{a}.{b}", f"{a}.{b}~rc{c}", f"{a}.{b}a", f"{a}.{b}+b{c}", f"{a}.{b}.{c}"])
            out.add(up + (f"-{c}" if rnd.random() < .3 else ""))
    # drop texts that are the same version as an earlier one (they would be refused)
    seen, keep = set(), []
    for t in sorted(out):
        k = versions.parse(eco, t)
        if k not in seen:
            seen.add(k)
            keep.append(t)
    return keep


def check_plan(st, day, slots, ups):
    errs = []
    used_groups, plain_used, seen = set(), 0, set()
    for u in ups:
        pkg = (u["ecosystem"], u["package"])
        dep = st.deps.get(u["deployment_id"])
        if dep is None or day % 7 not in dep.wset or dep.frozen(day):
            errs.append(("R3' deployment not eligible", u))
            continue
        if pkg not in dep.pk:
            errs.append(("R3' package not run", u))
            continue
        if (dep.did, pkg) in seen:
            errs.append(("R3' two upgrades of one pair", u))
        seen.add((dep.did, pkg))
        vt = versions.parse(pkg[0], u["version"])
        if not st.released(pkg, vt) or st.rel_str[pkg][vt] != u["version"]:
            errs.append(("R3' target not a release (text)", u))
        if vt in st.yanked.get(pkg, ()):
            errs.append(("R3' yanked target", u))
        if not vt > dep.pk[pkg][1]:
            errs.append(("R3' target not newer", u))
        if pkg[0] == "plain":
            plain_used += 1
        else:
            used_groups.add((pkg, vt))
    used = plain_used + len(used_groups)
    if used > slots:
        errs.append(("R3' slots", used, slots))
    if used < slots:
        for did, dep in st.deps.items():
            if day % 7 not in dep.wset or dep.frozen(day):
                continue
            for pkg, (_, r) in dep.pk.items():
                if (did, pkg) in seen:
                    continue
                open_advs = [a for a in st.advs_by_pkg.get(pkg, ()) if (did, a) in st.open]
                if not open_advs:
                    continue
                gone = st.yanked.get(pkg, ())
                for v in st.rel.get(pkg, ()):
                    if v > r and v not in gone and any(not core.in_ranges(v, st.advs[a].ranges) for a in open_advs):
                        errs.append(("R4' pair left out with a closing target", did, pkg, st.rel_str[pkg][v]))
                        break
    return errs, used


def run(seed, days):
    rnd = random.Random(seed)
    n_dep = rnd.randint(4, 14)
    teams = [{"team_id": "t1", "token": "T1"}]
    deps = [{"deployment_id": f"d{i:02d}", "team_id": "t1", "criticality": rnd.randint(1, 5),
             "windows": sorted(rnd.sample(range(7), rnd.randint(1, 5)))} for i in range(n_dep)]
    st = core.State.from_fixture(core.validate_reset({"teams": teams, "deployments": deps, "feed_token": "F",
                                                      "scanner_token": "S", "ops_token": "O"}))
    pkgs = [(rnd.choice(versions.ECOSYSTEMS), f"p{i}") for i in range(rnd.randint(3, 8))]
    vers = {p: gen_versions(rnd, p[0], rnd.randint(3, 9)) for p in pkgs}

    def op(name, body, params=None):
        return st.run_op(name, core.VALIDATORS[name](body), params or {})

    for p in pkgs:
        for t in vers[p]:
            s, o, _ = op("release", {"ecosystem": p[0], "package": p[1], "version": t, "day": 0})
            assert s == 201, o
    for i in range(rnd.randint(3, 12)):
        p = rnd.choice(pkgs)
        a, b = sorted(rnd.sample(vers[p], 2), key=lambda t: versions.parse(p[0], t))
        op("advisory", {"advisory_id": f"A{i}", "ecosystem": p[0], "package": p[1],
                        "ranges": [{"introduced": a if rnd.random() < .6 else None, "fixed": b if rnd.random() < .8 else None}],
                        "severity": rnd.randint(0, 100), "likelihood": 1, "day": 0})
    for d in deps:
        sel = rnd.sample(pkgs, rnd.randint(1, len(pkgs)))
        op("scan", {"day": 0, "packages": [{"ecosystem": p[0], "package": p[1], "version": rnd.choice(vers[p][:3])}
                                           for p in sel]}, {"deployment_id": d["deployment_id"]})
    bad, plans, shared = [], 0, 0
    for day in range(days):
        if rnd.random() < .3:
            p = rnd.choice(pkgs)
            op("yank", {"ecosystem": p[0], "package": p[1], "version": rnd.choice(vers[p]), "day": day})
        if rnd.random() < .3:
            f = day + rnd.randint(0, 2)
            op("freeze", {"deployment_id": rnd.choice(deps)["deployment_id"], "from": f, "until": f + rnd.randint(0, 3),
                          "day": day}, {"team": None})
        slots = rnd.randint(0, 6)
        s, o, _ = op("plan", {"day": day, "slots": slots})
        assert s == 201, o
        ups = o["plan"]["upgrades"]
        errs, used = check_plan(st, day, slots, ups)
        plans += 1
        shared += len(ups) - used if len(ups) > used else 0
        bad.extend((seed, day) + e for e in errs)
        if ups != sorted(ups, key=lambda u: (u["deployment_id"], u["ecosystem"], u["package"])):
            bad.append((seed, day, "order"))
        if st.compute_plan(day, slots) != ups:
            bad.append((seed, day, "not deterministic"))
        # carry out most of the plan, plus a random rescan
        by = {}
        for u in ups:
            if rnd.random() < .8:
                by.setdefault(u["deployment_id"], {})[(u["ecosystem"], u["package"])] = u["version"]
        for did, ch in sorted(by.items()):
            pk = {p: st.deps[did].pk[p][0] for p in st.deps[did].pk}
            pk.update(ch)
            op("scan", {"day": day, "packages": [{"ecosystem": p[0], "package": p[1], "version": t} for p, t in pk.items()]},
               {"deployment_id": did})
        if rnd.random() < .5:
            d = rnd.choice(deps)["deployment_id"]
            p = rnd.choice(pkgs)
            pk = {q: st.deps[d].pk[q][0] for q in st.deps[d].pk}
            pk[p] = rnd.choice(vers[p])
            op("scan", {"day": day, "packages": [{"ecosystem": q[0], "package": q[1], "version": t} for q, t in pk.items()]},
               {"deployment_id": d})
    return bad, plans, shared


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=40)
    ap.add_argument("--days", type=int, default=30)
    a = ap.parse_args()
    allbad, plans, shared = [], 0, 0
    for seed in range(a.seeds):
        b, p, s = run(seed, a.days)
        allbad += b
        plans += p
        shared += s
    for b in allbad[:20]:
        print("FAIL", b)
    print(f"{plans} plans on {a.seeds} random fleets; upgrades riding a shared slot: {shared}; violations: {len(allbad)}")
    print("PASS" if not allbad else "FAIL")
    sys.exit(1 if allbad else 0)


if __name__ == "__main__":
    main()
