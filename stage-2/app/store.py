"""Durable storage: an fsync'd snapshot plus an append-only journal with group commit.

snapshot.json = {"gen": n, "doc": <export document>}
journal.log   = one JSON line per completed idempotent POST, tagged with "g": n.

append() writes a line to the OS and returns its sequence number; the caller
must wait until `durable >= seq` (see server.Syncer) before sending any
response that depends on it. One fsync covers every line written before it
started, so concurrent writers share fsyncs. Reset and import write a new
snapshot with gen+1 (fsync'd inline) and then truncate the journal; journal
lines with another gen are ignored, so a crash between the two steps is
harmless. A torn final line (process killed mid-write) is dropped: its
response was never sent.
"""
import json
import os
import re
import threading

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


# fdatasync also flushes the file size, which is all an append changes besides data.
_datasync = getattr(os, "fdatasync", os.fsync)


class Store:
    def __init__(self, data_dir):
        self.dir = data_dir
        os.makedirs(data_dir, exist_ok=True)
        self.snap_path = os.path.join(data_dir, "snapshot.json")
        self.journal_path = os.path.join(data_dir, "journal.log")
        self.gen = 0
        self.jf = None
        self.written = 0   # sequence number of the last line handed to the OS
        self.durable = 0   # every line with seq <= durable is on disk

    # ---- boot

    def load(self, replay_fn):
        """Return the restored State. replay_fn(state, entry) re-applies one journal line."""
        state = State()
        if os.path.exists(self.snap_path):
            with open(self.snap_path, "rb") as f:
                data = f.read()
            # {"gen":N,"doc":<export document>}: the document is read fast when it can be
            m = re.match(rb'\{"gen":(0|[1-9][0-9]*),"doc":', data)
            st = State.from_export_bytes(data[m.end():-1]) if m and data.endswith(b"}") else None
            if st is not None:
                self.gen, state = int(m.group(1)), st
                st.import_bytes = None
            else:
                snap = json.loads(data)
                self.gen = snap["gen"]
                state = State.from_doc(snap["doc"])
            del data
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
        self.jf = open(self.journal_path, "ab")
        # compact: fold the journal into a fresh snapshot
        self.write_snapshot(state)
        return state

    # ---- writes

    def write_snapshot(self, state, doc=None):
        """Persist `state` as the new base and empty the journal. Everything
        written so far is covered by the snapshot, so it counts as durable.
        `doc`, when given, is state.export_bytes() already computed."""
        self.finish_snapshot(self.begin_snapshot(state.export_bytes() if doc is None else doc, thread=False))

    def begin_snapshot(self, doc, thread=True):
        """Start writing the export document `doc` as the next snapshot's
        temporary file, in a thread (file writes and fsync release the GIL), so
        an import can be checked meanwhile. finish_snapshot() puts it in place;
        drop_snapshot() discards it. Only the event loop calls these, one at a time."""
        gen = self.gen + 1
        tmp = self.snap_path + ".tmp"
        box = {}

        def run():
            try:
                with open(tmp, "wb") as f:
                    f.write(b'{"gen":%d,"doc":' % gen)
                    f.write(doc)
                    f.write(b"}")
                    f.flush()
                    os.fsync(f.fileno())
            except BaseException as e:   # re-raised by finish_snapshot
                box["error"] = e

        if thread:
            th = threading.Thread(target=run)
            th.start()
        else:
            th = None
            run()
        return th, box, gen, tmp

    def drop_snapshot(self, pending):
        th, box, gen, tmp = pending
        if th is not None:
            th.join()
        try:
            os.remove(tmp)
        except OSError:
            pass

    def finish_snapshot(self, pending):
        th, box, gen, tmp = pending
        if th is not None:
            th.join()
        if "error" in box:
            raise box["error"]
        os.replace(tmp, self.snap_path)
        _fsync_dir(self.dir)
        self.gen = gen
        # truncate in place: the fd stays valid for any fsync running in another thread
        self.jf.flush()
        os.ftruncate(self.jf.fileno(), 0)
        self.jf.seek(0)
        os.fsync(self.jf.fileno())
        self.durable = self.written

    def append(self, entry):
        entry["g"] = self.gen
        line = json.dumps(entry, separators=(",", ":"), ensure_ascii=False).encode("utf-8") + b"\n"
        self.jf.write(line)
        self.jf.flush()
        self.written += 1
        return self.written

    def fsync_journal(self):
        """Blocking; safe to run in a worker thread. Returns the seq it covers."""
        target = self.written
        _datasync(self.jf.fileno())
        return target
