"""R3'/R4' (stage 2) under concurrency: plans fired together with scans and changes on the same deployments.

  python checks/plan_atomicity.py [--days 25] [--threads 24]

Starts app/server.py locally on a temp DATA_DIR. Every day, a POST /plans and
--threads concurrent scans/changes on the same deployments are released at the
same instant. Afterwards the journal (one line per committed write, appended in
commit order inside the request) is replayed in-process from the reset
snapshot, and before each committed plan it checks, against exactly the state
that plan committed on top of:
  - R3 and R4 (contract section 12), computed independently of compute_plan;
  - the committed upgrades equal compute_plan on that state (no write landed
    between computing and committing).
Then the replayed state's export must equal the live service's export, and
every request is replayed over HTTP with its key and must return the
identical status and body bytes.
"""
import argparse
import http.client
import json
import os
import random
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "app"))
import core  # noqa: E402
import server  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plan_fuzz  # noqa: E402

PORT = None
FAILS = []


def check(name, ok, detail=""):
    if not ok:
        FAILS.append((name, detail))
        print("FAIL", name, str(detail)[:300])


def req(method, path, body=None, token=None, key=None):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=30)
    h = {}
    if token:
        h["Authorization"] = "Bearer " + token
    if key:
        h["Idempotency-Key"] = key
    c.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=h)
    r = c.getresponse()
    raw = r.read()
    c.close()
    return r.status, raw


def vs(t):
    return "%d.%d.%d" % t


def r3_r4(st, day, slots, ups):
    """Independent R3'/R4' check (contract section P) against State `st`, the state the plan committed on.

    Shares plan_fuzz.check_plan; this fleet is all plain, so it also checks
    the stage-1 count rule: upgrades == min(slots, eligible candidate pairs).
    """
    errs, _ = plan_fuzz.check_plan(st, day, slots, ups)
    cands = 0
    for did, dep in st.deps.items():
        if day % 7 not in dep.wset or dep.frozen(day):
            continue
        for p, (_, r) in dep.pk.items():
            open_advs = [a for a in st.advs_by_pkg.get(p, ()) if (did, a) in st.open]
            gone = st.yanked.get(p, ())
            if any(v > r and v not in gone and any(not core.in_ranges(v, st.advs[a].ranges) for a in open_advs)
                   for v in st.rel.get(p, ())):
                cands += 1
    if len(ups) != min(slots, cands):
        errs.append(("R4 count", len(ups), slots, cands))
    if ups != sorted(ups, key=lambda u: (u["deployment_id"], u["ecosystem"], u["package"])):
        errs.append(("order",))
    return errs


