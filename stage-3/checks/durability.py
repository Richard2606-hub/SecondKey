"""S1-06 / S1-43 / S3-19 (stage 3: yanks, freezes, mixed ecosystems, releases with
requirements, as_of history) own check: hard kill and restart keep every sent response true.

  python checks/durability.py --base http://localhost:9123 --container exp-b1

1. Reset, then a stream of writes from 20 threads; record every response received.
2. `docker kill -s KILL` while writes are in flight, then `docker start`.
3. After restart: every recorded request replayed with its key returns the
   identical stored response; highest day is unchanged (a write one day below it
   is stale); reads agree with the recorded effects.
4. S3-19: every as_of answer (summary, all exposure pages, every deployment) for
   every day 0..highest is read, the container is killed again and started,
   and every as_of answer must be byte-identical.
"""
import argparse
import http.client
import json
import subprocess
import sys
import threading
import time
import urllib.parse

BASE = None


def req(method, path, body=None, token=None, key=None, timeout=10):
    u = urllib.parse.urlparse(BASE)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout)
    h = {}
    if token:
        h["Authorization"] = "Bearer " + token
    if key:
        h["Idempotency-Key"] = key
    data = json.dumps(body).encode() if body is not None else None
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    txt = r.read()
    c.close()
    return r.status, (json.loads(txt) if txt else None)


def wait_health():
    for _ in range(600):
        try:
            if req("GET", "/health", timeout=1)[0] == 200:
                return
        except OSError:
            pass
        time.sleep(0.1)
    raise SystemExit("service did not come back")


