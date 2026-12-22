"""Builder's own stage-2 checks (stage-3 shapes: releases carry requires, exposures via, export version 3), written from stage-2/ledger.md and contract.md (not the shipped tests).

  python checks/check_stage2.py --spawn
  python checks/check_stage2.py --base http://127.0.0.1:8080

Covers S2-03..S2-08, S2-13..S2-17, S2-19..S2-23, S2-25 over HTTP. Version tables
(S2-09..S2-12) are in check_versions.py; R3'/R4' fuzz on random mixed fleets is
plan_fuzz.py.
"""
import argparse
import os
import random
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_api as A  # noqa: E402  (same helpers: req, check, expect, k)

req, check, expect = A.req, A.check, A.expect
F, S, O, T1, T2 = "tok-feed", "tok-scan", "tok-ops", "tok-t1", "tok-t2"
FIX = {"teams": [{"team_id": "t1", "token": T1}, {"team_id": "t2", "token": T2}],
       "deployments": [{"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 1, 2, 3, 4, 5, 6]},
                       {"deployment_id": "d2", "team_id": "t1", "criticality": 2, "windows": [0, 1, 2, 3, 4, 5, 6]},
                       {"deployment_id": "d3", "team_id": "t2", "criticality": 4, "windows": [0, 1, 2, 3, 4, 5, 6]},
                       {"deployment_id": "d4", "team_id": "t2", "criticality": 1, "windows": [2]}],
       "feed_token": F, "scanner_token": S, "ops_token": O}


def post(path, body, tok, key=None):
    return req("POST", path, body, token=tok, key=key or A.k())


def reset():
    s, _ = req("POST", "/_test/reset", FIX)
    assert s == 204


def rel(eco, pkg, v, day=0):
    b = {"package": pkg, "version": v, "day": day}
    if eco is not None:
        b["ecosystem"] = eco
    return post("/releases", b, F)


def t_ecosystems():
    reset()
    o = expect("release default plain", rel(None, "libz", "1.0.0"), 201)
    check("release shape", o == {"release": {"ecosystem": "plain", "package": "libz", "version": "1.0.0", "day": 0, "requires": []}}, o)
    o = expect("heron libz 2.0", rel("heron", "libz", "2.0"), 201)
    check("heron release shape", o == {"release": {"ecosystem": "heron", "package": "libz", "version": "2.0", "day": 0, "requires": []}}, o)
    expect("crane libz 2.0 independent", rel("crane", "libz", "2.0"), 201)
    for bad in ("npm", "", None, 3, "Plain", ["heron"]):
        expect(f"release ecosystem {bad!r}", post("/releases", {"ecosystem": bad, "package": "x", "version": "1.0.0", "day": 0}, F), 422, "validation_failed")
        expect(f"advisory ecosystem {bad!r}", post("/advisories", {"advisory_id": "Ax", "ecosystem": bad, "package": "x",
               "ranges": [{"introduced": None, "fixed": None}], "severity": 1, "likelihood": 1, "day": 0}, F), 422, "validation_failed")
        expect(f"yank ecosystem {bad!r}", post("/yanks", {"ecosystem": bad, "package": "libz", "version": "1.0.0", "day": 0}, F), 422, "validation_failed")
        expect(f"scan entry ecosystem {bad!r}", post("/deployments/d1/scans", {"day": 0, "packages": [
            {"ecosystem": bad, "package": "libz", "version": "1.0.0"}]}, S), 422, "validation_failed")
    # an advisory on heron libz opens nothing on crane libz
    o = expect("scan mixed", post("/deployments/d1/scans", {"day": 1, "packages": [
        {"ecosystem": "crane", "package": "libz", "version": "2.0"}, {"package": "libz", "version": "1.0.0"},
        {"ecosystem": "heron", "package": "libz", "version": "2.0.0"}]}, S), 200)
    check("packages ordered by ecosystem then name, text as scanned", o["deployment"]["packages"] == [
        {"ecosystem": "crane", "package": "libz", "version": "2.0"},
        {"ecosystem": "heron", "package": "libz", "version": "2.0.0"},
        {"ecosystem": "plain", "package": "libz", "version": "1.0.0"}], o)
    expect("same package twice in one ecosystem", post("/deployments/d2/scans", {"day": 1, "packages": [
        {"ecosystem": "heron", "package": "libz", "version": "2.0"}, {"ecosystem": "heron", "package": "libz", "version": "2.0.0"}]}, S),
        422, "validation_failed")
    o = expect("heron advisory", post("/advisories", {"advisory_id": "H1", "ecosystem": "heron", "package": "libz",
               "ranges": [{"introduced": None, "fixed": "3.0"}], "severity": 80, "likelihood": 5, "day": 2}, F), 201)
    check("advisory shape", o == {"advisory": {"advisory_id": "H1", "ecosystem": "heron", "package": "libz",
          "ranges": [{"introduced": None, "fixed": "3.0"}], "severity": 80, "likelihood": 5, "published_day": 2,
          "exploited_day": None}}, o)
    o = expect("exposures", req("GET", "/exposures", token=O), 200)
    check("only heron libz exposed, version as scanned", o == {"exposures": [
        {"deployment_id": "d1", "advisory_id": "H1", "ecosystem": "heron", "package": "libz", "version": "2.0.0",
         "via": ["libz"], "opened_day": 2, "fix_by": 32, "exploited": False, "overdue": False}], "has_more": False}, o)
    for e, n in (("heron", 1), ("crane", 0), ("plain", 0), ("wren", 0)):
        o = expect(f"filter {e}", req("GET", f"/exposures?ecosystem={e}", token=O), 200)
        check(f"filter {e} count", len(o["exposures"]) == n, o)
    for bad in ("npm", "", "HERON"):
        expect(f"filter {bad!r} 422", req("GET", f"/exposures?ecosystem={bad}", token=O), 422, "validation_failed")
    expect("filter checked before deployment 404", req("GET", "/exposures?ecosystem=npm&deployment_id=nope", token=O),
           422, "validation_failed")
    expect("valid filter then deployment 404", req("GET", "/exposures?ecosystem=heron&deployment_id=nope", token=O), 404, "not_found")
    # paging with a filter
    post("/releases", {"ecosystem": "wren", "package": "w", "version": "1.0.0", "day": 2}, F)
    for d in ("d2", "d3"):
        post(f"/deployments/{d}/scans", {"day": 2, "packages": [{"ecosystem": "heron", "package": "libz", "version": "2"},
                                                                  {"ecosystem": "wren", "package": "w", "version": "1.0.0"}]}, S)
    post("/advisories", {"advisory_id": "W1", "ecosystem": "wren", "package": "w", "ranges": [{"introduced": None, "fixed": None}],
                         "severity": 10, "likelihood": 1, "day": 2}, F)
    o1 = req("GET", "/exposures?ecosystem=heron&limit=2", token=O)[1]
    o2 = req("GET", "/exposures?ecosystem=heron&limit=2&after=" + o1["exposures"][-1]["deployment_id"] + "/"
             + o1["exposures"][-1]["advisory_id"], token=O)[1]
    ids = [(x["deployment_id"], x["advisory_id"]) for x in o1["exposures"] + o2["exposures"]]
    check("filtered paging", ids == [("d1", "H1"), ("d2", "H1"), ("d3", "H1")] and o1["has_more"] and not o2["has_more"], (o1, o2))
    o = req("GET", "/exposures", token=T2)[1]
    check("team sees own only, all ecosystems", [(x["deployment_id"], x["ecosystem"]) for x in o["exposures"]] ==
          [("d3", "heron"), ("d3", "wren")], o)


def t_versions_http():
    reset()
    for eco, bad in (("plain", "1.0"), ("wren", "1.0.0-01"), ("heron", "1.0a1.post1"), ("crane", "1.0-"),
                     ("heron", "1." * 32 + "1"), ("crane", "1" * 65)):
        expect(f"release bad {eco} {bad[:12]}", rel(eco, "p", bad), 422, "validation_failed")
        expect(f"range bad {eco} {bad[:12]}", post("/advisories", {"advisory_id": "B1", "ecosystem": eco, "package": "p",
               "ranges": [{"introduced": bad, "fixed": None}], "severity": 1, "likelihood": 1, "day": 0}, F), 422, "validation_failed")
        expect(f"scan bad {eco} {bad[:12]}", post("/deployments/d1/scans", {"day": 0, "packages": [
            {"ecosystem": eco, "package": "p", "version": bad}]}, S), 422, "validation_failed")
        expect(f"yank bad {eco} {bad[:12]}", post("/yanks", {"ecosystem": eco, "package": "p", "version": bad, "day": 0}, F),
               422, "validation_failed")
    expect("range bound in the advisory's ecosystem (wren text in heron)", post("/advisories", {"advisory_id": "B2",
           "ecosystem": "heron", "package": "p", "ranges": [{"introduced": "1.0.0-rc.1", "fixed": None}], "severity": 1,
           "likelihood": 1, "day": 0}, F), 422, "validation_failed")
    expect("introduced must be older than fixed (same version)", post("/advisories", {"advisory_id": "B3",
           "ecosystem": "heron", "package": "p", "ranges": [{"introduced": "2.0", "fixed": "2.0.0"}], "severity": 1,
           "likelihood": 1, "day": 0}, F), 422, "validation_failed")
    expect("release heron 2.0", rel("heron", "libz", "2.0"), 201)
    expect("2.0.0 is the same version", rel("heron", "libz", "2.0.0"), 409, "already_released")
    expect("crane 1.02 then 1.2-0", rel("crane", "c", "1.02"), 201)
    expect("crane 1.2-0 same", rel("crane", "c", "1.2-0"), 409, "already_released")
    expect("wren +build same", rel("wren", "w", "1.0.0+a"), 201)
    expect("wren +other build same", rel("wren", "w", "1.0.0+b"), 409, "already_released")
    o = expect("scan 2.0.0 against release 2.0", post("/deployments/d1/scans", {"day": 1, "packages": [
        {"ecosystem": "heron", "package": "libz", "version": "2.0.0"}, {"ecosystem": "crane", "package": "c", "version": "1.2"}]}, S), 200)
    check("scan text kept", [p["version"] for p in o["deployment"]["packages"]] == ["1.2", "2.0.0"], o)
    expect("scan of a version that is not released", post("/deployments/d1/scans", {"day": 1, "packages": [
        {"ecosystem": "heron", "package": "libz", "version": "2.0.1"}]}, S), 409, "unknown_release")
    # ranges kept as published; newer-than and upgrades write the release text
    rel("heron", "libz", "2.1", 1)
    o = expect("advisory ranges as published", post("/advisories", {"advisory_id": "H1", "ecosystem": "heron",
               "package": "libz", "ranges": [{"introduced": "2", "fixed": "2.1.0"}], "severity": 95, "likelihood": 1, "day": 1}, F), 201)
    check("ranges text kept", o["advisory"]["ranges"] == [{"introduced": "2", "fixed": "2.1.0"}], o)
    o = expect("plan", post("/plans", {"day": 1, "slots": 5}, O), 201)
    check("upgrade writes the release text", o["plan"]["upgrades"] == [
        {"deployment_id": "d1", "ecosystem": "heron", "package": "libz", "version": "2.1"}], o)


def t_slots_yanks_freezes():
    reset()
    for e in ("heron", "plain"):
        for v in (("2.0", "2.1", "3.0") if e == "heron" else ("1.0.0", "2.0.0")):
            rel(e, "libz", v)
    for d in ("d1", "d2", "d3"):
        post(f"/deployments/{d}/scans", {"day": 0, "packages": [{"ecosystem": "heron", "package": "libz", "version": "2.0"},
                                                                  {"package": "libz", "version": "1.0.0"}]}, S)
    for e, fixed in (("heron", "2.1"), ("plain", "2.0.0")):
        post("/advisories", {"advisory_id": f"A-{e}", "ecosystem": e, "package": "libz",
                             "ranges": [{"introduced": None, "fixed": fixed}], "severity": 60, "likelihood": 1, "day": 0}, F)
    o = expect("plan slots 1", post("/plans", {"day": 0, "slots": 1}, O), 201)
    ups = o["plan"]["upgrades"]
    heron = [u for u in ups if u["ecosystem"] == "heron"]
    plain = [u for u in ups if u["ecosystem"] == "plain"]
    # three heron upgrades to one version share the one slot; plain would need one slot each
    check("heron upgrades share one slot", len(heron) == 3 and len({u["version"] for u in heron}) == 1 and not plain, ups)
    o = expect("plan slots 2", post("/plans", {"day": 1, "slots": 2}, O), 201)
    ups = o["plan"]["upgrades"]
    check("slots 2: heron group + one plain", len([u for u in ups if u["ecosystem"] == "heron"]) == 3 and
          len([u for u in ups if u["ecosystem"] == "plain"]) == 1, ups)
    check("upgrades sorted by deployment, ecosystem, package",
          ups == sorted(ups, key=lambda u: (u["deployment_id"], u["ecosystem"], u["package"])), ups)
    # yanks
    expect("yank by ops 403", post("/yanks", {"ecosystem": "heron", "package": "libz", "version": "2.1", "day": 2}, O), 403, "forbidden")
    o = expect("yank 2.1.0", post("/yanks", {"ecosystem": "heron", "package": "libz", "version": "2.1.0", "day": 2}, F), 200)
    check("yank names the release as released", o == {"yank": {"ecosystem": "heron", "package": "libz", "version": "2.1", "day": 2}}, o)
    expect("yank again", post("/yanks", {"ecosystem": "heron", "package": "libz", "version": "2.1", "day": 2}, F), 409, "already_yanked")
    expect("yank unreleased", post("/yanks", {"ecosystem": "heron", "package": "libz", "version": "2.2", "day": 2}, F), 409, "unknown_release")
    expect("yank other ecosystem unreleased", post("/yanks", {"ecosystem": "crane", "package": "libz", "version": "2.1", "day": 2}, F), 409, "unknown_release")
    expect("yank stale", post("/yanks", {"ecosystem": "heron", "package": "libz", "version": "3.0", "day": 1}, F), 409, "stale_time")
    expect("yank extra field", post("/yanks", {"ecosystem": "heron", "package": "libz", "version": "3.0", "day": 2, "x": 1}, F),
           422, "validation_failed")
    o = expect("plan after yank", post("/plans", {"day": 2, "slots": 5}, O), 201)
    check("no plan targets the yanked 2.1", all(not (u["ecosystem"] == "heron" and u["version"] == "2.1") for u in o["plan"]["upgrades"])
          and any(u["ecosystem"] == "heron" and u["version"] == "3.0" for u in o["plan"]["upgrades"]), o)
    expect("scan may report a yanked release", post("/deployments/d4/scans", {"day": 2, "packages": [
        {"ecosystem": "heron", "package": "libz", "version": "2.1"}]}, S), 200)
    # freezes
    fz = {"deployment_id": "d1", "from": 3, "until": 5, "day": 3}
    expect("freeze by feed 403", post("/freezes", fz, F), 403, "forbidden")
    expect("freeze by scanner 403", post("/freezes", fz, S), 403, "forbidden")
    expect("freeze from < day", post("/freezes", dict(fz, **{"from": 2}), O), 422, "validation_failed")
    expect("freeze until < from", post("/freezes", dict(fz, until=2), O), 422, "validation_failed")
    expect("freeze extra field", post("/freezes", dict(fz, note="x"), O), 422, "validation_failed")
    expect("freeze unknown deployment", post("/freezes", dict(fz, deployment_id="nope"), O), 404, "not_found")
    expect("freeze other team's deployment", post("/freezes", dict(fz, deployment_id="d3"), T1), 404, "not_found")
    expect("stale before the 404", post("/freezes", dict(fz, deployment_id="nope", day=1, **{"from": 1}), O), 409, "stale_time")
    o = expect("freeze own team", post("/freezes", fz, T1), 201)
    check("freeze shape", o == {"freeze": {"deployment_id": "d1", "from": 3, "until": 5, "day": 3}}, o)
    expect("freeze by ops", post("/freezes", {"deployment_id": "d2", "from": 4, "until": 4, "day": 3}, O), 201)
    for day in (3, 4, 5, 6):
        # reopen something on d1/d2 each day: rescan back to an exposed version
        for d in ("d1", "d2"):
            post(f"/deployments/{d}/scans", {"day": day, "packages": [{"ecosystem": "heron", "package": "libz", "version": "2.0"},
                                                                        {"package": "libz", "version": "1.0.0"}]}, S)
        o = post("/plans", {"day": day, "slots": 10}, O)[1]
        got = {u["deployment_id"] for u in o["plan"]["upgrades"]}
        want_frozen = {"d1"} | ({"d2"} if day == 4 else set())
        check(f"day {day}: frozen deployments get no upgrade", not (got & (want_frozen if day <= 5 else set())), o)
        if day == 6:
            check("day 6: d1 can be upgraded again", "d1" in got, o)


def t_export_roundtrip():
    s, doc = req("GET", "/_test/export")
    check("export 200", s == 200 and doc["version"] == 3 and len(doc["checksum"]) == 64, s)
    reads = lambda: [req("GET", p, token=O) for p in ("/exposures", "/summary", "/deployments/d1", "/deployments/d4",  # noqa: E731
                                                      "/exposures?ecosystem=heron", "/advisories/A-heron")]
    before = reads()
    reset()
    expect("import stage-2 export", req("POST", "/_test/import", doc), 204)
    check("reads match after import", reads() == before)
    s2, doc2 = req("GET", "/_test/export")
    check("export after import identical", doc2 == doc)
    expect("yank survives import", post("/yanks", {"ecosystem": "heron", "package": "libz", "version": "2.1", "day": 6}, F),
           409, "already_yanked")
    o = post("/plans", {"day": 7, "slots": 10}, O)[1]
    check("freezes survive import (none active on day 7, plan accepted)", "plan" in o, o)
    edited = dict(doc, state=dict(doc["state"], yanks=[]))
    expect("edited export refused", req("POST", "/_test/import", edited), 422, "validation_failed")


def t_dashboard():
    import http.client
    import urllib.parse
    u = urllib.parse.urlparse(A.BASE)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
    c.request("GET", "/dashboard")
    r = c.getresponse()
    body = r.read().decode()
    check("dashboard 200 no token", r.status == 200, r.status)
    check("dashboard text/html utf-8", r.getheader("Content-Type") == "text/html; charset=utf-8", r.getheader("Content-Type"))
    low = body.lower()
    check("nothing from other hosts", "http://" not in low and "https://" not in low and "src=\"//" not in low
          and "@import" not in low and "<link" not in low and "src=" not in low, "")
    for tid in ("dashboard-token", "dashboard-open", "dashboard-refresh", "dashboard-error", "summary-day",
                "summary-open-exposures", "summary-overdue", "summary-exploited-open", "summary-risk",
                "exposures-ecosystem", "exposures"):
        check(f"testid {tid} present", f'data-testid="{tid}"' in body, tid)
    check("select options", all(f'<option value="{v}">' in body for v in ("", "plain", "wren", "heron", "crane")), "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base")
    ap.add_argument("--spawn", action="store_true")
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
        for t in (t_ecosystems, t_versions_http, t_slots_yanks_freezes, t_export_roundtrip, t_dashboard):
            t()
            print(f"ran {t.__name__}")
    finally:
        if proc:
            proc.terminate()
            proc.wait()
    print(f"{A.COUNT - A.FAILS}/{A.COUNT} checks passed")
    sys.exit(1 if A.FAILS else 0)


if __name__ == "__main__":
    main()
