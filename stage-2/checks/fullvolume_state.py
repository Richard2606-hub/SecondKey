"""Build, in process, an export shaped like the full-volume import trial of
stage-2 FAIL 1 (as Checker described it, not their instrument): 20 teams, 300
deployments, 100 package identities (package i in ecosystem i mod 4), 30
releases each (3000), 600 advisories (6 per package, all holding), 30 packages
per deployment (54000 open exposures), one yank and two freezes on day 0, then
N daily plans at slots 1000, never applied. Optional idempotency keys on the
plans (stored by reference) and on every release (stored text).

  py -3.12 checks/fullvolume_state.py --out <file> [--days 180] [--idem]
then time it with  py -3.12 checks/import_profile.py --load <file>

--stage1 <stage-1 app dir> builds the same world, all plain and without yanks
or freezes, with the stage-1-pass code: a stage-1 export at full volume.
"""
import argparse
import os
import random
import sys
import time

STAGE1 = sys.argv[sys.argv.index("--stage1") + 1] if "--stage1" in sys.argv else None
sys.path.insert(0, STAGE1 or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
import core  # noqa: E402
from core import State  # noqa: E402

if STAGE1:
    ECOS = ("plain",) * 4

    def vkey(eco, t):
        return tuple(int(x) for x in t.split("."))
else:
    import versions  # noqa: E402
    ECOS = versions.ECOSYSTEMS  # plain, wren, heron, crane
    vkey = versions.parse


def eco_field(eco):
    return {} if STAGE1 else {"ecosystem": eco}


def vtext(eco, i):
    if eco == "plain":
        return f"1.{i}.0"
    if eco == "wren":
        return f"2.{i}.0" if i % 3 else f"2.{i}.0-rc.{i}"
    if eco == "heron":
        return f"3.{i}"
    return f"4.{i}.0.1"


def build(days, idem, seed=0):
    rnd = random.Random(seed)
    teams = [{"team_id": f"team-{i:02d}", "token": f"tok-team-{i:02d}"} for i in range(20)]
    deps = [{"deployment_id": f"dep-{i:03d}", "team_id": teams[i % 20]["team_id"],
             "criticality": 1 + i % 5, "windows": sorted({i % 7, (i * 3) % 7})} for i in range(300)]
    st = State.from_fixture(core.validate_reset({"teams": teams, "deployments": deps, "feed_token": "feed-tok",
                                                  "scanner_token": "scan-tok", "ops_token": "ops-tok"}))
    pkgs = [(ECOS[i % 4], f"p{i:03d}") for i in range(100)]
    vers = {}
    n = 0
    for p in pkgs:
        vs = [vtext(p[0], i) for i in range(30)]
        vs.sort(key=lambda t, e=p[0]: vkey(e, t))
        vers[p] = vs
        for v in vs:
            body = dict(eco_field(p[0]), package=p[1], version=v, day=0)
            s, o, _ = st.run_op("release", core.validate_release(body), {})
            assert s == 201, o
            if idem:
                st.put_idem("feed", f"rel-{n}", "POST", "/releases", core.canon(body), s, core.canon(o), None)
            n += 1
    for i in range(600):
        p = pkgs[i % 100]
        lo, hi = rnd.randrange(0, 5), rnd.randrange(20, 30)
        body = {"advisory_id": f"ADV-{i:04d}", **eco_field(p[0]), "package": p[1],
                "ranges": [{"introduced": None if i % 2 else vers[p][0], "fixed": vers[p][hi]}],
                "severity": rnd.randint(1, 100), "likelihood": rnd.randint(0, 1000), "day": 0}
        s, o, _ = st.run_op("advisory", core.validate_advisory(body), {})
        assert s == 201, o
    for i, d in enumerate(deps):
        ps = rnd.sample(pkgs, 30)
        body = {"day": 0, "packages": [{**eco_field(p[0]), "package": p[1], "version": vers[p][rnd.randrange(0, 5) if
                                        p[0] == "plain" else rnd.randrange(0, 2)]} for p in ps]}
        s, o, _ = st.run_op("scan", core.validate_scan(body), {"deployment_id": d["deployment_id"]})
        assert s == 200, o
    for did in () if STAGE1 else ("dep-007", "dep-123"):
        s, o, _ = st.run_op("freeze", core.validate_freeze({"deployment_id": did, "from": 0, "until": 30,
                                                            "day": 0}), {"team": None})
        assert s in (200, 201), o
    p = pkgs[1]
    if STAGE1:
        return plans(st, days, idem)
    s, o, _ = st.run_op("yank", core.validate_yank({"ecosystem": p[0], "package": p[1],
                                                    "version": vers[p][29], "day": 0}), {})
    assert s == 200, o
    return plans(st, days, idem)


def plans(st, days, idem):
    ups = 0
    for day in range(days):
        s, o, _ = st.run_op("plan", {"day": day, "slots": 1000}, {})
        assert s == 201, o
        ups += len(o["plan"]["upgrades"])
        if idem:
            st.put_idem("ops", f"plan-{day}", "POST", "/plans", core.canon({"day": day, "slots": 1000}), 201,
                        st.plan_response_text(day), day)
    return st, ups


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--days", type=int, default=180)
    ap.add_argument("--idem", action="store_true")
    ap.add_argument("--stage1", help="stage-1-pass app directory")
    a = ap.parse_args()
    t = time.perf_counter()
    st, ups = build(a.days, a.idem)
    raw = st.export_bytes()
    with open(a.out, "wb") as f:
        f.write(raw)
    print(f"built in {time.perf_counter() - t:.1f}s: deps {len(st.deps)} releases {len(st.releases)} "
          f"advisories {len(st.advs)} open {len(st.open)} plans {len(st.plans)} upgrades {ups} "
          f"export {len(raw) / 1e6:.1f} MB -> {a.out}")


if __name__ == "__main__":
    main()
