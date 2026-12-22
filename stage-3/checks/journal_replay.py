"""S1-06 / S1-14 / S1-15 own check, in-process (no HTTP, no Docker).

Drives server.handle() against a Store in a temp dir, then:
1. reloads the state from snapshot + journal (as a restart does) and checks the
   export text and every stored idempotent response are identical, including
   accepted plans, whose journal line carries no response text (it is rebuilt
   from the journaled upgrades);
2. checks the cached export text equals canon(to_doc_state()), that an export
   imports back to the identical export, and that a stored plan response in the
   export is a reference to the plan;
3. checks import refuses a document whose plan reference points nowhere even
   with a valid checksum, and an edited plan with the old checksum.

  python checks/journal_replay.py
"""
import hashlib
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import core  # noqa: E402
import server  # noqa: E402
import store  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        FAILS.append((name, detail))


def req(method, path, tok, body=None, key=None):
    h = server.Headers()
    h.add("Authorization", "Bearer " + tok)
    if key:
        h.add("Idempotency-Key", key)
    st, resp, _ = server.handle(method, path, h, json.dumps(body).encode() if body is not None else b"")
    server.STORE.durable = server.STORE.fsync_journal()
    return st, server.encode(resp)


def boot(d):
    server.STORE = store.Store(d)
    server.STATE = server.STORE.load(server.replay_entry)


def main():
    d = tempfile.mkdtemp()
    boot(d)
    fx = {"teams": [{"team_id": "t1", "token": "T1"}, {"team_id": "t2", "token": "T2"}],
          "deployments": [{"deployment_id": f"d{i}", "team_id": "t1" if i % 2 else "t2", "criticality": i % 5 + 1,
                           "windows": [i % 7, (i + 3) % 7]} for i in range(12)],
          "feed_token": "F", "scanner_token": "S", "ops_token": "O"}
    check("reset", server.handle_public("reset", json.dumps(fx).encode())[0] == 204)
    sent = {}

    def w(method, path, tok, body, key):
        sent[(tok, key)] = (method, path, tok, body, key, req(method, path, tok, body, key))

    for p in range(4):
        for m in range(6):
            w("POST", "/releases", "F", {"package": f"p{p}", "version": f"1.{m}.0", "day": 0}, f"r{p}.{m}")
    for i in range(10):
        w("POST", "/advisories", "F", {"advisory_id": f"A{i}", "package": f"p{i % 4}",
                                        "ranges": [{"introduced": "1.0.0", "fixed": f"1.{1 + i % 5}.0"}],
                                        "severity": 10 * i, "likelihood": 3, "day": 0}, f"a{i}")
    for i in range(12):
        w("POST", f"/deployments/d{i}/scans", "S",
          {"day": 0, "packages": [{"package": f"p{j}", "version": "1.0.0"} for j in range(4)]}, f"s{i}")
    w("POST", "/advisories/A3/exploited", "F", {"day": 1}, "x3")
    w("POST", "/tokens", "O", {"team_id": "t1", "token": "T1b", "day": 1}, "tok1")
    for day in range(1, 15):
        w("POST", "/plans", "O", {"day": day, "slots": 3}, f"plan{day}")
        w("POST", "/plans", "O", {"day": day, "slots": 3}, f"again{day}")  # 409 already_planned
        w("POST", f"/deployments/d{day % 12}/scans", "S",
          {"day": day, "packages": [{"package": f"p{j}", "version": f"1.{day % 6}.0"} for j in range(4)]}, f"u{day}")
    w("POST", "/plans", "O", {"day": 15, "slots": 0}, "plan15")
    check("some plans accepted", sum(1 for v in sent.values() if v[1] == "/plans" and v[5][0] == 201) == 15)
    check("refused plans stored", sum(1 for v in sent.values() if v[1] == "/plans" and v[5][0] == 409) == 14)
    lines = open(server.STORE.journal_path, "rb").read().split(b"\n")
    plan_lines = [json.loads(x) for x in lines if x.strip() and json.loads(x)["n"] == "plan"]
    check("accepted plan lines carry no response text",
          all(("r" in e) == (e["s"] != 201) for e in plan_lines) and len(plan_lines) == 29)

    before = server.STATE.export_text()
    check("export text == canon(to_doc_state())", server.STATE.state_text() == core.canon(server.STATE.to_doc_state()))
    doc = json.loads(before)
    stored = doc["state"]["idempotency"]["ops"]
    check("plan responses exported by reference",
          all(("plan_day" in r) == (r["status"] == 201 and r["path"] == "/plans") for r in stored.values()))

    # restart: snapshot (from reset) + journal replay
    boot(d)
    check("restart: export identical", server.STATE.export_text() == before)
    same = all(req(m, p, t, b, k) == resp for (m, p, t, b, k, resp) in sent.values())
    check("restart: every stored response replays byte-identical", same)

    # import round trip
    check("import 204", server.handle_public("import", before.encode())[0] == 204)
    check("import: export identical", server.STATE.export_text() == before)
    check("import: every stored response replays byte-identical",
          all(req(m, p, t, b, k) == resp for (m, p, t, b, k, resp) in sent.values()))
    boot(d)
    check("restart after import: export identical", server.STATE.export_text() == before)

    # refusals (S1-15): bad plan reference even with a valid checksum; edited plan
    st = json.loads(before)["state"]
    k = next(k for k, r in st["idempotency"]["ops"].items() if "plan_day" in r)
    st["idempotency"]["ops"][k]["plan_day"] = 99
    text = core.canon(st)
    forged = {"format": "exposure-state", "version": 1, "state": st,
              "checksum": hashlib.sha256((core.CHECKSUM_SALT + text).encode()).hexdigest()}
    check("import refuses a dangling plan reference", server.handle_public("import", json.dumps(forged).encode())[0] == 422)
    st = json.loads(before)["state"]
    st["plans"][0]["upgrades"] = []
    edited = dict(json.loads(before), state=st)
    check("import refuses an edited plan", server.handle_public("import", json.dumps(edited).encode())[0] == 422)
    check("state unchanged after refusals", server.STATE.export_text() == before)

    print(f"{'PASS' if not FAILS else 'FAIL'}: {len(FAILS)} failures")
    for f in FAILS:
        print("  ", f[0], str(f[1])[:300])
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
