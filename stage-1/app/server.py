"""Exposure stage-1 HTTP service (Python 3.12 standard library only)."""
import json
import os
import signal
import sys
import threading
import time
import traceback
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote

import core
from core import ApiError, State, canon, vfail
from store import Store

LOCK = threading.RLock()
LOG_LOCK = threading.Lock()
STATE = None
STORE = None


def log(obj):
    line = json.dumps(obj, separators=(",", ":"))
    with LOG_LOCK:
        sys.stdout.write(line + "\n")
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
    ("GET", ("summary",), "summary", {"ops"}, None),
]
PUBLIC = {
    ("GET", ("health",)): "health",
    ("POST", ("_test", "reset")): "reset",
    ("GET", ("_test", "export")): "export",
    ("POST", ("_test", "import")): "import",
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
    """Return (status, response obj or None, caller label). Runs under LOCK."""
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
        keys = STATE.idem.setdefault(caller, {})
        rec = keys.get(key)
        if rec is not None:
            if rec[0] == method and rec[1] == path and rec[2] == body_c:
                return rec[3], ("raw", rec[4]), caller
            return (*err(409, "idempotency_key_reuse", "key already used with a different request"), caller)
        # 6-7 and effect
        status, resp, extra = STATE.run_op(name, validated, params)
        resp_text = json.dumps(resp, separators=(",", ":"), ensure_ascii=False)
        keys[key] = [method, path, body_c, status, resp_text]
        STATE.rev += 1
        entry = {"c": caller, "k": key, "n": name, "m": method, "p": path, "a": params,
                 "b": obj, "s": status, "r": resp_text}
        if extra is not None:
            entry["x"] = extra
        STORE.append(entry)
        return status, ("raw", resp_text), caller

    # reads
    q = parse_qs(query, keep_blank_values=True)
    if name == "get_advisory":
        return 200, STATE.advs[params["advisory_id"]].record(), caller
    if name == "get_deployment":
        return 200, STATE.deps[params["deployment_id"]].record(), caller
    if name == "summary":
        return 200, dict(STATE.summary()), caller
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
        except ApiError as e:
            return (*err(e.status, e.code, e.message), caller)
        if "deployment_id" in q:
            did = q["deployment_id"][0]
            dep = STATE.deps.get(did)
            if dep is None or (ck == "team" and dep.team != caller[5:]):
                return (*err(404, "not_found", "unknown deployment"), caller)
            dep_ids = [did]
        elif ck == "team":
            team = caller[5:]
            dep_ids = sorted(d for d, dep in STATE.deps.items() if dep.team == team)
        else:
            dep_ids = sorted(STATE.open_by_dep)
        items, more = STATE.list_exposures(dep_ids, after, limit)
        return 200, {"exposures": items, "has_more": more}, caller
    return (*err(404, "not_found", "no such route"), caller)


def handle_public(name, body):
    global STATE
    if name == "health":
        return 200, {"status": "ok"}
    if name == "export":
        return 200, STATE.export_doc()
    try:
        obj = parse_json(body)
        if name == "reset":
            core.validate_reset(obj)
            new = State.from_fixture(obj)
        else:
            new = State.from_doc(obj)
    except ApiError as e:
        return err(e.status, e.code, e.message)
    STORE.write_snapshot(new)
    STATE = new
    return 204, None


def replay_entry(state, e):
    name = e["n"]
    v = core.VALIDATORS[name](e["b"])
    state.run_op(name, v, e["a"], e.get("x"))
    state.idem.setdefault(e["c"], {})[e["k"]] = [e["m"], e["p"], canon(e["b"]), e["s"], e["r"]]


# ------------------------------------------------------------------ HTTP

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "exposure/1"
    sys_version = ""

    def log_message(self, fmt, *args):
        pass

    def _read_body(self):
        te = (self.headers.get("Transfer-Encoding") or "").lower()
        if "chunked" in te:
            chunks = []
            while True:
                line = self.rfile.readline()
                size = int(line.split(b";")[0].strip() or b"0", 16)
                if size == 0:
                    while self.rfile.readline() not in (b"\r\n", b"\n", b""):
                        pass
                    break
                chunks.append(self.rfile.read(size))
                self.rfile.readline()
            return b"".join(chunks)
        cl = self.headers.get("Content-Length")
        if cl:
            try:
                n = int(cl)
            except ValueError:
                n = 0
            if n > 0:
                return self.rfile.read(n)
        return b""

    def _serve(self):
        t0 = time.perf_counter()
        method = self.command
        try:
            body = self._read_body()
        except Exception:
            self.close_connection = True
            return
        caller = "-"
        try:
            with LOCK:
                status, resp, caller = handle(method, self.path, self.headers, body)
        except Exception:
            traceback.print_exc(file=sys.stderr)
            status, resp = err(500, "internal", "internal error")
        if resp is None:
            data = b""
        elif isinstance(resp, tuple) and resp[0] == "raw":
            data = resp[1].encode("utf-8")
        else:
            data = json.dumps(resp, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        if status != 204:
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if status != 204 and method != "HEAD":
            self.wfile.write(data)
        path = self.path.partition("?")[0]
        log({"ts": now_iso(), "event": "request", "method": method, "path": path,
             "status": status, "ms": int((time.perf_counter() - t0) * 1000), "caller": caller})

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _serve


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 512


def main():
    global STATE, STORE
    signal.signal(signal.SIGTERM, lambda *a: os._exit(0))
    port = int(os.environ.get("PORT", "8080"))
    data_dir = os.environ.get("DATA_DIR", "/data")
    STORE = Store(data_dir)
    STATE = STORE.load(replay_entry)
    httpd = Server(("0.0.0.0", port), Handler)
    log({"ts": now_iso(), "event": "listening", "port": port})
    httpd.serve_forever()


if __name__ == "__main__":
    main()