def main():
    global PORT
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=25)
    ap.add_argument("--threads", type=int, default=24)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    rnd = random.Random(a.seed)
    tmp = tempfile.mkdtemp()
    PORT = 19000 + rnd.randint(0, 999)
    proc = subprocess.Popen([sys.executable, os.path.join(HERE, "app", "server.py")],
                            env=dict(os.environ, PORT=str(PORT), DATA_DIR=tmp), stdout=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                if req("GET", "/health")[0] == 200:
                    break
            except OSError:
                time.sleep(0.1)
        n_dep, pkgs = 12, [f"p{i}" for i in range(6)]
        deps = [{"deployment_id": f"d{i}", "team_id": "t1", "criticality": rnd.randint(1, 5),
                 "windows": sorted(rnd.sample(range(7), rnd.randint(2, 5)))} for i in range(n_dep)]
        fx = {"teams": [{"team_id": "t1", "token": "T1"}], "deployments": deps,
              "feed_token": "F", "scanner_token": "S", "ops_token": "O"}
        assert req("POST", "/_test/reset", fx)[0] == 204
        sent = []
        lock = threading.Lock()
        n = [0]

        def w(method, path, body, tok):
            with lock:
                n[0] += 1
                k = f"k{n[0]}"
            s, raw = req(method, path, body, tok, k)
            with lock:
                sent.append((method, path, body, tok, k, s, raw))
            return s, raw

        vers = {p: sorted({(rnd.randint(1, 3), rnd.randint(0, 9), 0) for _ in range(9)}) for p in pkgs}
        for p in pkgs:
            for v in vers[p]:
                w("POST", "/releases", {"package": p, "version": vs(v), "day": 0}, "F")
        for i in range(16):
            p = rnd.choice(pkgs)
            lo, hi = sorted(rnd.sample(vers[p], 2))
            w("POST", "/advisories", {"advisory_id": f"A{i}", "package": p,
                                      "ranges": [{"introduced": vs(lo) if rnd.random() < .7 else None, "fixed": vs(hi)}],
                                      "severity": rnd.randint(1, 100), "likelihood": 1, "day": 0}, "F")
        for d in deps:
            w("POST", f"/deployments/{d['deployment_id']}/scans",
              {"day": 0, "packages": [{"package": p, "version": vs(vers[p][0])} for p in pkgs]}, "S")
        plans = 0
        for day in range(1, a.days + 1):
            gate = threading.Barrier(a.threads + 1)
            out = {}

            def scanner(t, day=day, gate=gate):
                r = random.Random(a.seed * 1000003 + day * 1000 + t)
                did = f"d{r.randrange(n_dep)}"
                gate.wait()
                x = r.random()
                if x < 0.04:
                    p = r.choice(pkgs)
                    w("POST", "/yanks", {"package": p, "version": vs(r.choice(vers[p][1:])), "day": day}, "F")
                elif x < 0.09:
                    lo = day + r.randint(0, 2)
                    w("POST", "/freezes", {"deployment_id": did, "from": lo, "until": lo + r.randint(0, 3),
                                           "day": day}, "O")
                elif x < 0.8:
                    body = {"day": day, "packages": [{"package": p, "version": vs(r.choice(vers[p]))}
                                                     for p in r.sample(pkgs, r.randint(3, 6))]}
                    w("POST", f"/deployments/{did}/scans", body, "S")
                else:
                    w("POST", f"/deployments/{did}/changes",
                      {"day": day, "windows": sorted(r.sample(range(7), r.randint(1, 4)))}, "O")

            def planner(day=day, gate=gate):
                gate.wait()
                out["plan"] = w("POST", "/plans", {"day": day, "slots": rnd.randint(3, 20)}, "O")

            ths = [threading.Thread(target=scanner, args=(t,)) for t in range(a.threads - 1)]
            ths.append(threading.Thread(target=planner))
            ths.append(threading.Thread(target=scanner, args=(a.threads,)))
            for t in ths:
                t.start()
            for t in ths:
                t.join()
            plans += out["plan"][0] == 201
        check("every daily plan accepted", plans == a.days, plans)
        live = req("GET", "/_test/export")[1]

        # replay the journal in commit order from the reset snapshot
        snap = json.loads(open(os.path.join(tmp, "snapshot.json"), "rb").read())
        st = core.State.from_doc(snap["doc"])
        checked = 0
        plan_seen, before, after = set(), 0, 0
        for raw in open(os.path.join(tmp, "journal.log"), "rb").read().split(b"\n"):
            if not raw.strip():
                continue
            e = json.loads(raw)
            if e["g"] != snap["gen"]:
                continue
            if e["n"] == "plan" and e["s"] == 201:
                day, slots = e["b"]["day"], e["b"]["slots"]
                errs = r3_r4(st, day, slots, e["x"])
                check(f"R3/R4 day {day}", not errs, errs)
                check(f"plan day {day} equals compute_plan on its commit state", st.compute_plan(day, slots) == e["x"])
                checked += 1
            elif e["n"] in ("scan", "change", "yank", "freeze") and e["b"]["day"] > 0:
                if e["b"]["day"] in plan_seen:
                    after += 1
                else:
                    before += 1
            if e["n"] == "plan" and e["s"] == 201:
                plan_seen.add(e["b"]["day"])
            server.replay_entry(st, e)
        check("plans checked from the journal", checked == a.days, checked)
        check("journal replay reproduces the live export", st.export_bytes() == live)
        same = sum(1 for (m, p, b, t, k, s, raw) in sent if req(m, p, b, t, k) == (s, raw))
        check("every request replays with identical status and body", same == len(sent), (same, len(sent)))
        n_scan = sum(1 for x in sent if x[1].endswith("/scans") and x[2]["day"] > 0)
        n_yank = sum(1 for x in sent if x[1] == "/yanks" and x[5] == 200)
        n_frz = sum(1 for x in sent if x[1] == "/freezes" and x[5] == 201)
        check("yanks and freezes raced with plans", n_yank > 0 and n_frz > 0, (n_yank, n_frz))
        print(f"days {a.days}, concurrent writers per day {a.threads}, post-setup scans {n_scan}, "
              f"yanks {n_yank}, freezes {n_frz}, plans checked {checked}, requests replayed {len(sent)}; same-day scans/changes committed "
              f"before the plan {before}, after it {after}")
        check("plans interleaved with same-day writes", before > 0 and after > 0, (before, after))
    finally:
        proc.terminate()
        proc.wait()
    print("PASS" if not FAILS else f"FAIL {len(FAILS)}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
