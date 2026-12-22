"""S1-05 own check (exact planner burst). Run inside the server network namespace:
  docker run --rm --network container:<server> -v <stage-1>/checks:/c:ro python:3.12-slim python /c/exposures_burst_mp.py [httpclient|urllib]
Needs the 54,000-exposure fixture from read_burst.py (token O, port 8080).
50 client processes (no shared GIL), each issuing 10 GET /exposures?limit=500 on
fresh connections; 500 requests per round, 50 in flight. Timing covers request+full read."""
import http.client, json, time, sys, urllib.request
from multiprocessing import Pool
def worker(args):
    w, client = args
    out = []
    op = urllib.request.build_opener(urllib.request.ProxyHandler({})) if client == "urllib" else None
    for i in range(10):
        t = time.perf_counter()
        if client == "urllib":
            with op.open(urllib.request.Request("http://127.0.0.1:8080/exposures?limit=500", headers={"Authorization": "Bearer O"}), timeout=12) as r:
                b = r.read()
        else:
            c = http.client.HTTPConnection("127.0.0.1", 8080, timeout=12)
            c.request("GET", "/exposures?limit=500", headers={"Authorization": "Bearer O"})
            b = c.getresponse().read(); c.close()
        out.append(time.perf_counter() - t)
        assert len(json.loads(b)["exposures"]) == 500
    return out
if __name__ == "__main__":
    client = sys.argv[1] if len(sys.argv) > 1 else "httpclient"
    with Pool(50) as pool:
        pool.map(worker, [(w, client) for w in range(50)])  # warm the processes
        for rnd in range(3):
            t0 = time.perf_counter()
            ts = sorted(x for r in pool.map(worker, [(w, client) for w in range(50)]) for x in r)
            print(f"[multiprocess {client}] round {rnd}: 500 x GET /exposures?limit=500, 50 in flight: "
                  f"p50 {ts[250]*1000:.0f} ms p99 {ts[494]*1000:.0f} ms max {ts[-1]*1000:.0f} ms  wall {time.perf_counter()-t0:.2f}s", flush=True)
