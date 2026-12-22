"""S3-20 own check: a stage-2-pass export imports into stage 3 and the quarter continues.

  python checks/stage2_import.py --s2 http://127.0.0.1:9202 --s3 http://127.0.0.1:9203

--s2 is the real stage-2-pass service (image built from the tag, code ca10c02),
--s3 this stage. On stage 2: reset, a mixed-ecosystem quarter (releases in all
four ecosystems, advisories, scans, exploit flags, criticality/window changes,
yanks, freezes, token rotation, plans with shared slots, refused requests),
recording the exact bytes of every response; then export. On stage 3:
  - import -> 204;
  - every recorded request replayed with its key returns byte-identical status
    and body (no "requires", no "via": stage-2 bytes);
  - reads agree with stage 2 (exposures compared without "via", which each has);
  - every ecosystem is kept; yanks, freezes, highest day and planned days carry over;
  - new releases show "requires": [], new exposures "via";
  - as_of below the document's highest day -> 422 on all three endpoints, at it
    -> 200 and equal to stage 2's own reads at the end of that day;
  - a stage-3 export -> reset -> import keeps all that, the floor included;
  - an edited stage-2 document -> 422, state unchanged.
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


def strip_via(b):
    o = json.loads(b)
    vias = []
    for e in o.get("exposures", []):
        vias.append(e.pop("via", None))
    return o, vias


READS = ("/summary", "/exposures", "/exposures?ecosystem=heron", "/exposures?deployment_id=d1", "/deployments/d0",
         "/deployments/d1", "/deployments/d4", "/advisories/W1")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--s2", required=True)
    ap.add_argument("--s3", required=True)
    a = ap.parse_args()
    fx = {"teams": [{"team_id": "t1", "token": "T1"}, {"team_id": "t2", "token": "T2"}],
          "deployments": [{"deployment_id": f"d{i}", "team_id": "t1" if i < 3 else "t2", "criticality": i % 5 + 1,
                           "windows": [0, 1, 2, 3, 4, 5, 6] if i % 2 == 0 else [1, 3, 6]} for i in range(6)],
          "feed_token": "F", "scanner_token": "S", "ops_token": "O"}
    check("stage 2 reset", raw(a.s2, "POST", "/_test/reset", fx)[0] == 204)
    log = []
    n = [0]

    def w(path, body, tok, key=None):
        n[0] += 1
        k = key or f"s2-{n[0]}"
        res = raw(a.s2, "POST", path, body, tok, k)
        log.append((path, body, tok, k, res))
        return res

    eco_vers = {"plain": ("1.0.0", "1.1.0", "1.2.0", "2.0.0"), "wren": ("1.0.0-rc.1", "1.0.0", "1.1.0", "2.0.0"),
                "heron": ("1.0", "1.1rc1", "1.1", "2.0"), "crane": ("1.0", "1.0+b1", "1.1~rc1", "1.1")}
    for eco, vs in eco_vers.items():
        for p in ("libz", "core"):
            for v in vs:
                w("/releases", {"ecosystem": eco, "package": p, "version": v, "day": 0}, "F")
    w("/releases", {"ecosystem": "heron", "package": "libz", "version": "1.0.0", "day": 0}, "F")   # 409: 1.0 == 1.0.0
    advs = [("P1", "plain", "libz", "1.2.0", 95), ("W1", "wren", "libz", "1.1.0", 75), ("H1", "heron", "libz", "2.0", 45),
            ("C1", "crane", "core", "1.1", 20), ("W2", "wren", "core", "2.0.0", 60)]
    for aid, eco, p, fixed, sev in advs:
        w("/advisories", {"advisory_id": aid, "ecosystem": eco, "package": p, "ranges": [{"introduced": None, "fixed": fixed}],
                          "severity": sev, "likelihood": 10, "day": 1}, "F")
    for i in range(6):
        w(f"/deployments/d{i}/scans", {"day": 1, "packages": [
            {"package": "libz", "version": "1.0.0"}, {"ecosystem": "wren", "package": "libz", "version": "1.0.0-rc.1"},
            {"ecosystem": "wren", "package": "core", "version": "1.0.0"},
            {"ecosystem": "heron", "package": "libz", "version": "1.0.0" if i % 2 else "1.0"},
            {"ecosystem": "crane", "package": "core", "version": "1.0"}]}, "S")
    w("/deployments/d1/scans", {"day": 1, "packages": [{"package": "libz", "version": "9.9.9"}]}, "S")     # 409
    w("/advisories/P1/exploited", {"day": 2}, "F")
    w("/deployments/d2/changes", {"day": 2, "criticality": 5, "windows": [2, 4]}, "O")
    w("/tokens", {"role": "feed", "token": "F2", "day": 2}, "O")
    w("/tokens", {"team_id": "t1", "token": "T1b", "day": 2}, "O")
    w("/yanks", {"ecosystem": "wren", "package": "libz", "version": "1.1.0", "day": 2}, "F2")
    w("/yanks", {"ecosystem": "wren", "package": "libz", "version": "1.1.0", "day": 2}, "F2")              # 409
    w("/deployments/d3/freezes", {"from": 3, "until": 4, "day": 2}, "T2")
    for day, slots in ((3, 2), (4, 3), (5, 0), (6, 4)):
        w("/plans", {"day": day, "slots": slots}, "O")
    w("/plans", {"day": 4, "slots": 9}, "O")                                                               # 409
    w("/deployments/d0/scans", {"day": 6, "packages": [{"package": "libz", "version": "1.2.0"}]}, "S")
    w("/releases", {"ecosystem": "crane", "package": "libz", "version": "3.0", "day": 7}, "F2")
    reads2 = {p: raw(a.s2, "GET", p, token="O") for p in READS}
    s, exp2 = raw(a.s2, "GET", "/_test/export")
    check("stage 2 export 200, version 2", s == 200 and json.loads(exp2)["version"] == 2, s)
    check("stage-2 run had 2xx and refusals", any(r[4][0] >= 400 for r in log) and any(r[4][0] < 300 for r in log))
    hi = json.loads(exp2)["state"]["highest_day"]

    s, b = raw(a.s3, "POST", "/_test/import", exp2)
    check("stage 3 imports the stage-2 export (204)", s == 204, (s, b))

    def replays(label):
        diff = [(p, k, res, raw(a.s3, "POST", p, b, "F2" if t in ("F", "F2") else ("T1b" if t == "T1" else t), k))
                for (p, b, t, k, res) in log]
        diff = [d for d in diff if d[2] != d[3]]
        check(f"{label}: every stored response replays byte-identical to stage 2 ({len(log)})", not diff, diff[:3])
        check(f"{label}: stored responses carry no requires/via", not any(b"requires" in r[4][1] or b"\"via\"" in r[4][1]
                                                                          for r in log))

    replays("after import")
    for p, (st2, b2) in reads2.items():
        st3, b3 = raw(a.s3, "GET", p, token="O")
        o3, vias = strip_via(b3)
        check(f"read {p} = stage 2 (exposures without via, each has one)",
              st2 == st3 and json.loads(b2) == o3 and None not in vias, (b2[:200], b3[:200]))
    # as_of: below the floor 422, at it 200 (stage 3 moves on first, so the floor is in the past)
    s, b = raw(a.s3, "POST", "/releases", {"ecosystem": "heron", "package": "core", "version": "3.0", "day": hi + 1,
                                           "requires": [{"package": "libz", "range": {"introduced": "1.1", "fixed": None}}]},
               "F2", "s3-new")
    check("new release uses the stage-3 shape", s == 201 and json.loads(b)["release"] == {
        "ecosystem": "heron", "package": "core", "version": "3.0", "day": hi + 1,
        "requires": [{"package": "libz", "range": {"introduced": "1.1", "fixed": None}}]}, b)
    s, b = raw(a.s3, "POST", "/releases", {"ecosystem": "wren", "package": "core", "version": "3.0.0", "day": hi + 1},
               "F2", "s3-new2")
    check("release without requires shows []", s == 201 and json.loads(b)["release"]["requires"] == [], b)

    def floor_checks(label):
        for path in ("/summary", "/exposures", "/deployments/d0"):
            sep = "&" if "?" in path else "?"
            check(f"{label}: {path} as_of={hi - 1} (below the floor) -> 422",
                  raw(a.s3, "GET", f"{path}{sep}as_of={hi - 1}", token="O")[0] == 422)
            check(f"{label}: {path} as_of=0 -> 422", raw(a.s3, "GET", f"{path}{sep}as_of=0", token="O")[0] == 422)
        for p in READS:
            if p.startswith("/advisories"):
                continue
            sep = "&" if "?" in p else "?"
            st3, b3 = raw(a.s3, "GET", f"{p}{sep}as_of={hi}", token="O")
            o3, _ = strip_via(b3)
            check(f"{label}: {p} as_of={hi} (the floor) = stage 2's read at the end of day {hi}",
                  st3 == 200 and o3 == json.loads(reads2[p][1]), (reads2[p][1][:150], b3[:150]))

    floor_checks("after import")
    s, b = raw(a.s3, "GET", "/exposures", token="O")
    o = json.loads(b)
    check("exposures carry via, all four ecosystems kept", all("via" in e for e in o["exposures"])
          and {e["ecosystem"] for e in o["exposures"]} == {"plain", "wren", "heron", "crane"}, o["exposures"][:2])
    s, b = raw(a.s3, "GET", "/_test/export")
    check("stage-2 plans carried over (days 3-6, same bytes)", [json.dumps(p, separators=(",", ":")) for p in
          json.loads(b)["state"]["plans"]][:4] == [json.dumps(p, separators=(",", ":"))
                                                   for p in json.loads(exp2)["state"]["plans"]], b[:100])
    s, b = raw(a.s3, "POST", "/releases", {"package": "libz", "version": "5.0.0", "day": hi - 1}, "F2", "s3-stale")
    check("highest day carried over (stale_time)", s == 409 and json.loads(b)["error"]["code"] == "stale_time", b)
    s, b = raw(a.s3, "POST", "/yanks", {"ecosystem": "wren", "package": "libz", "version": "1.1.0", "day": hi + 1},
               "F2", "s3-yank")
    check("yanks carried over (already_yanked)", s == 409 and json.loads(b)["error"]["code"] == "already_yanked", b)
    s, b = raw(a.s3, "POST", "/plans", {"day": hi + 2, "slots": 5}, "O", "s3-plan")
    check("next plan accepted", s == 201, b)
    s, exp3 = raw(a.s3, "GET", "/_test/export")
    check("stage-3 export, version 3", s == 200 and json.loads(exp3)["version"] == 3)
    raw(a.s3, "POST", "/_test/reset", fx)
    check("stage-3 re-import 204", raw(a.s3, "POST", "/_test/import", exp3)[0] == 204)
    s, exp4 = raw(a.s3, "GET", "/_test/export")
    check("stage-3 export round-trips after the stage-2 import", exp4 == exp3)
    replays("after the stage-3 round trip")
    floor_checks("after the stage-3 round trip")
    edited = json.loads(exp2)
    edited["state"]["highest_day"] = 0
    check("edited stage-2 export refused", raw(a.s3, "POST", "/_test/import", edited)[0] == 422)
    check("byte-edited stage-2 export refused", raw(a.s3, "POST", "/_test/import",
                                                    exp2.replace(b'"severity":95', b'"severity":96'))[0] == 422)
    s, exp5 = raw(a.s3, "GET", "/_test/export")
    check("state unchanged after the refusals", exp5 == exp3)
    print("PASS" if not FAILS else f"FAIL {len(FAILS)}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
