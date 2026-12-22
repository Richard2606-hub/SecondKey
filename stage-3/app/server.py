"""Exposure stage-3 HTTP service (Python 3.12 standard library only)."""
import asyncio
import json
import os
import signal
import sys
import time
import traceback
from datetime import datetime, timezone
from urllib.parse import parse_qs, unquote

import core
from core import ApiError, State, canon, vfail
from store import Store

STATE = None
STORE = None
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard.html"), "rb") as _f:
    DASHBOARD = _f.read()


def log(obj):
    sys.stdout.write(json.dumps(obj, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def err(status, code, message):
    return status, {"error": {"code": code, "message": message}}


def _reject_constant(name):
    raise ValueError(f"invalid JSON constant {name}")


def parse_json(raw):
    if not raw:
        raise vfail("request body is empty")
    try:
        return json.loads(raw, parse_constant=_reject_constant)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise vfail("malformed JSON")


# ------------------------------------------------------------------ routes
# (method, path pattern, name, allowed caller kinds, path id kind)
# path pattern segments: literal or "{x}" placeholder.
ROUTES = [
    ("POST", ("releases",), "release", {"feed"}, None),
    ("POST", ("advisories",), "advisory", {"feed"}, None),
    ("POST", ("advisories", "{id}", "exploited"), "exploited", {"feed"}, "advisory"),
    ("GET", ("advisories", "{id}"), "get_advisory", {"ops"}, "advisory"),
    ("POST", ("deployments", "{id}", "scans"), "scan", {"scanner"}, "deployment"),
    ("GET", ("deployments", "{id}"), "get_deployment", {"team", "ops"}, "deployment"),
    ("POST", ("deployments", "{id}", "changes"), "change", {"ops"}, "deployment"),
    ("GET", ("exposures",), "exposures", {"team", "ops"}, None),
    ("POST", ("plans",), "plan", {"ops"}, None),
    ("POST", ("tokens",), "tokens", {"ops"}, None),
    ("POST", ("yanks",), "yank", {"feed"}, None),
    ("POST", ("freezes",), "freeze", {"team", "ops"}, None),
    ("GET", ("summary",), "summary", {"ops"}, None),
]
PUBLIC = {
    ("GET", ("health",)): "health",
    ("POST", ("_test", "reset")): "reset",
    ("GET", ("_test", "export")): "export",
    ("POST", ("_test", "import")): "import",
    ("GET", ("dashboard",)): "dashboard",
}
IDEMPOTENT = set(core.VALIDATORS)
PARAM_NAME = {"advisory": "advisory_id", "deployment": "deployment_id"}


def match_route(method, path):
    if not path.startswith("/"):
        return None
    raw = path[1:].split("/")
    segs = [unquote(s) for s in raw]
    if any(s == "" for s in segs):
        return None
    key = (method, tuple(segs))
    if key in PUBLIC:
        return ("public", PUBLIC[key], None)
    for m, pat, name, allowed, idkind in ROUTES:
        if m != method or len(pat) != len(segs):
            continue
        pid = None
        ok = True
        for p, s in zip(pat, segs):
            if p == "{id}":
                pid = s
            elif p != s:
                ok = False
                break
        if ok:
            return ("api", (name, allowed, idkind), pid)
    return None


def caller_kind(caller):
    return "team" if caller.startswith("team:") else caller


# ------------------------------------------------------------------ core handler

def handle(method, target, headers, body):
    """Return (status, response obj or None, caller label). Runs on the event loop thread,
    one request at a time, so every request sees and changes state atomically."""
    path, _, query = target.partition("?")
    m = match_route(method, path)
    if m is None:
        return (*err(404, "not_found", "no such route"), "-")
    kind, info, pid = m
    if kind == "public":
        return (*handle_public(info, body), "-")
    name, allowed, idkind = info

    # 1. token
    auth = headers.get("Authorization")
    caller = None
    if auth is not None:
        parts = auth.split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1]:
            caller = STATE.caller_of.get(parts[1])
    if caller is None:
        return (*err(401, "unauthenticated", "missing or unknown bearer token"), "-")
    # 2. permission
    ck = caller_kind(caller)
    if ck not in allowed:
        return (*err(403, "forbidden", "caller may not make this call"), caller)
    # 3. path ids
    params = {}
    if name == "freeze":  # the deployment is checked in the state step, against the caller's team
        params["team"] = caller[5:] if ck == "team" else None
    if idkind == "advisory":
        if pid not in STATE.advs:
            return (*err(404, "not_found", "unknown advisory"), caller)
        params["advisory_id"] = pid
    elif idkind == "deployment":
        dep = STATE.deps.get(pid)
        if dep is None or (ck == "team" and dep.team != caller[5:]):
            return (*err(404, "not_found", "unknown deployment"), caller)
        params["deployment_id"] = pid

    if name in IDEMPOTENT:
        # 4. Idempotency-Key, then body
        key = headers.get("Idempotency-Key")
        try:
            if key is None or not (1 <= len(key) <= 200):
                raise vfail("Idempotency-Key header must be 1 to 200 characters")
            obj = parse_json(body)
            validated = core.VALIDATORS[name](obj)
        except ApiError as e:
            return (*err(e.status, e.code, e.message), caller)
        # 5. repeated key
        body_c = canon(obj)
        rec = STATE.idem.get(caller, {}).get(key)
        if rec is not None:
            if rec[0] == method and rec[1] == path and rec[2] == body_c:
                return rec[3], ("raw", rec[4]), caller
            return (*err(409, "idempotency_key_reuse", "key already used with a different request"), caller)
        # 6-7 and effect
        status, resp, extra = STATE.run_op(name, validated, params)
        resp_text = json.dumps(resp, separators=(",", ":"), ensure_ascii=False)
        plan_day = validated["day"] if name == "plan" and status == 201 else None
        STATE.put_idem(caller, key, method, path, body_c, status, resp_text, plan_day)
        STATE.rev += 1
        entry = {"c": caller, "k": key, "n": name, "m": method, "p": path, "a": params,
                 "b": obj, "s": status}
        if plan_day is None:
            entry["r"] = resp_text
        # a new plan's response is rebuilt on replay from the journaled upgrades
        if extra is not None:
            entry["x"] = extra
        STORE.append(entry)
        return status, ("raw", resp_text), caller

    # reads (answers are cached per state revision; any write bumps the revision)
    q = parse_qs(query, keep_blank_values=True)
    if name == "get_advisory":
        return 200, STATE.advs[params["advisory_id"]].record(), caller
    if name == "get_deployment":
        dep = STATE.deps[params["deployment_id"]]
        try:
            d = as_of(q)
        except ApiError as e:
            return (*err(e.status, e.code, e.message), caller)
        if d is None:
            return 200, dep.record(), caller
        return 200, {"deployment": STATE.dep_asof(dep, d)}, caller
    if name == "summary":
        try:
            d = as_of(q)
        except ApiError as e:
            return (*err(e.status, e.code, e.message), caller)
        if d is None:
            return 200, ("raw", cached(("summary",), lambda: json.dumps(STATE.summary(), separators=(",", ":")))), caller
        return 200, ("raw", cached(("summary", d), lambda: json.dumps(STATE.summary_asof(d), separators=(",", ":")))), caller
    if name == "exposures":
        try:
            limit = 100
            if "limit" in q:
                lv = q["limit"][0]
                if not (lv.isascii() and lv.isdigit()) or not (1 <= int(lv) <= 500):
                    raise vfail("limit must be an integer from 1 to 500")
                limit = int(lv)
            after = None
            if "after" in q:
                av = q["after"][0]
                parts = av.split("/")
                if len(parts) != 2 or not all(core.ID_RE.fullmatch(p) for p in parts):
                    raise vfail("after must be <deployment_id>/<advisory_id>")
                after = (parts[0], parts[1])
            eco = None
            if "ecosystem" in q:
                eco = q["ecosystem"][0]
                if eco not in core.ECOSYSTEMS:
                    raise vfail("ecosystem must be one of plain, wren, heron, crane")
            d = as_of(q)
        except ApiError as e:
            return (*err(e.status, e.code, e.message), caller)
        if "deployment_id" in q:
            did = q["deployment_id"][0]
            dep = STATE.deps.get(did)
            if dep is None or (ck == "team" and dep.team != caller[5:]):
                return (*err(404, "not_found", "unknown deployment"), caller)
            scope = ("dep", did)
        elif ck == "team":
            scope = ("team", caller[5:])
        else:
            scope = ("all",)

        def build():
            if scope[0] == "dep":
                dep_ids = [scope[1]]
            elif scope[0] == "team":
                dep_ids = sorted(i for i, dp in STATE.deps.items() if dp.team == scope[1])
            elif d is None:
                dep_ids = sorted(STATE.open_by_dep)
            else:
                dep_ids = sorted(STATE.exp_hist)
            if d is None:
                items, more = STATE.list_exposures(dep_ids, after, limit, eco)
            else:
                items, more = STATE.list_exposures_asof(d, dep_ids, after, limit, eco)
            return '{"exposures":[' + ",".join(items) + '],"has_more":' + ("true" if more else "false") + "}"
        return 200, ("raw", cached(("exposures", scope, after, limit, eco, d), build)), caller
    return (*err(404, "not_found", "no such route"), caller)


def as_of(q):
    """The as_of query parameter: None when absent or the highest accepted day
    (the live answer, byte for byte), else a day from the floor below it."""
    if "as_of" not in q:
        return None
    v = q["as_of"][0]
    if not (v.isascii() and v.isdigit()) or len(v) > 12 or not STATE.asof_ok(int(v)):
        raise vfail(f"as_of must be a day from {STATE.floor} to {STATE.highest}")
    d = int(v)
    return None if d == STATE.highest else d


_CACHE = {"rev": None, "state": None, "map": {}}


def cached(key, build):
    if _CACHE["rev"] != STATE.rev or _CACHE["state"] is not STATE:
        _CACHE["rev"] = STATE.rev
        _CACHE["state"] = STATE
        _CACHE["map"] = {}
    m = _CACHE["map"]
    text = m.get(key)
    if text is None:
        if len(m) > 4096:
            m.clear()
        text = m[key] = build()
    return text


def handle_public(name, body):
    global STATE
    if name == "health":
        return 200, {"status": "ok"}
    if name == "dashboard":
        return 200, ("html", DASHBOARD)
    if name == "export":
        return 200, ("raw", cached(("export",), STATE.export_bytes))
    try:
        if name == "reset":
            obj = parse_json(body)
            core.validate_reset(obj)
            new = State.from_fixture(obj)
        elif body[:1] == b"{" and len(body) > (1 << 20):
            # a large import is most likely an export of this service: its
            # bytes are the next snapshot when it is, so they are written
            # while it is read (fast); anything else is read as JSON, as before
            pending = STORE.begin_snapshot(body)
            try:
                new = State.from_export_bytes(body)
            except BaseException:
                STORE.drop_snapshot(pending)
                raise
            if new is not None and new.import_bytes is body:
                new.import_bytes = None
                STORE.finish_snapshot(pending)
                STATE = new
                return 204, None
            STORE.drop_snapshot(pending)
            if new is None:
                new = State.from_doc(parse_json(body))
        else:
            new = State.from_export_bytes(body)
            if new is None:
                new = State.from_doc(parse_json(body))
    except ApiError as e:
        return err(e.status, e.code, e.message)
    doc, new.import_bytes = new.import_bytes, None
    STORE.write_snapshot(new, doc)
    STATE = new
    return 204, None


def replay_entry(state, e):
    name = e["n"]
    v = core.VALIDATORS[name](e["b"])
    status, resp, _ = state.run_op(name, v, e["a"], e.get("x"))
    plan_day = v["day"] if name == "plan" and e["s"] == 201 else None
    if "r" in e:
        resp_text = e["r"]
    else:
        if status != e["s"] or plan_day is None:
            raise ValueError("journal line without a stored response does not replay")
        resp_text = state.plan_response_text(plan_day)
    state.put_idem(e["c"], e["k"], e["m"], e["p"], canon(e["b"]), e["s"], resp_text, plan_day)


# ------------------------------------------------------------------ durability (group commit)

class Syncer:
    """Responses wait until the journal is on disk up to what they observed.
    One fsync at a time runs in a worker thread and covers every line written
    before it started, so a burst of writes shares a few fsyncs."""

    def __init__(self, store):
        self.store = store
        self.waiters = []
        self.running = False

    async def wait(self, seq):
        if seq <= self.store.durable:
            return
        fut = asyncio.get_running_loop().create_future()
        self.waiters.append((seq, fut))
        if not self.running:
            self.running = True
            asyncio.get_running_loop().create_task(self._run())
        await fut

    async def _run(self):
        loop = asyncio.get_running_loop()
        try:
            while self.waiters:
                if max(s for s, _ in self.waiters) > self.store.durable:
                    target = await loop.run_in_executor(None, self.store.fsync_journal)
                    if target > self.store.durable:
                        self.store.durable = target
                keep = []
                for s, f in self.waiters:
                    if s <= self.store.durable:
                        if not f.done():
                            f.set_result(None)
                    else:
                        keep.append((s, f))
                self.waiters = keep
        except BaseException as e:  # disk failure: fail the waiting responses, never fake durability
            for _, f in self.waiters:
                if not f.done():
                    f.set_exception(e)
            self.waiters = []
            raise
        finally:
            self.running = False


SYNCER = None

# ------------------------------------------------------------------ HTTP/1.1 over asyncio

REASONS = {200: "OK", 201: "Created", 204: "No Content", 400: "Bad Request", 401: "Unauthorized",
           403: "Forbidden", 404: "Not Found", 409: "Conflict", 413: "Payload Too Large",
           422: "Unprocessable Entity", 500: "Internal Server Error"}
MAX_HEADER_LINES = 200


class Headers:
    __slots__ = ("d",)

    def __init__(self):
        self.d = {}

    def add(self, name, value):
        self.d.setdefault(name.lower(), value)

    def get(self, name, default=None):
        return self.d.get(name.lower(), default)


async def read_body(reader, writer, headers):
    if (headers.get("Expect") or "").lower() == "100-continue":
        writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
    te = (headers.get("Transfer-Encoding") or "").lower()
    if "chunked" in te:
        chunks = []
        while True:
            line = await reader.readline()
            size = int(line.split(b";")[0].strip() or b"0", 16)
            if size == 0:
                while (await reader.readline()) not in (b"\r\n", b"\n", b""):
                    pass
                break
            chunks.append(await reader.readexactly(size))
            await reader.readline()
        return b"".join(chunks)
    cl = headers.get("Content-Length")
    if cl:
        n = int(cl.strip())
        if n < 0:
            raise ValueError("negative Content-Length")
        if n:
            return await reader.readexactly(n)
    return b""


def encode(resp):
    if resp is None:
        return b""
    if isinstance(resp, tuple) and resp[0] == "html":
        return resp[1]
    if isinstance(resp, tuple) and resp[0] == "raw":
        r = resp[1]
        return r if isinstance(r, bytes) else r.encode("utf-8")
    return json.dumps(resp, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


async def serve_conn(reader, writer):
    try:
        while True:
            line = await reader.readline()
            if not line:
                break
            if line in (b"\r\n", b"\n"):
                continue
            t0 = time.perf_counter()
            parts = line.decode("latin-1").strip().split(" ")
            if len(parts) != 3 or not parts[2].startswith("HTTP/"):
                data = b'{"error":{"code":"bad_request","message":"malformed request line"}}'
                writer.write(b"HTTP/1.1 400 Bad Request\r\nContent-Type: application/json\r\nContent-Length: "
                             + str(len(data)).encode() + b"\r\nConnection: close\r\n\r\n" + data)
                await writer.drain()
                break
            method, target, version = parts
            headers = Headers()
            for _ in range(MAX_HEADER_LINES + 1):
                h = await reader.readline()
                if h in (b"\r\n", b"\n", b""):
                    break
                name, sep, value = h.decode("latin-1").partition(":")
                if sep:
                    headers.add(name.strip(), value.strip())
            body = await read_body(reader, writer, headers)
            conn_hdr = (headers.get("Connection") or "").lower()
            close = conn_hdr == "close" or (version == "HTTP/1.0" and conn_hdr != "keep-alive")
            caller = "-"
            try:
                status, resp, caller = handle(method, target, headers, body)
                data = encode(resp)
            except Exception:
                traceback.print_exc(file=sys.stderr)
                status, resp = err(500, "internal", "internal error")
                data = encode(resp)
            # never send a response before what it reflects is on disk
            await SYNCER.wait(STORE.written)
            head = [f"HTTP/1.1 {status} {REASONS.get(status, 'Status')}"]
            if status != 204:
                head.append("Content-Type: text/html; charset=utf-8" if isinstance(resp, tuple) and resp[0] == "html"
                            else "Content-Type: application/json")
                head.append(f"Content-Length: {len(data)}")
            if close:
                head.append("Connection: close")
            out = ("\r\n".join(head) + "\r\n\r\n").encode("latin-1")
            if status != 204 and method != "HEAD":
                if len(data) < 65536:
                    out += data
                else:  # a large body (the export) goes out without another copy
                    writer.write(out)
                    out = data
            writer.write(out)
            await writer.drain()
            log({"ts": now_iso(), "event": "request", "method": method, "path": target.partition("?")[0],
                 "status": status, "ms": int((time.perf_counter() - t0) * 1000), "caller": caller})
            if close:
                break
    except (ConnectionError, asyncio.IncompleteReadError, ValueError, asyncio.LimitOverrunError):
        pass
    except Exception:
        traceback.print_exc(file=sys.stderr)
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def amain(port):
    global SYNCER
    SYNCER = Syncer(STORE)
    server = await asyncio.start_server(serve_conn, host="0.0.0.0", port=port, limit=1 << 20, backlog=1024)
    log({"ts": now_iso(), "event": "listening", "port": port})
    async with server:
        await server.serve_forever()


def main():
    global STATE, STORE
    signal.signal(signal.SIGTERM, lambda *a: os._exit(0))
    port = int(os.environ.get("PORT", "8080"))
    data_dir = os.environ.get("DATA_DIR", "/data")
    STORE = Store(data_dir)
    STATE = STORE.load(replay_entry)
    asyncio.run(amain(port))


if __name__ == "__main__":
    main()
