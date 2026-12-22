"""Builder's own stage-3 checks, written from stage-3/ledger.md and contract.md (not the shipped tests).

  python checks/check_stage3.py --spawn
  python checks/check_stage3.py --base http://127.0.0.1:8080 [--days 40] [--seed 1]

Over HTTP:
  S3-03..S3-05  requires: valid lists 0-10, every refusal of the ledger, echo as written
  S3-06..S3-08  via: spec example, chain, cycle, unrequired, diamond, broken requirement,
                requirement on a package not run, rescan changes via
  S3-09..S3-11  the spec example plan with slots 3 and 2
  S3-14         as_of syntax, range and check order on the three endpoints
  S3-15..S3-18  a random mixed-ecosystem history with requirements, closes and reopens,
                exploits, changes, rescans and plans: every day's GET /exposures (all pages,
                ops and a team, with ecosystem / deployment_id filters), GET /summary and
                GET /deployments/{id} are kept as bytes while that day is the highest; later
                every as_of=d answer must be those bytes, and as_of=highest must equal no as_of
  S3-19/S3-22   the same after export -> reset -> import; the floor stays 0; reset clears
                the history (as_of below the new highest -> 422 only when out of range)
"""
import argparse
import http.client
import json
import os
import random
import subprocess
import sys
import tempfile
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_api as A  # noqa: E402

req, check, expect = A.req, A.check, A.expect
F, S, O, T1, T2 = "tok-feed", "tok-scan", "tok-ops", "tok-t1", "tok-t2"
ALL = [0, 1, 2, 3, 4, 5, 6]
FIX = {"teams": [{"team_id": "t1", "token": T1}, {"team_id": "t2", "token": T2}],
       "deployments": [{"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": ALL},
                       {"deployment_id": "d2", "team_id": "t1", "criticality": 2, "windows": ALL},
                       {"deployment_id": "d3", "team_id": "t2", "criticality": 4, "windows": ALL},
                       {"deployment_id": "d4", "team_id": "t2", "criticality": 1, "windows": [2, 5]}],
       "feed_token": F, "scanner_token": S, "ops_token": O}


def raw(method, path, tok=None, body=None):
    u = urllib.parse.urlparse(A.BASE)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=60)
    h = {}
    if tok:
        h["Authorization"] = "Bearer " + tok
    data = None
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    b = r.read()
    c.close()
    return r.status, b


def post(path, body, tok, key=None):
    return req("POST", path, body, token=tok, key=key or A.k())


def reset(fix=FIX):
    s, _ = req("POST", "/_test/reset", fix)
    assert s == 204


NO = object()


def rel(pkg, v, day=0, eco=None, requires=NO):
    b = {"package": pkg, "version": v, "day": day}
    if eco is not None:
        b["ecosystem"] = eco
    if requires is not NO:
        b["requires"] = requires
    return post("/releases", b, F)


def rq(pkg, lo, hi):
    return {"package": pkg, "range": {"introduced": lo, "fixed": hi}}


def scan(did, day, pk, eco=None):
    return post(f"/deployments/{did}/scans", {"day": day, "packages": [
        dict({"package": p, "version": v}, **({"ecosystem": eco} if eco else {})) for p, v in pk.items()]}, S)


def adv(aid, pkg, lo, hi, day, eco=None, sev=50):
    b = {"advisory_id": aid, "package": pkg, "ranges": [{"introduced": lo, "fixed": hi}], "severity": sev,
         "likelihood": 1, "day": day}
    if eco:
        b["ecosystem"] = eco
    return post("/advisories", b, F)


# ---------------------------------------------------------------- S3-03..S3-05

