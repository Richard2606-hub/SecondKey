"""Builder's own checks for stage 1, written from the ledger and contract.

Usage:
  python checks/check_api.py --base http://127.0.0.1:8080
  python checks/check_api.py --spawn          # start app/server.py locally on a temp dir

Exits non-zero on the first failed check. Not the shipped tests.
"""
import argparse
import http.client
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(os.path.dirname(HERE), "app", "server.py")

BASE = None
FAILS = 0
COUNT = 0
KEYN = [0]


def req(method, path, body=None, token=None, key=None, raw=None, headers=None):
    u = urllib.parse.urlparse(BASE)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=30)
    h = dict(headers or {})
    if token is not None:
        h["Authorization"] = "Bearer " + token
    if key is not None:
        h["Idempotency-Key"] = key
    data = None
    if raw is not None:
        data = raw if isinstance(raw, bytes) else raw.encode()
    elif body is not None:
        data = json.dumps(body).encode()
    if data is not None:
        h["Content-Type"] = "application/json"
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    txt = r.read()
    c.close()
    obj = json.loads(txt) if txt else None
    return r.status, obj


def k():
    KEYN[0] += 1
    return f"k{KEYN[0]}"


def check(name, cond, detail=""):
    global FAILS, COUNT
    COUNT += 1
    if not cond:
        FAILS += 1
        print(f"FAIL {name} {detail}")


def expect(name, res, status, code=None):
    s, o = res
    ok = s == status
    if code is not None:
        ok = ok and isinstance(o, dict) and isinstance(o.get("error"), dict) and o["error"].get("code") == code \
             and isinstance(o["error"].get("message"), str)
    check(name, ok, f"got {s} {o}")
    return o


