"""S2-24 / S3-21 own check: a stage-1-pass export imports into stage 3 and the quarter continues.

  python checks/stage1_import.py --s1 http://127.0.0.1:9201 --s2 http://127.0.0.1:9202

--s1 is the real stage-1-pass service (image built from the tag), --s2 this
stage. On stage 1: reset, a small quarter (releases, advisories, scans, an
exploit flag, token rotation, plans, refused requests), recording the exact
bytes of every response; then export. On stage 2: import -> 204; every recorded
request replayed with its key returns byte-identical status and body; reads
agree (with "ecosystem": "plain" added); a new write uses stage-2 shapes; the
highest day and the planned days carry over; a stage-3 export of it round-trips.
Stage 3 (S3-21): exposures gain "via" (compared without it), new releases show
"requires": [], and as_of below the document's highest day (5) is 422, at it 200,
also after the stage-3 round trip. (--s2 names this stage's service.)
"""
import argparse
import http.client
import json
import sys
import urllib.parse

FAILS = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  {str(detail)[:300]}"))
    if not ok:
        FAILS.append(name)


def raw(base, method, path, body=None, token=None, key=None):
    u = urllib.parse.urlparse(base)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=60)
    h = {}
    if token:
        h["Authorization"] = "Bearer " + token
    if key:
        h["Idempotency-Key"] = key
    data = body if isinstance(body, bytes) else (json.dumps(body).encode() if body is not None else None)
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    out = r.status, r.read()
    c.close()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--s1", required=True)
    ap.add_argument("--s2", required=True)
    a = ap.parse_args()
    fx = {"teams": [{"team_id": "t1", "token": "T1"}, {"team_id": "t2", "token": "T2"}],
          "deployments": [{"deployment_id": f"d{i}", "team_id": "t1" if i < 3 else "t2", "criticality": i % 5 + 1,
                           "windows": [0, 1, 2, 3, 4, 5, 6] if i % 2 == 0 else [1, 3]} for i in range(6)],
          "feed_token": "F", "scanner_token": "S", "ops_token": "O"}
    check("stage 1 reset", raw(a.s1, "POST", "/_test/reset", fx)[0] == 204)
    log = []
    n = [0]

    def w(path, body, tok, key=None):
        n[0] += 1
        k = key or f"s1-{n[0]}"
        res = raw(a.s1, "POST", path, body, tok, k)
        log.append((path, body, tok, k, res))
        return res

    for p in ("libz", "zlib", "openssl"):
        for v in ("1.0.0", "1.1.0", "1.2.0", "2.0.0"):
            w("/releases", {"package": p, "version": v, "day": 0}, "F")
    w("/releases", {"package": "libz", "version": "1.0.0", "day": 0}, "F")                # 409 already_released
    for i, (p, fixed, sev) in enumerate((("libz", "1.2.0", 95), ("zlib", "2.0.0", 60), ("openssl", "1.1.0", 30))):
        w("/advisories", {"advisory_id": f"A{i}", "package": p, "ranges": [{"introduced": None, "fixed": fixed}],
                          "severity": sev, "likelihood": 10, "day": 1}, "F")
    for i in range(6):
        w(f"/deployments/d{i}/scans", {"day": 1, "packages": [{"package": "libz", "version": "1.0.0"},
                                                              {"package": "zlib", "version": "1.1.0"},
                                                              {"package": "openssl", "version": "1.0.0"}]}, "S")
    w("/deployments/d1/scans", {"day": 1, "packages": [{"package": "libz", "version": "9.9.9"}]}, "S")  # 409
    w("/advisories/A0/exploited", {"day": 2}, "F")
    w("/deployments/d2/changes", {"day": 2, "criticality": 5, "windows": [2, 4]}, "O")
    w("/tokens", {"role": "feed", "token": "F2", "day": 2}, "O")
    w("/tokens", {"team_id": "t1", "token": "T1b", "day": 2}, "O")
    for day, slots in ((3, 2), (4, 3), (5, 0)):
        w("/plans", {"day": day, "slots": slots}, "O")
    w("/plans", {"day": 4, "slots": 9}, "O")                                                  # 409 already_planned
    w("/deployments/d0/scans", {"day": 5, "packages": [{"package": "libz", "version": "1.2.0"}]}, "S")
    w("/releases", {"package": "libz", "version": "3.0.0", "day": 5}, "F2")
    reads1 = {p: raw(a.s1, "GET", p, token="O") for p in ("/summary", "/exposures", "/deployments/d0", "/advisories/A0")}
    s, exp1 = raw(a.s1, "GET", "/_test/export")
    check("stage 1 export 200", s == 200, s)
    check("stage-1 run had 2xx and refusals", any(r[4][0] >= 400 for r in log) and any(r[4][0] < 300 for r in log))

    s, _ = raw(a.s2, "POST", "/_test/import", exp1)
    check("stage 2 imports the stage-1 export (204)", s == 204, s)
    same = [(p, k) for (p, b, t, k, res) in log
            if raw(a.s2, "POST", p, b, "F2" if t in ("F", "F2") else t, k) != res]
    # the feed token rotated: replays carry the current one, as a client would
    check("every stored response replays byte-identical to stage 1", not same, same[:5])
    for p, (st1, b1) in reads1.items():
        st2, b2 = raw(a.s2, "GET", p, token="O")
        o1, o2 = json.loads(b1), json.loads(b2)

        def plainify(o):
            if isinstance(o, dict):
                out = {}
                for k2, v in o.items():
                    if k2 == "package" and "ecosystem" not in o:
                        out["ecosystem"] = "plain"
                    out[k2] = plainify(v)
                return out
            if isinstance(o, list):
                return [plainify(x) for x in o]
            return o
        vias = [e.pop("via", None) for e in o2.get("exposures", [])]
        check(f"read {p} = stage 1 with ecosystem plain (and via)", st1 == st2 and plainify(o1) == o2
              and None not in vias, (b1[:200], b2[:200]))
    s, b = raw(a.s2, "POST", "/releases", {"package": "zlib", "version": "3.0.0", "day": 5}, "F2", "s2-new")
    check("new write uses stage-2 shape", s == 201 and json.loads(b) == {"release": {"ecosystem": "plain", "package": "zlib",
                                                                                   "version": "3.0.0", "day": 5,
                                                                                   "requires": []}}, b)
    s, b = raw(a.s2, "POST", "/releases", {"package": "zlib", "version": "3.0.1", "day": 4}, "F2", "s2-stale")
    check("highest day carried over (stale_time)", s == 409 and json.loads(b)["error"]["code"] == "stale_time", b)
    s, b = raw(a.s2, "POST", "/plans", {"day": 5, "slots": 1}, "O", "s2-plan5")
    check("stage-1 plans carried over (already_planned)", s == 409 and json.loads(b)["error"]["code"] == "already_planned", b)
    s, b = raw(a.s2, "POST", "/plans", {"day": 6, "slots": 5}, "O", "s2-plan6")
    check("next plan accepted in stage-2 shape", s == 201 and all(u.get("ecosystem") == "plain" for u in json.loads(b)["plan"]["upgrades"]), b)
    s, b = raw(a.s2, "GET", "/exposures?ecosystem=plain", token="O")
    s0, b0 = raw(a.s2, "GET", "/exposures", token="O")
    check("all imported exposures are plain", s == 200 and json.loads(b) == json.loads(b0), (b[:100], b0[:100]))
    s, exp2 = raw(a.s2, "GET", "/_test/export")
    check("stage-3 export after the stage-1 import", s == 200 and json.loads(exp2)["version"] == 3)
    for when in ("after import",):
        check("as_of 4 (below the floor 5) -> 422", raw(a.s2, "GET", "/summary?as_of=4", token="O")[0] == 422)
        check("as_of 5 (the floor) -> 200", raw(a.s2, "GET", "/summary?as_of=5", token="O")[0] == 200)
        check("deployment as_of 4 -> 422", raw(a.s2, "GET", "/deployments/d0?as_of=4", token="O")[0] == 422)
        check("exposures as_of 4 -> 422", raw(a.s2, "GET", "/exposures?as_of=4", token="O")[0] == 422)
    check("stage-3 re-import 204", raw(a.s2, "POST", "/_test/import", exp2)[0] == 204)
    s, exp3 = raw(a.s2, "GET", "/_test/export")
    check("stage-3 export round-trips after the stage-1 import", exp3 == exp2)
    check("floor kept on the stage-3 round trip", raw(a.s2, "GET", "/summary?as_of=4", token="O")[0] == 422
          and raw(a.s2, "GET", "/summary?as_of=5", token="O")[0] == 200)
    same = [(p, k) for (p, b, t, k, res) in log
            if raw(a.s2, "POST", p, b, "F2" if t in ("F", "F2") else t, k) != res]
    check("stage-1 responses still byte-identical after a stage-2 round trip", not same, same[:5])
    edited = json.loads(exp1)
    edited["state"]["highest_day"] = 0
    check("edited stage-1 export refused", raw(a.s2, "POST", "/_test/import", edited)[0] == 422)
    print("PASS" if not FAILS else f"FAIL {len(FAILS)}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
