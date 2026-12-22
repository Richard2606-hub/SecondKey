"""Import readings agree (stage-2 FAIL 1 fix): for each export document given,
State.from_export_bytes (the fast reading of a document exactly as a service
wrote it) and State.from_doc(json.loads(...)) (the JSON reading, as before)
build states with byte-identical exports; altered documents are refused (422)
or, when only their layout changed (whitespace, key order, which the checksum
over canon(state) does not see), read as JSON to the same state.

  py -3.12 checks/import_equivalence.py <export.json> [...]
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
import core  # noqa: E402
from core import ApiError, State  # noqa: E402

FAILS = 0


def check(name, ok, extra=""):
    global FAILS
    print(("ok   " if ok else "FAIL ") + name + (f"  {extra}" if extra else ""), flush=True)
    FAILS += not ok


def server_read(raw):
    """What POST /_test/import does: fast reading, else JSON reading. -> (state or None, status)"""
    try:
        st = State.from_export_bytes(raw)
        if st is None:
            st = State.from_doc(json.loads(raw))
        return st, 204
    except ApiError as e:
        return None, e.status
    except ValueError:
        return None, 422


def main():
    for path in sys.argv[1:]:
        raw = open(path, "rb").read()
        name = os.path.basename(path)
        fast = State.from_export_bytes(raw)
        check(f"{name}: fast reading accepts it", fast is not None)
        slow = State.from_doc(json.loads(raw))
        fb, sb = fast.export_bytes() if fast else b"", slow.export_bytes()
        check(f"{name}: both readings give the same state (export {len(sb) / 1e6:.1f} MB)", fb == sb)
        if fast is not None and fast.import_bytes is not None:
            check(f"{name}: fast snapshot bytes are the document itself", fast.import_bytes is raw and sb == raw)
        # plan responses replay as sent: stored plan references expand identically
        same_idem = all(fast.idem[c][k][4] == slow.idem[c][k][4] for c in slow.idem for k in slow.idem[c]) \
            if fast else False
        check(f"{name}: stored responses identical in both readings", same_idem)
        # altered documents
        mid = raw.rfind(b'"version":"', 0, len(raw) // 2 + len(raw) // 4)
        cases = {
            "one byte of a version changed": raw[:mid + 11] + (b"9" if raw[mid + 11:mid + 12] != b"9" else b"8")
            + raw[mid + 12:],
            "truncated": raw[:-40],
            "checksum altered": raw[:-3] + (b"0" if raw[-3:-2] != b"0" else b"1") + raw[-2:],
            "plans array emptied": raw.replace(b',"plans":[{', b',"plans":[],"x":[{', 1),
        }
        for what, doc in cases.items():
            st, status = server_read(doc)
            check(f"{name}: {what} -> refused", st is None and status == 422, f"status {status}")
        # layout only: same state, different bytes -> JSON reading, same result
        obj = json.loads(raw)
        spaced = json.dumps(obj, indent=1).encode()
        check(f"{name}: whitespace layout declined by the fast reading", State.from_export_bytes(spaced) is None)
        st, status = server_read(spaced)
        check(f"{name}: whitespace layout read as JSON to the same state",
              st is not None and st.export_bytes() == sb, f"status {status}")
        reordered = json.dumps({"checksum": obj["checksum"], "state": obj["state"], "version": obj["version"],
                                "format": obj["format"]}, separators=(",", ":"), ensure_ascii=False).encode()
        st, status = server_read(reordered)
        check(f"{name}: key order changed, read as JSON to the same state",
              st is not None and st.export_bytes() == sb, f"status {status}")
    print("PASS" if not FAILS else f"FAIL: {FAILS} failures")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