def main():
    global BASE
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--container", required=True)
    a = ap.parse_args()
    BASE = a.base
    fx = {"teams": [{"team_id": "t1", "token": "T1"}],
          "deployments": [{"deployment_id": f"d{i}", "team_id": "t1", "criticality": 3, "windows": [0, 1, 2, 3, 4, 5, 6]}
                          for i in range(20)],
          "feed_token": "F", "scanner_token": "S", "ops_token": "O"}
    assert req("POST", "/_test/reset", fx)[0] == 204
    log = []  # (method, path, body, token, key, status, resp)
    lk = threading.Lock()

    inflight_days = []  # requests that got no response (in flight at the kill)

    def send(path, body, token, key):
        try:
            s, o = req("POST", path, body, token, key)
        except (OSError, http.client.HTTPException):
            with lk:
                inflight_days.append(body["day"])
            return None
        with lk:
            log.append((path, body, token, key, s, o))
        return s

    send("/advisories", {"advisory_id": "A1", "ecosystem": "heron", "package": "p1", "ranges": [{"introduced": None, "fixed": "5.0"}],
                         "severity": 95, "likelihood": 1, "day": 0}, "F", "adv")
    send("/tokens", {"role": "feed", "token": "F2", "day": 0}, "O", "rot")
    stop = threading.Event()

    t0 = time.perf_counter()

    def worker(w):
        i = 0
        while not stop.is_set():
            # one shared clock, 5 days a second: a worker whose requests are
            # answered fast (409s) cannot run ahead and make the others stale
            day = int((time.perf_counter() - t0) * 5)
            k = f"w{w}-{i}"
            if w == 0:
                send("/plans", {"day": day, "slots": 3}, "O", k)
            elif w < 10:
                eco = ("plain", "heron", "wren")[w % 3]
                ver = f"{w}.{i}" if eco == "heron" else f"{w}.{i}.0"
                body = {"ecosystem": eco, "package": f"p{w % 3}", "version": ver, "day": day}
                if w % 2:                    # stage 3: requirements (on a package with no release)
                    body["requires"] = [{"package": "px", "range": {"introduced": None, "fixed": None}}]
                send("/releases", body, "F2", k)
            elif w < 12:                     # stage 2: yanks of earlier releases
                with lk:
                    rel = [b for (p, b, t, kk, s, o) in log if p == "/releases" and s == 201]
                if rel:
                    b = rel[(i * 5 + w) % len(rel)]
                    send("/yanks", {"ecosystem": b["ecosystem"], "package": b["package"], "version": b["version"],
                                    "day": day}, "F2", k)
            elif w < 14:                     # stage 2: freezes
                send("/freezes", {"deployment_id": f"d{w + 6}", "from": day + 1, "until": day + 3, "day": day}, "O", k)
            else:
                did = f"d{w}"
                with lk:
                    rel = [(b["ecosystem"], b["package"], b["version"]) for (p, b, t, kk, s, o) in log
                           if p == "/releases" and s == 201]
                if rel:
                    eco, pk, ver = rel[(i * 7 + w) % len(rel)]
                    send(f"/deployments/{did}/scans",
                         {"day": day, "packages": [{"ecosystem": eco, "package": pk, "version": ver}]}, "S", k)
            i += 1

    ths = [threading.Thread(target=worker, args=(w,), daemon=True) for w in range(20)]
    for t in ths:
        t.start()
    time.sleep(4)
    subprocess.run(["docker", "kill", "-s", "KILL", a.container], check=True, capture_output=True)
    stop.set()
    for t in ths:
        t.join(timeout=15)
    snapshot = list(log)
    subprocess.run(["docker", "start", a.container], check=True, capture_output=True)
    wait_health()
    fails = 0
    highest = 0
    for path, body, token, key, s, o in snapshot:
        tok = "F2" if token in ("F", "F2") else token
        s2, o2 = req("POST", path, body, tok, key)
        if (s2, o2) != (s, o):
            fails += 1
            print("MISMATCH", path, key, (s, o), (s2, o2))
        if s in (200, 201):
            highest = max(highest, body["day"])
    # A write may be on disk without its response having reached us (killed
    # between fsync and send), so the day may exceed what we saw, but only up to
    # a request that was in flight; it may never drop below a day we were told.
    s, summ = req("GET", "/summary", token="O")
    allowed = max([highest] + inflight_days)
    if not (highest <= summ["day"] <= allowed):
        fails += 1
        print("highest day changed", summ["day"], "seen", highest, "in flight up to", allowed)
    elif summ["day"] != highest:
        print(f"note: day {summ['day']} came from a request in flight at the kill (seen {highest})")
    s, o = req("POST", "/releases", {"package": "zz", "version": "1.0.0", "day": max(highest - 1, 0)}, "F2", "after")
    if highest > 0 and not (s == 409 and o["error"]["code"] == "stale_time"):
        fails += 1
        print("stale check after restart", s, o)
    if req("POST", "/releases", {"package": "q", "version": "1.0.0", "day": 0}, "F", "x")[0] != 401:
        fails += 1
        print("rotated-away token came back")
    # S3-19: as_of answers survive a second hard kill
    hi = req("GET", "/summary", token="O")[1]["day"]

    def raw_get(path):
        u = urllib.parse.urlparse(BASE)
        c = http.client.HTTPConnection(u.hostname, u.port, timeout=30)
        c.request("GET", path, headers={"Authorization": "Bearer O"})
        r = c.getresponse()
        out = r.status, r.read()
        c.close()
        return out

    def asof_dump():
        out = {}
        for d in range(0, hi + 1):
            out[f"/summary?as_of={d}"] = raw_get(f"/summary?as_of={d}")
            after = ""
            while True:
                path = f"/exposures?limit=500&as_of={d}" + after
                st, b = out[path] = raw_get(path)
                o = json.loads(b)
                if st != 200 or not o["has_more"]:
                    break
                e = o["exposures"][-1]
                after = f"&after={e['deployment_id']}/{e['advisory_id']}"
            for i in range(20):
                out[f"/deployments/d{i}?as_of={d}"] = raw_get(f"/deployments/d{i}?as_of={d}")
        return out

    before = asof_dump()
    bad200 = [p for p, (st, b) in before.items() if st != 200]
    if bad200:
        fails += 1
        print("as_of reads not 200", bad200[:5])
    subprocess.run(["docker", "kill", "-s", "KILL", a.container], check=True, capture_output=True)
    subprocess.run(["docker", "start", a.container], check=True, capture_output=True)
    wait_health()
    after = asof_dump()
    diff = [p for p in before if before[p] != after.get(p)]
    print(f"as_of answers for days 0..{hi}: {len(before)} read before and after a second kill -9; differ: {len(diff)}")
    if diff:
        fails += 1
        print("as_of differs after restart", diff[:5])
    ok2xx = sum(1 for e in snapshot if e[4] in (200, 201))
    for path in ("/yanks", "/freezes"):
        n = sum(1 for e in snapshot if e[0] == path and e[4] in (200, 201))
        print(f"{path}: {n} accepted before the kill")
        if n == 0:
            fails += 1
    print(f"responses recorded before kill: {len(snapshot)} ({ok2xx} 2xx); highest day {highest}; mismatches {fails}")
    print("PASS" if not fails else "FAIL")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