def t_requires():
    reset()
    o = expect("release without requires", rel("libz", "1.0.0"), 201)
    check("requires [] when absent (after day)", list(o["release"]) == ["ecosystem", "package", "version", "day", "requires"]
          and o["release"]["requires"] == [], o)
    o = expect("release requires []", rel("libz", "1.0.1", requires=[]), 201)
    check("requires [] echoed", o["release"]["requires"] == [], o)
    ten = [rq(f"p{i}", None, None) for i in range(10)]
    o = expect("10 requirements", rel("app", "1.0.0", requires=ten), 201)
    check("10 echoed in order", o["release"]["requires"] == ten, o)
    o = expect("heron bounds as written", rel("app", "2.0", eco="heron", requires=[rq("libz", "2.0", "3.0.0")]), 201)
    check("heron 2.0 stays 2.0", o["release"]["requires"] == [rq("libz", "2.0", "3.0.0")], o)
    o = expect("requirement on a package with no release", rel("app", "1.1.0", requires=[rq("nothing-yet", "1.0.0", None)]), 201)
    bads = {
        "null": None, "object": {"package": "libz"}, "string": "libz", "11 items": [rq(f"p{i}", None, None) for i in range(11)],
        "missing range": [{"package": "libz"}], "missing package": [{"range": {"introduced": None, "fixed": None}}],
        "extra key": [dict(rq("libz", None, None), note=1)],
        "ecosystem key": [dict(rq("libz", None, None), ecosystem="plain")],
        "bad package name": [rq("Libz", None, None)], "package not a string": [{"package": 3, "range": {"introduced": None, "fixed": None}}],
        "range missing fixed": [{"package": "libz", "range": {"introduced": None}}],
        "range missing introduced": [{"package": "libz", "range": {"fixed": None}}],
        "range extra key": [{"package": "libz", "range": {"introduced": None, "fixed": None, "x": 1}}],
        "range not an object": [{"package": "libz", "range": None}],
        "bound invalid in plain": [rq("libz", "1.0", None)],
        "bound too long": [rq("libz", "1." + "0" * 70 + ".0", None)],
        "introduced not older": [rq("libz", "2.0.0", "2.0.0")],
        "introduced newer": [rq("libz", "2.0.0", "1.0.0")],
        "own package": [rq("app", None, None)],
        "same package twice": [rq("libz", None, None), rq("libz", "1.0.0", None)],
        "item not an object": ["libz"],
    }
    for name, r in bads.items():
        expect(f"requires {name} -> 422", rel("app", "3.0.0", requires=r), 422, "validation_failed")
    expect("heron bound invalid in heron", rel("app", "3.0", eco="heron", requires=[rq("libz", "1.0.0-rc.1", None)]), 422,
           "validation_failed")
    expect("wren bound fine in wren", rel("app", "3.0.0", eco="wren", requires=[rq("libz", "1.0.0-rc.1", None)]), 201)
    expect("already released still 409 (state check)", rel("libz", "1.0.0", day=1), 409, "already_released")


# ---------------------------------------------------------------- S3-06..S3-11

def t_via():
    reset()
    below = [rq("libz", None, "1.1.0")]
    rel("libz", "1.0.0")
    rel("api", "1.0.0", requires=below)
    rel("worker", "1.0.0", requires=below)
    rel("api", "2.0.0", requires=[rq("libz", "1.1.0", None)])
    rel("worker", "2.0.0", requires=[rq("libz", "1.1.0", "2.0.0")])
    rel("libz", "1.1.0")
    rel("libz", "2.0.0")
    rel("api", "1.5.0")                       # requires nothing
    rel("a", "1.0.0", requires=[rq("b", None, None), rq("c", None, None)])
    rel("b", "1.0.0", requires=[rq("d", None, None)])
    rel("c", "1.0.0", requires=[rq("d", None, None)])
    rel("d", "1.0.0")
    rel("x", "1.0.0", requires=[rq("y", None, None)])
    rel("y", "1.0.0", requires=[rq("x", None, None)])
    rel("solo", "1.0.0", requires=[rq("ghost", None, None)])
    rel("lib2", "1.0.0")
    rel("brk", "1.0.0", requires=[rq("lib2", "5.0.0", None)])   # never holds: still an edge
    scan("d1", 1, {"libz": "1.0.0", "api": "1.0.0", "worker": "1.0.0"})
    scan("d2", 1, {"a": "1.0.0", "b": "1.0.0", "c": "1.0.0", "d": "1.0.0", "x": "1.0.0", "y": "1.0.0",
                   "solo": "1.0.0", "lib2": "1.0.0", "brk": "1.0.0"})
    for aid, p in (("A1", "libz"), ("AD", "d"), ("AB", "b"), ("AA", "a"), ("AX", "x"), ("AS", "solo"), ("AL", "lib2")):
        adv(aid, p, None, None, 2)
    o = expect("exposures", req("GET", "/exposures", token=O), 200)
    via = {(e["deployment_id"], e["advisory_id"]): e["via"] for e in o["exposures"]}
    check("via placed after version", list(o["exposures"][0])[:6] == ["deployment_id", "advisory_id", "ecosystem",
                                                                      "package", "version", "via"], o["exposures"][0])
    check("spec example: libz via [api, worker]", via[("d1", "A1")] == ["api", "worker"], via)
    check("diamond: d via [a]", via[("d2", "AD")] == ["a"], via)
    check("chain: b via [a]", via[("d2", "AB")] == ["a"], via)
    check("top-level a via [a]", via[("d2", "AA")] == ["a"], via)
    check("cycle x <-> y: []", via[("d2", "AX")] == [], via)
    check("requirement on a package not run adds no edge: solo via [solo]", via[("d2", "AS")] == ["solo"], via)
    check("broken requirement still an edge: lib2 via [brk]", via[("d2", "AL")] == ["brk"], via)
    # S3-08: rescan api to a version that requires nothing
    scan("d1", 3, {"libz": "1.0.0", "api": "1.5.0", "worker": "1.0.0"})
    o = expect("exposures d1", req("GET", "/exposures?deployment_id=d1", token=O), 200)
    check("rescan to api 1.5.0 (requires nothing): libz via [worker]", o["exposures"][0]["via"] == ["worker"], o)
    o = expect("team sees via too", req("GET", "/exposures", token=T1), 200)
    check("team exposures carry via", all("via" in e for e in o["exposures"]), o)


