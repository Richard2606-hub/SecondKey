"""Import cost, in-process: build a mixed-ecosystem quarter, export it, then time
what POST /_test/import does (json parse, State.from_doc, snapshot write) and
check the import round-trips. --profile prints the top functions.

  python checks/import_profile.py [--dims 120,40,20,240,15,90] [--profile]
"""
import argparse
import cProfile
import json
import os
import pstats
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "app"))
sys.path.insert(0, HERE)
import core  # noqa: E402
import store  # noqa: E402
import quarter_sim  # noqa: E402


SLOW = False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dims", default="120,40,20,240,15,90")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--profile", action="store_true")
    ap.add_argument("--slow", action="store_true", help="skip the fast reading (from_export_bytes)")
    ap.add_argument("--save", help="write the export here and exit")
    ap.add_argument("--load", help="time importing this export instead of building one")
    ap.add_argument("--slots", type=int, default=0, help="force every day's slots (0 = the world's)")
    a = ap.parse_args()
    global SLOW
    SLOW = a.slow
    dims = tuple(int(x) for x in a.dims.split(","))
    if a.load:
        raw = open(a.load, "rb").read()
        return time_import(raw, a.profile)
    world = quarter_sim.build_world(a.seed, *dims)
    if a.slots:
        world = world[:4] + ([a.slots] * len(world[4]),)
    t0 = time.perf_counter()
    _, st, _, _ = quarter_sim.run_quarter(world, "ours")
    # stored responses, as a live service would hold them (one per request)
    for i in range(len(st.releases)):
        st.put_idem("feed", f"k{i}", "POST", "/releases", "{}", 201, '{"release":{}}', None)
    print(f"built in {time.perf_counter() - t0:.1f}s: deps {len(st.deps)} releases {len(st.releases)} "
          f"advisories {len(st.advs)} open {len(st.open)} closed {len(st.closed)} plans {len(st.plans)} "
          f"yanks {len(st.yanks)}")
    raw = st.export_bytes()
    print(f"export {len(raw) / 1e6:.1f} MB")
    if a.save:
        open(a.save, "wb").write(raw)
        return
    time_import(raw, a.profile)


def time_import(raw, profile):
    print(f"importing {len(raw) / 1e6:.1f} MB")
    tmp = tempfile.mkdtemp()
    s = store.Store(tmp)
    s.jf = open(os.path.join(tmp, "journal.log"), "ab")

    def do_import():
        t = time.perf_counter()
        # as the server reads an import: fast reading first, JSON (from_doc) if it declines
        new = None if SLOW else core.State.from_export_bytes(raw)
        t1 = time.perf_counter()
        if new is None:
            new = core.State.from_doc(json.loads(raw))
        t2 = time.perf_counter()
        doc, new.import_bytes = new.import_bytes, None
        s.write_snapshot(new, doc)
        t3 = time.perf_counter()
        return new, (t1 - t, t2 - t1, t3 - t2)

    if profile:
        pr = cProfile.Profile()
        pr.enable()
        new, times = do_import()
        pr.disable()
        pstats.Stats(pr).sort_stats("cumulative").print_stats(30)
        pstats.Stats(pr).sort_stats("tottime").print_stats(20)
    else:
        new, times = do_import()
    print("fast %.3fs  json+from_doc %.3fs  snapshot %.3fs  total %.3fs" % (*times, sum(times)))
    ok = new.export_bytes() == raw
    print("round-trip", "OK" if ok else "DIFFERS")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
