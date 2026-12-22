"""Client-side timing of POST /_test/import for saved export documents, each
followed by GET /_test/export and a byte comparison (an import of an export
of this service must round-trip exactly; a stage-1 document is converted, so
it is only timed and its re-export imported once more).

  python import_timing.py --base http://127.0.0.1:8080 --file A.json [--file B.json] [--repeat 3]
"""
import argparse
import http.client
import sys
import time
from urllib.parse import urlsplit


def req(base, method, path, body=None):
    u = urlsplit(base)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=120)
    c.request(method, path, body=body, headers={"Content-Type": "application/json"} if body else {})
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8080")
    ap.add_argument("--file", action="append", required=True)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--limit", type=float, default=4.0)
    a = ap.parse_args()
    worst, bad = 0.0, 0
    for f in a.file:
        raw = open(f, "rb").read()
        for i in range(a.repeat):
            t = time.perf_counter()
            s, _ = req(a.base, "POST", "/_test/import", raw)
            dt = time.perf_counter() - t
            worst = max(worst, dt)
            t = time.perf_counter()
            s2, exp = req(a.base, "GET", "/_test/export")
            de = time.perf_counter() - t
            same = exp == raw
            print(f"{f}: {len(raw) / 1e6:.1f} MB import {s} {dt:.3f}s  export {s2} {de:.3f}s "
                  f"{'byte-identical' if same else 'differs (%d bytes)' % len(exp)}", flush=True)
            if s != 204 or s2 != 200:
                bad += 1
            if not same:
                t = time.perf_counter()
                s3, _ = req(a.base, "POST", "/_test/import", exp)
                d3 = time.perf_counter() - t
                s4, exp2 = req(a.base, "GET", "/_test/export")
                ok = s3 == 204 and exp2 == exp
                worst = max(worst, d3)
                print(f"  re-import of that export {s3} {d3:.3f}s, round-trip {'byte-identical' if ok else 'DIFFERS'}",
                      flush=True)
                bad += not ok
    print(f"worst import {worst:.3f}s (limit {a.limit}s) {'PASS' if worst < a.limit and not bad else 'FAIL'}")
    sys.exit(0 if worst < a.limit and not bad else 1)


if __name__ == "__main__":
    main()