def t_spec_example():
    for slots, want in ((3, [("api", "2.0.0"), ("libz", "1.1.0"), ("worker", "2.0.0")]), (2, [])):
        reset()
        below = [rq("libz", None, "1.1.0")]
        rel("libz", "1.0.0")
        rel("api", "1.0.0", requires=below)
        rel("worker", "1.0.0", requires=below)
        rel("api", "2.0.0", requires=[rq("libz", "1.1.0", None)])
        rel("worker", "2.0.0", requires=[rq("libz", "1.1.0", "2.0.0")])
        rel("libz", "1.1.0")
        rel("libz", "2.0.0")
        scan("d1", 1, {"libz": "1.0.0", "api": "1.0.0", "worker": "1.0.0"})
        adv("A1", "libz", None, "1.1.0", 1)
        o = expect(f"spec example plan slots {slots}", post("/plans", {"day": 2, "slots": slots}, O), 201)
        got = sorted((u["package"], u["version"]) for u in o["plan"]["upgrades"])
        check(f"spec example slots {slots}: {want}", got == want and all(u["deployment_id"] == "d1"
                                                                          for u in o["plan"]["upgrades"]), o)


# ---------------------------------------------------------------- S3-14

def t_asof_errors():
    reset()
    rel("libz", "1.0.0")
    scan("d1", 3, {"libz": "1.0.0"})
    adv("A1", "libz", None, None, 5)
    for v in ("-1", "abc", "1.5", "", "6", "+1", "%201", "1e1", "99999999999999999999", "%EF%BC%91"):
        expect(f"exposures as_of={v!r}", req("GET", f"/exposures?as_of={v}", token=O), 422, "validation_failed")
        expect(f"summary as_of={v!r}", req("GET", f"/summary?as_of={v}", token=O), 422, "validation_failed")
        expect(f"deployment as_of={v!r}", req("GET", f"/deployments/d1?as_of={v}", token=O), 422, "validation_failed")
    for v in ("0", "5", "05", "3"):
        expect(f"as_of={v} ok", req("GET", f"/exposures?as_of={v}", token=O), 200)
    expect("limit checked before as_of", req("GET", "/exposures?limit=0&as_of=x", token=O), 422, "validation_failed")
    expect("as_of before deployment_id 404", req("GET", "/exposures?deployment_id=unknown&as_of=x", token=O), 422,
           "validation_failed")
    expect("deployment_id 404 with good as_of", req("GET", "/exposures?deployment_id=unknown&as_of=1", token=O), 404,
           "not_found")
    expect("path 404 before as_of", req("GET", "/deployments/unknown?as_of=x", token=O), 404, "not_found")
    expect("other team's deployment 404 before as_of", req("GET", "/deployments/d3?as_of=x", token=T1), 404, "not_found")
    expect("token first", req("GET", "/summary?as_of=x"), 401, "unauthenticated")
    expect("permission first", req("GET", "/summary?as_of=x", token=T1), 403, "forbidden")
    o = expect("deployment as_of before the first scan", req("GET", "/deployments/d1?as_of=2", token=O), 200)
    check("packages [] and last_scan_day null before the first scan",
          o["deployment"]["packages"] == [] and o["deployment"]["last_scan_day"] is None, o)
    o = expect("exposures as_of 4", req("GET", "/exposures?as_of=4", token=O), 200)
    check("no exposure before its advisory", o == {"exposures": [], "has_more": False}, o)
    o = expect("summary as_of 4", req("GET", "/summary?as_of=4", token=O), 200)
    check("summary as_of day", o == {"day": 4, "open_exposures": 0, "overdue": 0, "exploited_open": 0, "risk": 0}, o)