FIX = {
    "teams": [{"team_id": "t1", "token": "tok-t1"}, {"team_id": "t2", "token": "tok-t2"}],
    "deployments": [
        {"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [3, 0]},
        {"deployment_id": "d2", "team_id": "t2", "criticality": 2, "windows": [1]},
        {"deployment_id": "D10", "team_id": "t1", "criticality": 1, "windows": [0, 1, 2, 3, 4, 5, 6]},
    ],
    "feed_token": "tok-feed", "scanner_token": "tok-scan", "ops_token": "tok-ops",
}
F, S, O, T1, T2 = "tok-feed", "tok-scan", "tok-ops", "tok-t1", "tok-t2"


def reset(fix=None):
    s, _ = req("POST", "/_test/reset", fix or FIX)
    assert s == 204, s


def post(path, body, token, key=None):
    return req("POST", path, body, token=token, key=key or k())


def t_health_reset():
    expect("health", req("GET", "/health"), 200)
    reset()
    bad = [
        {},
        dict(FIX, extra=1),
        dict(FIX, teams=[{"team_id": "t1", "token": "x"}, {"team_id": "t1", "token": "y"}], deployments=[]),
        dict(FIX, deployments=[{"deployment_id": "d1", "team_id": "zz", "criticality": 3, "windows": [0]}]),
        dict(FIX, deployments=[{"deployment_id": "d1", "team_id": "t1", "criticality": 6, "windows": [0]}]),
        dict(FIX, deployments=[{"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": []}]),
        dict(FIX, deployments=[{"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 0]}]),
        dict(FIX, deployments=[{"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [7]}]),
        dict(FIX, ops_token="tok-feed"),
        dict(FIX, ops_token=""),
        dict(FIX, teams=[{"team_id": "bad id", "token": "x"}], deployments=[]),
        dict(FIX, deployments=[{"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0], "x": 1}]),
    ]
    post("/releases", {"package": "keep", "version": "1.0.0", "day": 2}, F)
    for i, b in enumerate(bad):
        expect(f"reset invalid {i}", req("POST", "/_test/reset", b), 422, "validation_failed")
    expect("reset garbage", req("POST", "/_test/reset", raw="{nope"), 422, "validation_failed")
    # state intact: release still there, day 2 still highest
    expect("state intact after bad reset", post("/releases", {"package": "keep", "version": "1.0.0", "day": 2}, F),
           409, "already_released")
    expect("stale intact", post("/releases", {"package": "keep", "version": "1.0.1", "day": 1}, F), 409, "stale_time")
    reset()
    expect("after reset day 0 ok", post("/releases", {"package": "keep", "version": "1.0.0", "day": 0}, F), 201)


def t_auth_perm():
    reset()
    eps = [
        ("POST", "/releases"), ("POST", "/advisories"), ("POST", "/advisories/A1/exploited"),
        ("GET", "/advisories/A1"), ("POST", "/deployments/d1/scans"), ("GET", "/deployments/d1"),
        ("POST", "/deployments/d1/changes"), ("GET", "/exposures"), ("POST", "/plans"),
        ("POST", "/tokens"), ("GET", "/summary"),
    ]
    allowed = {
        "/releases": {"feed"}, "/advisories": {"feed"}, "/advisories/A1/exploited": {"feed"},
        "/advisories/A1": {"ops"}, "/deployments/d1/scans": {"scanner"},
        "/deployments/d1": {"team", "ops"}, "/deployments/d1/changes": {"ops"},
        "/exposures": {"team", "ops"}, "/plans": {"ops"}, "/tokens": {"ops"}, "/summary": {"ops"},
    }
    for m, p in eps:
        expect(f"401 none {m} {p}", req(m, p, {}), 401, "unauthenticated")
        expect(f"401 bogus {m} {p}", req(m, p, {}, token="nope"), 401, "unauthenticated")
        expect(f"401 bad scheme {m} {p}", req(m, p, {}, headers={"Authorization": "Basic tok-ops"}), 401,
               "unauthenticated")
        for kind, tok in (("feed", F), ("scanner", S), ("team", T1), ("ops", O)):
            if kind not in allowed[p]:
                expect(f"403 {kind} {m} {p}", req(m, p, {}, token=tok, key="x"), 403, "forbidden")
    # 401 beats bad body; 403 beats unknown id
    expect("401 before 422", req("POST", "/releases", raw="xx", key=""), 401, "unauthenticated")
    expect("403 before 404", req("GET", "/deployments/unknown", token=F), 403, "forbidden")
    expect("404 unknown dep", req("GET", "/deployments/zz", token=O), 404, "not_found")
    expect("404 other team", req("GET", "/deployments/d2", token=T1), 404, "not_found")
    expect("team own", req("GET", "/deployments/d1", token=T1), 200)
    expect("404 unknown adv", req("GET", "/advisories/zz", token=O), 404, "not_found")
    expect("404 unknown adv exploited", post("/advisories/zz/exploited", {"day": 0}, F), 404, "not_found")
    expect("404 unknown dep scan", post("/deployments/zz/scans", {"day": 0, "packages": []}, S), 404, "not_found")
    expect("404 before 422", req("POST", "/deployments/zz/scans", raw="xx", token=S), 404, "not_found")
    expect("404 unknown route", req("GET", "/nope"), 404, "not_found")
    expect("404 wrong method", req("DELETE", "/releases", token=F), 404, "not_found")
    expect("404 exposures other team", req("GET", "/exposures?deployment_id=d2", token=T1), 404, "not_found")
    expect("404 exposures unknown", req("GET", "/exposures?deployment_id=zz", token=O), 404, "not_found")
    expect("422 before 404 exposures", req("GET", "/exposures?deployment_id=zz&limit=0", token=O), 422,
           "validation_failed")


def t_validation():
    reset()
    # Idempotency-Key
    expect("no key", req("POST", "/releases", {"package": "a", "version": "1.0.0", "day": 0}, token=F), 422,
           "validation_failed")
    expect("empty key", req("POST", "/releases", {"package": "a", "version": "1.0.0", "day": 0}, token=F, key=""),
           422, "validation_failed")
    expect("long key", req("POST", "/releases", {"package": "a", "version": "1.0.0", "day": 0}, token=F,
                           key="x" * 201), 422, "validation_failed")
    expect("200 key ok", req("POST", "/releases", {"package": "a", "version": "1.0.0", "day": 0}, token=F,
                             key="x" * 200), 201)
    bad_versions = ["01.0.0", "1.0", "1.0.0-rc1", "v1.0.0", "1234567890.0.0", "1.0.0 ", " 1.0.0", "1..0", 1, None,
                    "1.0.0\n"]
    for bv in bad_versions:
        expect(f"bad version {bv!r}", post("/releases", {"package": "a", "version": bv, "day": 0}, F), 422,
               "validation_failed")
    expect("9 digits ok", post("/releases", {"package": "a", "version": "999999999.0.0", "day": 0}, F), 201)
    for bp in ["Libz", "-x", "a" * 65, "", "a_b", 5]:
        expect(f"bad pkg {bp!r}", post("/releases", {"package": bp, "version": "1.0.0", "day": 0}, F), 422,
               "validation_failed")
    expect("64 pkg ok", post("/releases", {"package": "a" * 64, "version": "1.0.0", "day": 0}, F), 201)
    for bd in [-1, 1.0, "1", True, None, 3e0]:
        expect(f"bad day {bd!r}", post("/releases", {"package": "b", "version": "1.0.0", "day": bd}, F), 422,
               "validation_failed")
    expect("raw 1.0 day", req("POST", "/releases", raw='{"package":"b","version":"1.0.0","day":1.0}', token=F,
                              key=k()), 422, "validation_failed")
    expect("NaN", req("POST", "/releases", raw='{"package":"b","version":"1.0.0","day":NaN}', token=F, key=k()), 422,
           "validation_failed")
    expect("unknown field", post("/releases", {"package": "b", "version": "1.0.0", "day": 0, "x": 1}, F), 422)
    expect("missing field", post("/releases", {"package": "b", "version": "1.0.0"}, F), 422)
    expect("array body", req("POST", "/releases", raw="[]", token=F, key=k()), 422, "validation_failed")
    expect("empty body", req("POST", "/releases", raw=b"", token=F, key=k()), 422, "validation_failed")
    adv = {"advisory_id": "A1", "package": "libz", "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
           "severity": 75, "likelihood": 120, "day": 0}
    for name, mod in [
        ("0 ranges", {"ranges": []}), ("11 ranges", {"ranges": [{"introduced": None, "fixed": None}] * 11}),
        ("sev 101", {"severity": 101}), ("lik 1001", {"likelihood": 1001}), ("sev -1", {"severity": -1}),
        ("range eq", {"ranges": [{"introduced": "1.2.0", "fixed": "1.2.0"}]}),
        ("range inv", {"ranges": [{"introduced": "1.3.0", "fixed": "1.2.0"}]}),
        ("range extra", {"ranges": [{"introduced": None, "fixed": None, "x": 1}]}),
        ("range missing", {"ranges": [{"introduced": None}]}),
        ("bad id", {"advisory_id": "a b"}), ("long id", {"advisory_id": "a" * 65}),
    ]:
        expect(f"adv {name}", post("/advisories", dict(adv, **mod), F), 422, "validation_failed")
    expect("adv ok 10 ranges", post("/advisories", dict(adv, advisory_id="A10",
                                                        ranges=[{"introduced": None, "fixed": None}] * 10), F), 201)
    expect("scan dup", post("/deployments/d1/scans", {"day": 0, "packages": [{"package": "a", "version": "1.0.0"},
                                                                            {"package": "a", "version": "1.0.0"}]},
                            S), 422, "validation_failed")
    expect("scan item extra", post("/deployments/d1/scans", {"day": 0, "packages": [
        {"package": "a", "version": "1.0.0", "x": 1}]}, S), 422)
    expect("change neither", post("/deployments/d1/changes", {"day": 0}, O), 422, "validation_failed")
    expect("change crit 0", post("/deployments/d1/changes", {"day": 0, "criticality": 0}, O), 422)
    expect("change windows dup", post("/deployments/d1/changes", {"day": 0, "windows": [1, 1]}, O), 422)
    expect("plan slots 1001", post("/plans", {"day": 0, "slots": 1001}, O), 422)
    expect("tokens both", post("/tokens", {"day": 0, "token": "n", "role": "feed", "team_id": "t1"}, O), 422)
    expect("tokens neither", post("/tokens", {"day": 0, "token": "n"}, O), 422)
    expect("tokens role ops", post("/tokens", {"day": 0, "token": "n", "role": "ops"}, O), 422)
    expect("tokens empty", post("/tokens", {"day": 0, "token": "", "role": "feed"}, O), 422)
    for q in ["limit=0", "limit=501", "limit=x", "limit=", "after=d1", "after=d1/A1/x", "after=/A1", "after=d%201/A1"]:
        expect(f"exposures {q}", req("GET", "/exposures?" + q, token=O), 422, "validation_failed")


def t_days_releases_advisories():
    reset()
    expect("rel", post("/releases", {"package": "libz", "version": "1.2.0", "day": 5}, F), 201)
    expect("stale", post("/releases", {"package": "libz", "version": "1.3.0", "day": 4}, F), 409, "stale_time")
    expect("equal ok", post("/releases", {"package": "libz", "version": "1.3.0", "day": 5}, F), 201)
    expect("dup released", post("/releases", {"package": "libz", "version": "1.2.0", "day": 9}, F), 409,
           "already_released")
    expect("refused day9 not raise", post("/releases", {"package": "libz", "version": "1.4.0", "day": 6}, F), 201)
    adv = {"advisory_id": "A1", "package": "nopkg", "ranges": [{"introduced": "1.0.0", "fixed": None}],
           "severity": 75, "likelihood": 120, "day": 6}
    o = expect("adv unreleased package ok", post("/advisories", adv, F), 201)
    check("adv body", o == {"advisory": {"advisory_id": "A1", "ecosystem": "plain", "package": "nopkg",
                                         "ranges": [{"introduced": "1.0.0", "fixed": None}], "severity": 75,
                                         "likelihood": 120, "published_day": 6, "exploited_day": None}}, o)
    expect("adv exists", post("/advisories", dict(adv, day=7), F), 409, "already_exists")
    o = expect("exploited", post("/advisories/A1/exploited", {"day": 7}, F), 200)
    check("exploited day", o["advisory"]["exploited_day"] == 7, o)
    expect("exploited again", post("/advisories/A1/exploited", {"day": 7}, F), 409, "already_exploited")
    o = expect("get adv", req("GET", "/advisories/A1", token=O), 200)
    check("get adv exploited", o["advisory"]["exploited_day"] == 7)


def t_scans_exposures():
    reset()
    for v in ["0.9.9", "1.0.0", "1.1.9", "1.2.0", "1.10.0", "1.9.0"]:
        post("/releases", {"package": "libz", "version": v, "day": 0}, F)
    post("/releases", {"package": "zlib", "version": "2.0.0", "day": 0}, F)
    o = expect("dep before scan", req("GET", "/deployments/d1", token=O), 200)
    check("last_scan null", o["deployment"]["last_scan_day"] is None and o["deployment"]["packages"] == [], o)
    check("windows sorted", o["deployment"]["windows"] == [0, 3], o)
    expect("unknown release", post("/deployments/d1/scans", {"day": 1, "packages": [
        {"package": "libz", "version": "1.0.1"}]}, S), 409, "unknown_release")
    o = expect("scan", post("/deployments/d1/scans", {"day": 1, "packages": [
        {"package": "zlib", "version": "2.0.0"}, {"package": "libz", "version": "1.0.0"}]}, S), 200)
    check("scan record", o == {"deployment": {"deployment_id": "d1", "team_id": "t1", "criticality": 3,
                                              "windows": [0, 3], "packages": [
            {"ecosystem": "plain", "package": "libz", "version": "1.0.0"},
            {"ecosystem": "plain", "package": "zlib", "version": "2.0.0"}],
                                              "last_scan_day": 1}}, o)
    adv = {"advisory_id": "A1", "package": "libz", "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
           "severity": 90, "likelihood": 1, "day": 2}
    post("/advisories", adv, F)
    o = expect("exposures", req("GET", "/exposures", token=O), 200)
    check("exposure opened on publish", o == {"exposures": [
        {"deployment_id": "d1", "advisory_id": "A1", "ecosystem": "plain", "package": "libz", "version": "1.0.0", "via": ["libz"],
         "opened_day": 2, "fix_by": 9, "exploited": False, "overdue": False}], "has_more": False}, o)
    # rescan still inside -> same exposure, version updated
    post("/deployments/d1/scans", {"day": 3, "packages": [{"package": "libz", "version": "1.1.9"}]}, S)
    o = req("GET", "/exposures", token=T1)[1]
    check("still open, version moved", o["exposures"][0]["opened_day"] == 2 and o["exposures"][0]["version"] == "1.1.9",
          o)
    # out of range closes
    post("/deployments/d1/scans", {"day": 4, "packages": [{"package": "libz", "version": "1.2.0"}]}, S)
    check("closed", req("GET", "/exposures", token=O)[1]["exposures"] == [])
    # back in range: new exposure, new opened day
    post("/deployments/d1/scans", {"day": 5, "packages": [{"package": "libz", "version": "1.0.0"}]}, S)
    o = req("GET", "/exposures", token=O)[1]
    check("reopened", o["exposures"][0]["opened_day"] == 5 and o["exposures"][0]["fix_by"] == 12, o)
    # 0.9.9 not inside
    post("/deployments/d2/scans", {"day": 5, "packages": [{"package": "libz", "version": "0.9.9"}]}, S)
    check("0.9.9 outside", len(req("GET", "/exposures", token=O)[1]["exposures"]) == 1)
    # overdue and summary
    post("/advisories/A1/exploited", {"day": 13}, F)
    o = req("GET", "/exposures", token=O)[1]["exposures"][0]
    check("overdue", o["overdue"] is True and o["exploited"] is True, o)
    s = expect("summary", req("GET", "/summary", token=O), 200)
    check("summary values", s == {"day": 13, "open_exposures": 1, "overdue": 1, "exploited_open": 1,
                                  "risk": 3 * 90 * 10 * 5}, s)
    # change: criticality affects risk, fix_by unchanged
    post("/deployments/d1/changes", {"day": 13, "criticality": 5}, O)
    s = req("GET", "/summary", token=O)[1]
    check("summary after change", s["risk"] == 5 * 90 * 10 * 5, s)
    check("fix_by unchanged", req("GET", "/exposures", token=O)[1]["exposures"][0]["fix_by"] == 12)
    # empty scan
    o = post("/deployments/d1/scans", {"day": 14, "packages": []}, S)[1]
    check("empty scan", o["deployment"]["packages"] == [] and o["deployment"]["last_scan_day"] == 14, o)


def t_fixby_boundaries():
    reset()
    post("/releases", {"package": "p", "version": "1.0.0", "day": 0}, F)
    post("/deployments/d1/scans", {"day": 0, "packages": [{"package": "p", "version": "1.0.0"}]}, S)
    want = {39: 180, 40: 90, 69: 90, 70: 30, 89: 30, 90: 7, 100: 7, 0: 180}
    for i, (sev, delta) in enumerate(want.items()):
        post("/advisories", {"advisory_id": f"S{sev:03d}", "package": "p", "ranges": [{"introduced": None,
                                                                                      "fixed": None}],
                             "severity": sev, "likelihood": 0, "day": 10}, F)
    ex = req("GET", "/exposures", token=O)[1]["exposures"]
    got = {int(e["advisory_id"][1:]): e["fix_by"] - e["opened_day"] for e in ex}
    check("fix_by deltas", got == want, got)


def t_paging():
    reset({"teams": [{"team_id": "t1", "token": "tok-t1"}, {"team_id": "t2", "token": "tok-t2"}],
           "deployments": [{"deployment_id": d, "team_id": "t1" if i % 2 else "t2", "criticality": 1,
                            "windows": [0]} for i, d in enumerate(["D1", "D10", "D9", "D2", "a"])],
           "feed_token": F, "scanner_token": S, "ops_token": O})
    post("/releases", {"package": "p", "version": "1.0.0", "day": 0}, F)
    for d in ["D1", "D10", "D9", "D2", "a"]:
        post(f"/deployments/{d}/scans", {"day": 0, "packages": [{"package": "p", "version": "1.0.0"}]}, S)
    for a in ["X1", "X10", "X2", "Y"]:
        post("/advisories", {"advisory_id": a, "package": "p", "ranges": [{"introduced": None, "fixed": None}],
                             "severity": 50, "likelihood": 0, "day": 0}, F)
    full = req("GET", "/exposures?limit=500", token=O)[1]
    keys = [(e["deployment_id"], e["advisory_id"]) for e in full["exposures"]]
    check("sorted", keys == sorted(keys) and len(keys) == 20 and keys[0] == ("D1", "X1") and keys[4][0] == "D10",
          keys[:6])
    seen = []
    after = None
    while True:
        q = "/exposures?limit=3" + (f"&after={after}" if after else "")
        o = req("GET", q, token=O)[1]
        seen += [(e["deployment_id"], e["advisory_id"]) for e in o["exposures"]]
        if not o["has_more"]:
            break
        last = o["exposures"][-1]
        after = f"{last['deployment_id']}/{last['advisory_id']}"
    check("paging visits once", seen == keys, seen)
    o = req("GET", "/exposures?after=D2/X10", token=O)[1]
    check("after non-existing", o["exposures"][0]["advisory_id"] == "X2" and o["exposures"][0]["deployment_id"] == "D2",
          o["exposures"][:1])
    o = req("GET", "/exposures?limit=4", token=O)[1]
    check("has_more", o["has_more"] is True and len(o["exposures"]) == 4)
    o = req("GET", "/exposures?limit=20", token=O)[1]
    check("has_more false exact", o["has_more"] is False and len(o["exposures"]) == 20)
    tk = "tok-t1"
    o = req("GET", "/exposures?limit=500", token=tk)[1]
    check("team sees own", {e["deployment_id"] for e in o["exposures"]} == {"D10", "D2"}, o)
    o = req("GET", "/exposures?deployment_id=D9", token=O)[1]
    check("filter", {e["deployment_id"] for e in o["exposures"]} == {"D9"} and len(o["exposures"]) == 4)


def t_idempotency_tokens():
    reset()
    body = {"package": "libz", "version": "1.0.0", "day": 3}
    r1 = req("POST", "/releases", body, token=F, key="same")
    r2 = req("POST", "/releases", body, token=F, key="same")
    check("replay same", r1 == r2 and r1[0] == 201, (r1, r2))
    r3 = req("POST", "/releases", raw='{ "day":3, "version":"1.0.0","package":"libz"}', token=F, key="same")
    check("replay key order", r3 == r1, r3)
    expect("reuse different body", req("POST", "/releases", dict(body, version="1.0.1"), token=F, key="same"), 409,
           "idempotency_key_reuse")
    expect("reuse different path", req("POST", "/advisories", {"advisory_id": "A", "package": "libz", "ranges": [
        {"introduced": None, "fixed": None}], "severity": 1, "likelihood": 1, "day": 3}, token=F, key="same"), 409,
           "idempotency_key_reuse")
    # refusal stored
    f1 = req("POST", "/releases", body, token=F, key="dup")
    check("refusal", f1[0] == 409 and f1[1]["error"]["code"] == "already_released")
    post("/releases", {"package": "libz", "version": "2.0.0", "day": 10}, F)
    f2 = req("POST", "/releases", body, token=F, key="dup")
    check("refusal replay beats stale", f2 == f1, f2)
    r4 = req("POST", "/releases", body, token=F, key="same")
    check("replay before stale", r4 == r1, r4)
    # key scoped to caller: another caller same key is independent
    expect("other caller same key", req("POST", "/plans", {"day": 10, "slots": 0}, token=O, key="same"), 201)
    # 422 not stored
    expect("422 first", req("POST", "/releases", {"x": 1}, token=F, key="v"), 422)
    expect("then fine", req("POST", "/releases", {"package": "q", "version": "1.0.0", "day": 10}, token=F, key="v"),
           201)
    # tokens
    expect("unknown team", post("/tokens", {"team_id": "zz", "token": "n1", "day": 10}, O), 404, "not_found")
    o = expect("rotate team", post("/tokens", {"team_id": "t1", "token": "new-t1", "day": 10}, O), 200)
    check("token resp", o == {"token": {"team_id": "t1", "day": 10}}, o)
    expect("old team 401", req("GET", "/deployments/d1", token="tok-t1"), 401, "unauthenticated")
    expect("new team works", req("GET", "/deployments/d1", token="new-t1"), 200)
    o = expect("rotate feed", post("/tokens", {"role": "feed", "token": "new-feed", "day": 10}, O), 200)
    check("token resp role", o == {"token": {"role": "feed", "day": 10}}, o)
    expect("old feed 401", req("POST", "/releases", body, token=F, key="same"), 401)
    r5 = req("POST", "/releases", body, token="new-feed", key="same")
    check("keys survive rotation", r5 == r1, r5)
    expect("reuse old token", post("/tokens", {"role": "scanner", "token": "tok-feed", "day": 10}, O), 409,
           "token_taken")
    expect("reuse current token", post("/tokens", {"role": "scanner", "token": "tok-ops", "day": 10}, O), 409,
           "token_taken")
    expect("rotate scanner", post("/tokens", {"role": "scanner", "token": "new-scan", "day": 10}, O), 200)
    expect("old scanner 401", req("POST", "/deployments/d1/scans", {"day": 10, "packages": []}, token=S, key=k()), 401)
    # bad body + stale -> 422
    expect("422 before stale", req("POST", "/releases", {"package": "Q", "version": "1.0.0", "day": 0},
                                   token="new-feed", key=k()), 422)
    return r1


def t_plans():
    reset({"teams": [{"team_id": "t1", "token": "tok-t1"}],
           "deployments": [
               {"deployment_id": "d1", "team_id": "t1", "criticality": 5, "windows": [0]},
               {"deployment_id": "d2", "team_id": "t1", "criticality": 1, "windows": [0, 1]},
               {"deployment_id": "d3", "team_id": "t1", "criticality": 5, "windows": [2]},
           ], "feed_token": F, "scanner_token": S, "ops_token": O})
    for v in ["1.0.0", "1.1.0", "1.2.0", "2.0.0"]:
        post("/releases", {"package": "libz", "version": v, "day": 0}, F)
    for d in ["d1", "d2", "d3"]:
        post(f"/deployments/{d}/scans", {"day": 0, "packages": [{"package": "libz", "version": "1.0.0"}]}, S)
    post("/advisories", {"advisory_id": "A1", "package": "libz", "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
                         "severity": 80, "likelihood": 1, "day": 0}, F)
    o = expect("plan", post("/plans", {"day": 7, "slots": 1}, O), 201)
    check("plan picks crit 5", o == {"plan": {"day": 7, "slots": 1, "upgrades": [
        {"deployment_id": "d1", "ecosystem": "plain", "package": "libz", "version": "1.2.0"}]}}, o)
    expect("already planned", post("/plans", {"day": 7, "slots": 1}, O), 409, "already_planned")
    o = post("/plans", {"day": 8, "slots": 10}, O)[1]
    check("day 8 only d2 in window", [u["deployment_id"] for u in o["plan"]["upgrades"]] == ["d2"], o)
    o = req("GET", "/deployments/d1", token=O)[1]
    check("plan changes nothing", o["deployment"]["packages"][0]["version"] == "1.0.0")
    o = post("/plans", {"day": 9, "slots": 0}, O)[1]
    check("slots 0", o["plan"]["upgrades"] == [], o)


def plan_rules_fuzz(seed):
    rnd = random.Random(seed)
    teams = [{"team_id": "t1", "token": "tok-t1"}]
    deps = [{"deployment_id": f"d{i}", "team_id": "t1", "criticality": rnd.randint(1, 5),
             "windows": sorted(rnd.sample(range(7), rnd.randint(1, 3)))} for i in range(15)]
    reset({"teams": teams, "deployments": deps, "feed_token": F, "scanner_token": S, "ops_token": O})
    pkgs = [f"p{i}" for i in range(5)]
    vers = {}
    for p in pkgs:
        vs = sorted({(rnd.randint(0, 3), rnd.randint(0, 12), rnd.randint(0, 3)) for _ in range(8)})
        vers[p] = vs
        for v in vs:
            post("/releases", {"package": p, "version": "%d.%d.%d" % v, "day": 0}, F)
    advs = []
    for i in range(12):
        p = rnd.choice(pkgs)
        rs = []
        for _ in range(rnd.randint(1, 2)):
            a, b = sorted(rnd.sample(vers[p], 2)) if len(vers[p]) > 1 else (vers[p][0], None)
            rs.append({"introduced": "%d.%d.%d" % a if rnd.random() < .8 else None,
                       "fixed": ("%d.%d.%d" % b) if b and rnd.random() < .8 else None})
            if rs[-1]["introduced"] and rs[-1]["fixed"] and a >= b:
                rs[-1]["fixed"] = None
        advs.append({"advisory_id": f"A{i}", "package": p, "ranges": rs, "severity": rnd.randint(0, 100),
                     "likelihood": 0, "day": 0})
        post("/advisories", advs[-1], F)
    running = {}
    for d in deps:
        sel = rnd.sample(pkgs, rnd.randint(1, 4))
        pk = {p: rnd.choice(vers[p]) for p in sel}
        running[d["deployment_id"]] = pk
        post(f"/deployments/{d['deployment_id']}/scans",
             {"day": 0, "packages": [{"package": p, "version": "%d.%d.%d" % v} for p, v in pk.items()]}, S)

    def inside(v, rs):
        def pv(s):
            return tuple(map(int, s.split("."))) if s else None
        return any((pv(r["introduced"]) is None or v >= pv(r["introduced"])) and
                   (pv(r["fixed"]) is None or v < pv(r["fixed"])) for r in rs)
    for day in range(1, 8):
        slots = rnd.randint(0, 6)
        o = post("/plans", {"day": day, "slots": slots}, O)[1]["plan"]
        ups = o["upgrades"]
        cands = set()
        for d in deps:
            if day % 7 not in d["windows"]:
                continue
            for p, r in running[d["deployment_id"]].items():
                open_advs = [a for a in advs if a["package"] == p and inside(r, a["ranges"])]
                for v in vers[p]:
                    if v > r and any(not inside(v, a["ranges"]) for a in open_advs):
                        cands.add((d["deployment_id"], p))
        check(f"fuzz{seed} day{day} count", len(ups) == min(slots, len(cands)), (len(ups), slots, len(cands)))
        seen = set()
        for u in ups:
            dp = (u["deployment_id"], u["package"])
            v = tuple(map(int, u["version"].split(".")))
            r = running[u["deployment_id"]][u["package"]]
            open_advs = [a for a in advs if a["package"] == u["package"] and inside(r, a["ranges"])]
            ok = dp in cands and dp not in seen and v > r and v in vers[u["package"]] and \
                any(not inside(v, a["ranges"]) for a in open_advs)
            seen.add(dp)
            check(f"fuzz{seed} day{day} upgrade valid", ok, u)
        check(f"fuzz{seed} sorted", ups == sorted(ups, key=lambda u: (u["deployment_id"], u["package"])))


def t_export_import():
    reset()
    post("/releases", {"package": "libz", "version": "1.0.0", "day": 1}, F)
    post("/deployments/d1/scans", {"day": 2, "packages": [{"package": "libz", "version": "1.0.0"}]}, S)
    post("/advisories", {"advisory_id": "A1", "package": "libz", "ranges": [{"introduced": None, "fixed": None}],
                         "severity": 50, "likelihood": 5, "day": 3}, F)
    first = req("POST", "/plans", {"day": 3, "slots": 1}, token=O, key="pk")
    post("/tokens", {"team_id": "t1", "token": "rot-t1", "day": 4}, O)
    s, doc = req("GET", "/_test/export")
    check("export 200", s == 200 and doc["format"] == "exposure-state" and len(doc["checksum"]) == 64)
    before = (req("GET", "/exposures", token=O), req("GET", "/summary", token=O), req("GET", "/deployments/d1", token=O))
    reset()
    expect("import", req("POST", "/_test/import", doc), 204)
    after = (req("GET", "/exposures", token=O), req("GET", "/summary", token=O), req("GET", "/deployments/d1", token=O))
    check("reads match", before == after, (before, after))
    check("replay after import", req("POST", "/plans", {"day": 3, "slots": 1}, token=O, key="pk") == first)
    expect("old token dead after import", req("GET", "/deployments/d1", token="tok-t1"), 401)
    expect("token history kept", post("/tokens", {"team_id": "t1", "token": "tok-t1", "day": 4}, O), 409, "token_taken")
    expect("highest kept", post("/releases", {"package": "libz", "version": "1.0.1", "day": 3}, F), 409, "stale_time")
    for i, bad in enumerate([{}, "garbage", dict(doc, checksum="0" * 64),
                             dict(doc, state=dict(doc["state"], highest_day=0)), dict(doc, version=4)]):
        expect(f"import bad {i}", req("POST", "/_test/import", bad), 422, "validation_failed")
    expect("import junk", req("POST", "/_test/import", raw="nope"), 422, "validation_failed")
    expect("state intact after bad import", post("/releases", {"package": "libz", "version": "1.0.1", "day": 3}, F),
           409, "stale_time")


def t_http_wire():
    """Expect: 100-continue (curl sends it for bodies over 1 KiB), keep-alive, HTTP/1.0."""
    import socket
    u = urllib.parse.urlparse(BASE)
    reset()
    body = json.dumps(dict(FIX, teams=FIX["teams"] + [{"team_id": f"x{i}", "token": f"tok-x{i}"} for i in range(60)]))
    s = socket.create_connection((u.hostname, u.port), timeout=5)
    s.sendall((f"POST /_test/reset HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
               f"Content-Length: {len(body)}\r\nExpect: 100-continue\r\n\r\n").encode())
    first = s.recv(100)
    check("100 continue", first.startswith(b"HTTP/1.1 100"), first)
    s.sendall(body.encode())
    resp = b""
    while b"\r\n\r\n" not in resp:
        resp += s.recv(1000)
    check("204 after continue", resp.split(b"\r\n")[0] in (b"HTTP/1.1 204 No Content",) or b" 204 " in resp.split(b"\r\n")[0], resp)
    # keep-alive: two requests on one connection
    s.sendall(b"GET /health HTTP/1.1\r\nHost: x\r\n\r\nGET /health HTTP/1.1\r\nHost: x\r\n\r\n")
    data = b""
    deadline = time.time() + 5
    while data.count(b'{"status":"ok"}') < 2 and time.time() < deadline:
        data += s.recv(1000)
    check("keep-alive pipelined", data.count(b'{"status":"ok"}') == 2, data)
    s.close()
    s = socket.create_connection((u.hostname, u.port), timeout=5)
    s.sendall(b"GET /health HTTP/1.0\r\n\r\n")
    data = b""
    while True:
        chunk = s.recv(1000)
        if not chunk:
            break
        data += chunk
    check("http/1.0 closes", data.startswith(b"HTTP/1.1 200") and data.endswith(b'{"status":"ok"}'), data)
    s.close()
    reset()


def main():
    global BASE
    ap = argparse.ArgumentParser()
    ap.add_argument("--base")
    ap.add_argument("--spawn", action="store_true")
    a = ap.parse_args()
    proc = tmp = None
    if a.spawn:
        tmp = tempfile.mkdtemp()
        port = 18000 + random.randint(0, 999)
        env = dict(os.environ, PORT=str(port), DATA_DIR=tmp)
        proc = subprocess.Popen([sys.executable, APP], env=env, stdout=subprocess.DEVNULL)
        BASE = f"http://127.0.0.1:{port}"
        for _ in range(100):
            try:
                if req("GET", "/health")[0] == 200:
                    break
            except OSError:
                time.sleep(0.1)
    else:
        BASE = a.base
    try:
        for t in [t_health_reset, t_auth_perm, t_validation, t_days_releases_advisories, t_scans_exposures,
                  t_fixby_boundaries, t_paging, t_idempotency_tokens, t_plans, t_export_import, t_http_wire]:
            t()
            print(f"ran {t.__name__}")
        for seed in range(5):
            plan_rules_fuzz(seed)
        print("ran plan_rules_fuzz x5")
    finally:
        if proc:
            proc.kill()
            shutil.rmtree(tmp, ignore_errors=True)
    print(f"{COUNT - FAILS}/{COUNT} checks passed")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
