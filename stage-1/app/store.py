"""Durable storage: an fsync'd snapshot plus an fsync'd append-only journal.

snapshot.json = {"gen": n, "doc": <export document>}
journal.log   = one JSON line per completed idempotent POST, tagged with "g": n.

A journal line is written and fsync'd before its response is sent. Reset and
import write a new snapshot with gen+1 and then truncate the journal; journal
lines with a different gen are ignored, so a crash between the two steps is
harmless. A torn final line (process killed mid-write) is dropped: its response
was never sent.
"""
import json
import os

from core import State


def _fsync_dir(path):
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


class Store:
    def __init__(self, data_dir):
        self.dir = data_dir
        os.makedirs(data_dir, exist_ok=True)
        self.snap_path = os.path.join(data_dir, "snapshot.json")
        self.journal_path = os.path.join(data_dir, "journal.log")
        self.gen = 0
        self.jf = None

    # ---- boot

    def load(self, replay_fn):
        """Return the restored State. replay_fn(state, entry) re-applies one journal line."""
        state = State()
        if os.path.exists(self.snap_path):
            with open(self.snap_path, "rb") as f:
                snap = json.loads(f.read())
            self.gen = snap["gen"]
            state = State.from_doc(snap["doc"])
        if os.path.exists(self.journal_path):
            with open(self.journal_path, "rb") as f:
                data = f.read()
            for raw in data.split(b"\n"):
                if not raw.strip():
                    continue
                try:
                    entry = json.loads(raw)
                except ValueError:
                    break  # torn tail
                if entry.get("g") != self.gen:
                    continue
                replay_fn(state, entry)
        # compact: fold the journal into a fresh snapshot
        self.write_snapshot(state)
        return state

    # ---- writes

    def write_snapshot(self, state):
        gen = self.gen + 1
        doc = state.export_doc()
        tmp = self.snap_path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(json.dumps({"gen": gen, "doc": doc}, separators=(",", ":"),
                               ensure_ascii=False).encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.snap_path)
        _fsync_dir(self.dir)
        self.gen = gen
        if self.jf is not None:
            self.jf.close()
        self.jf = open(self.journal_path, "wb")  # truncate
        self.jf.flush()
        os.fsync(self.jf.fileno())
        _fsync_dir(self.dir)

    def append(self, entry):
        entry["g"] = self.gen
        line = json.dumps(entry, separators=(",", ":"), ensure_ascii=False).encode("utf-8") + b"\n"
        self.jf.write(line)
        self.jf.flush()
        os.fsync(self.jf.fileno())