# ---------------------------------------------------------------- S3-15..S3-19, S3-22

def snapshot(days_pages, tokens, dids):
    """Every read of the current state, as bytes: {(path): bytes}."""
    out = {}
    for tok in tokens:
        for q in ("", "&ecosystem=wren", "&ecosystem=plain"):
            after, n = None, 0
            while True:
                path = "/exposures?limit=7" + q + (f"&after={after}" if after else "")
                s, b = raw("GET", path, tok)
                assert s == 200, (path, s, b)
                out[(tok, path)] = b
                o = json.loads(b)
                if not o["has_more"]:
                    break
                e = o["exposures"][-1]
                after = f"{e['deployment_id']}/{e['advisory_id']}"
                n += 1
        for did in dids:
            path = f"/exposures?deployment_id={did}"
            s, b = raw("GET", path, tok)
            if s == 200:
                out[(tok, path)] = b
    s, b = raw("GET", "/summary", O)
    out[(O, "/summary")] = b
    for did in dids:
        s, b = raw("GET", f"/deployments/{did}", O)
        out[(O, f"/deployments/{did}")] = b
    return out


def with_asof(path, d):
    return path + ("&" if "?" in path else "?") + f"as_of={d}"


def history(seed, days):
    rnd = random.Random(seed)
    reset()
    pkgs = [("plain", "libz"), ("plain", "api"), ("plain", "core"), ("wren", "libz"), ("wren", "app"), ("wren", "ui")]
    vers = {p: [f"1.{i}.0" for i in range(6)] for p in pkgs}
    for p in pkgs:
        for i, v in enumerate(vers[p]):
            same = [q for q in pkgs if q[0] == p[0] and q != p]
            r = NO
            if rnd.random() < .5:
                q = rnd.choice(same)
                lo = rnd.randrange(0, 4)
                r = [rq(q[1], vers[q][lo], vers[q][lo + 2] if rnd.random() < .6 else None)]
            expect("release", rel(p[1], v, 0, p[0], r), 201)
    dids = ["d1", "d2", "d3", "d4"]
    snaps = {}
    aid = 0
    for day in range(days):
        for _ in range(rnd.randint(0, 3)):
            kind = rnd.random()
            if kind < .35:
                did = rnd.choice(dids)
                sel = rnd.sample(pkgs, rnd.randint(1, 5))
                body = {"day": day, "packages": [{"ecosystem": p[0], "package": p[1], "version": rnd.choice(vers[p])}
                                                 for p in sel]}
                expect("scan", post(f"/deployments/{did}/scans", body, S), 200)
            elif kind < .55:
                p = rnd.choice(pkgs)
                a, b = sorted(rnd.sample(range(6), 2))
                expect("advisory", post("/advisories", {"advisory_id": f"A{aid:03d}", "ecosystem": p[0], "package": p[1],
                       "ranges": [{"introduced": vers[p][a] if rnd.random() < .7 else None, "fixed": vers[p][b]}],
                       "severity": rnd.choice([10, 50, 75, 95]), "likelihood": 1, "day": day}, F), 201)
                aid += 1
            elif kind < .65 and aid:
                s, _ = post(f"/advisories/A{rnd.randrange(aid):03d}/exploited", {"day": day}, F)
                check("exploited", s in (200, 409))
            elif kind < .75:
                did = rnd.choice(dids)
                body = {"day": day}
                if rnd.random() < .5:
                    body["criticality"] = rnd.randint(1, 5)
                else:
                    body["windows"] = sorted(rnd.sample(range(7), rnd.randint(1, 4)))
                expect("change", post(f"/deployments/{did}/changes", body, O), 200)
            elif kind < .85:
                p = rnd.choice(pkgs)
                s, _ = post("/yanks", {"ecosystem": p[0], "package": p[1], "version": rnd.choice(vers[p]), "day": day}, F)
            else:
                s, o = post("/plans", {"day": day, "slots": rnd.randint(0, 4)}, O)
                check("plan 201 or already_planned", s in (201, 409), (s, o))
                o = o if s == 201 else None
                by = {}
                for u in (o or {}).get("plan", {}).get("upgrades", []):
                    by.setdefault(u["deployment_id"], []).append(u)
                for did, us in by.items():
                    _, d = req("GET", f"/deployments/{did}", token=O)
                    pk = {(x["ecosystem"], x["package"]): x["version"] for x in d["deployment"]["packages"]}
                    for u in us:
                        pk[(u["ecosystem"], u["package"])] = u["version"]
                    post(f"/deployments/{did}/scans", {"day": day, "packages": [
                        {"ecosystem": p[0], "package": p[1], "version": v} for p, v in pk.items()]}, S)
        # snapshot only the days that were accepted (then the highest day is that day)
        s, b = raw("GET", "/summary", O)
        if json.loads(b)["day"] == day:
            snaps[day] = snapshot(None, [O, T1, T2], dids)
    return snaps


def compare(snaps, label, live_day):
    bad = 0
    n = 0
    for d, sn in snaps.items():
        for (tok, path), b in sn.items():
            s, b2 = raw("GET", with_asof(path, d), tok)
            n += 1
            if s != 200 or b2 != b:
                bad += 1
                if bad <= 5:
                    print(f"  {label}: day {d} {path} as {tok}: {s} {b2[:200]!r} != {b[:200]!r}")
    check(f"{label}: {n} as_of reads equal to the day's snapshot", bad == 0, f"{bad} differ")
    # as_of = highest gives the same bytes as no as_of
    eq = 0
    for (tok, path) in snaps[max(snaps)]:
        s1, b1 = raw("GET", path, tok)
        s2, b2 = raw("GET", with_asof(path, live_day), tok)
        eq += (s1, b1) != (s2, b2)
    check(f"{label}: as_of=highest is byte-identical to no as_of", eq == 0, eq)


def t_asof_history(seed, days):
    snaps = history(seed, days)
    hi = json.loads(raw("GET", "/summary", O)[1])["day"]
    check("history days snapshotted", len(snaps) >= days // 2, len(snaps))
    compare(snaps, "live", hi)
    s, doc = raw("GET", "/_test/export")
    check("export", s == 200)
    reset()
    o = expect("as_of 1 after reset -> 422 (history cleared, highest 0)", req("GET", "/summary?as_of=1", token=O), 422,
               "validation_failed")
    s, _ = raw("POST", "/_test/import", body=doc)
    check("import 204", s == 204, s)
    compare(snaps, "after export/reset/import", hi)
    s, doc2 = raw("GET", "/_test/export")
    check("re-export byte-identical", doc2 == doc)
    o = expect("floor stays 0 on a stage-3 round trip", req("GET", "/summary?as_of=0", token=O), 200)
    # edited document refused, state unchanged
    bad = doc.replace(b'"floor":0', b'"floor":1')
    s, _ = raw("POST", "/_test/import", body=bad)
    check("edited floor refused", s == 422, s)
    s, doc3 = raw("GET", "/_test/export")
    check("state unchanged after refusal", doc3 == doc)
    return snaps, hi


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base")
    ap.add_argument("--spawn", action="store_true")
    ap.add_argument("--days", type=int, default=40)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    proc = None
    if a.spawn:
        tmp = tempfile.mkdtemp()
        port = 18000 + random.randint(0, 999)
        proc = subprocess.Popen([sys.executable, A.APP], env=dict(os.environ, PORT=str(port), DATA_DIR=tmp),
                                stdout=subprocess.DEVNULL)
        A.BASE = f"http://127.0.0.1:{port}"
        for _ in range(100):
            try:
                if req("GET", "/health")[0] == 200:
                    break
            except OSError:
                time.sleep(0.1)
    else:
        A.BASE = a.base
    try:
        for t in (t_requires, t_via, t_spec_example, t_asof_errors):
            t()
            print(f"ran {t.__name__}")
        t_asof_history(a.seed, a.days)
        print("ran t_asof_history")
    finally:
        if proc:
            proc.terminate()
            proc.wait()
    print(f"{A.COUNT - A.FAILS}/{A.COUNT} checks passed")
    sys.exit(1 if A.FAILS else 0)


if __name__ == "__main__":
    main()
