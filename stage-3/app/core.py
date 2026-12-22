"""Exposure stage-3 domain state and operations.

Pure in-memory logic: validation, the seven state-changing operations, reads,
plans, and the export/import state document. Persistence lives in store.py and
HTTP in server.py.
"""
import bisect
import hashlib
import json
import re
import threading
from operator import itemgetter

import planner
import versions
from versions import ECOSYSTEMS

VERSION_RE = re.compile(r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})")
PKG_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
ID_RE = re.compile(r"[A-Za-z0-9_.:-]{1,64}")

EXPORT_FORMAT = "exposure-state"
EXPORT_VERSION = 3
CHECKSUM_SALT = "exposure-stage-3/state-salt/9d2c5a71"
# documents exported by the stage-2 service (tag stage-2-pass) and the stage-1
# service (tag stage-1-pass) are accepted on import
STAGE2_VERSION = 2
STAGE2_SALT = "exposure-stage-2/state-salt/4b8d0e6f"
STAGE1_VERSION = 1
STAGE1_SALT = "exposure-stage-1/state-salt/7c1f9e2a"


class ApiError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def vfail(message):
    return ApiError(422, "validation_failed", message)


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


# a JSON string literal exactly as json.dumps(s, ensure_ascii=False) writes it
from json.encoder import encode_basestring as _js  # noqa: E402


def _idem_export(r):
    if r[5] is None:
        return {"method": r[0], "path": r[1], "body": r[2], "status": r[3], "response": r[4]}
    return {"method": r[0], "path": r[1], "body": r[2], "status": r[3], "plan_day": r[5]}


def _stage1_state(s):
    """A stage-1 (tag stage-1-pass) export state, read as stage-2 state: every
    package is plain, no yanks or freezes. A stored plan response there may be a
    reference to its plan (plan_day); it is expanded to the exact bytes stage 1
    sent (the stage-1 plan shape, without "ecosystem"), so it replays as sent."""
    need_obj(s, ("teams", "deployments", "tokens", "token_history", "releases", "advisories",
                 "exposures_open", "exposures_closed", "plans", "highest_day", "idempotency"),
             what="stage-1 state")
    plain = lambda o, keys, what: dict(need_obj(o, keys, what=what), ecosystem="plain")  # noqa: E731
    deps = []
    for d in s["deployments"]:
        need_obj(d, ("deployment_id", "team_id", "initial", "criticality", "windows", "changes",
                     "packages", "last_scan_day"), what="deployment")
        deps.append(dict(d, packages=[plain(p, ("package", "version"), "package") for p in d["packages"]],
                         freezes=[]))
    v1_plans = {}
    plans = []
    for p in s["plans"]:
        need_obj(p, ("day", "slots", "upgrades"), what="plan")
        v1_plans[p["day"]] = p
        ul = p["upgrades"]
        if isinstance(ul, list) and set(map(type, ul)) <= {dict} and set(map(len, ul)) <= {3}:
            # the stage-2 reading checks the fields: three, none of them "ecosystem", or it refuses
            plans.append(dict(p, upgrades=[dict(u, ecosystem="plain") for u in ul]))
        else:
            plans.append(dict(p, upgrades=[plain(u, ("deployment_id", "package", "version"), "upgrade")
                                           for u in ul]))
    idem = {}
    for caller, keys in s["idempotency"].items():
        if not isinstance(keys, dict):
            raise vfail("stored responses must be an object")
        idem[caller] = {}
        for k, r in keys.items():
            if isinstance(r, dict) and "plan_day" in r:
                need_obj(r, ("method", "path", "body", "status", "plan_day"), what="stored response")
                if (r["method"], r["path"], r["status"]) != ("POST", "/plans", 201) \
                        or not is_int(r["plan_day"]) or r["plan_day"] not in v1_plans:
                    raise vfail("stored response refers to no plan")
                r = {"method": r["method"], "path": r["path"], "body": r["body"], "status": r["status"],
                     "response": json.dumps({"plan": v1_plans[r["plan_day"]]}, separators=(",", ":"),
                                            ensure_ascii=False)}
            idem[caller][k] = r
    return dict(s, deployments=deps, plans=plans, idempotency=idem, yanks=[],
                releases=[plain(r, ("package", "version", "day"), "release") for r in s["releases"]],
                advisories=[dict(need_obj(a, ("advisory_id", "package", "ranges", "severity", "likelihood",
                                              "published_day", "exploited_day"), what="advisory"),
                                 ecosystem="plain") for a in s["advisories"]])


STAGE2_KEYS = ("teams", "deployments", "tokens", "token_history", "releases", "advisories",
               "exposures_open", "exposures_closed", "plans", "highest_day", "idempotency", "yanks")


def _stage2_state(s):
    """A stage-2 (tag stage-2-pass) export state, read as stage-3 state: every
    release requires nothing; the history starts at the document's highest day
    (the as_of floor), with each deployment's last scan as its first one."""
    need_obj(s, STAGE2_KEYS, what="stage-2 state")
    if not isinstance(s["releases"], list) or not isinstance(s["deployments"], list):
        raise vfail("releases and deployments must be arrays")
    scans = []
    for d in s["deployments"]:
        if not isinstance(d, dict) or "last_scan_day" not in d or "deployment_id" not in d:
            raise vfail("bad deployment")
        if d["last_scan_day"] is not None:
            scans.append({"day": d["last_scan_day"], "deployment_id": d["deployment_id"],
                          "packages": d.get("packages")})
    scans.sort(key=lambda x: x["day"] if is_int(x["day"]) else -1)
    return dict(s, releases=[dict(need_obj(r, ("ecosystem", "package", "version", "day"), what="release"),
                                  requires=[]) for r in s["releases"]],
                scans=scans, floor=s["highest_day"], summary_history=[])


def checksum_of(state_obj):
    return hashlib.sha256((CHECKSUM_SALT + canon(state_obj)).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- validation

def is_int(x):
    return type(x) is int


def need_obj(body, required, optional=(), what="body"):
    if not isinstance(body, dict):
        raise vfail(f"{what} must be an object")
    allowed = set(required) | set(optional)
    for k in body:
        if k not in allowed:
            raise vfail(f"unknown field {k!r} in {what}")
    for k in required:
        if k not in body:
            raise vfail(f"missing field {k!r} in {what}")
    return body


def need_int(x, lo, hi, name):
    if not is_int(x):
        raise vfail(f"{name} must be an integer")
    if x < lo or (hi is not None and x > hi):
        raise vfail(f"{name} out of range")
    return x


def need_day(x):
    return need_int(x, 0, None, "day")


def need_str(x, name):
    if not isinstance(x, str):
        raise vfail(f"{name} must be a string")
    return x


def need_id(x, name):
    need_str(x, name)
    if not ID_RE.fullmatch(x):
        raise vfail(f"{name} is not a valid id")
    return x


def need_pkg(x, name="package"):
    need_str(x, name)
    if not PKG_RE.fullmatch(x):
        raise vfail(f"{name} is not a valid package name")
    return x


def parse_version(x, name="version", eco="plain"):
    """Version key in `eco` (contract section V); equal keys = the same version."""
    if not isinstance(x, str):
        raise vfail(f"{name} must be a version string")
    try:
        return versions.parse(eco, x)
    except ValueError as e:
        raise vfail(f"{name} is not a valid {eco} version ({e})")


def need_eco(body, what="body"):
    """Optional "ecosystem": absent -> plain; anything but the four names -> 422."""
    if "ecosystem" not in body:
        return "plain"
    e = body["ecosystem"]
    if not isinstance(e, str) or e not in ECOSYSTEMS:
        raise vfail(f"ecosystem in {what} must be one of plain, wren, heron, crane")
    return e


def need_windows(x):
    if not isinstance(x, list) or not x:
        raise vfail("windows must be a non-empty array")
    seen = set()
    for w in x:
        need_int(w, 0, 6, "windows item")
        if w in seen:
            raise vfail("windows must be distinct")
        seen.add(w)
    return sorted(x)


def need_token(x, name="token"):
    if not isinstance(x, str) or x == "":
        raise vfail(f"{name} must be a non-empty string")
    return x


def in_ranges(v, ranges):
    for lo, hi in ranges:
        if (lo is None or v >= lo) and (hi is None or v < hi):
            return True
    return False


def fix_delta(sev):
    if sev >= 90:
        return 7
    if sev >= 70:
        return 30
    if sev >= 40:
        return 90
    return 180


# Body validators: return a normalized dict. They run at check step 4.

# Internally a package is the pair (ecosystem, name); tuples sort by ecosystem,
# then name, which is the order the contract asks for.

def validate_requires(x, eco, own):
    """Stage-3 contract section R: 0-10 requirements {package, range} in the
    release's ecosystem, other packages, each at most once. Returns a tuple of
    (name, introduced text, fixed text, introduced key, fixed key)."""
    if not isinstance(x, list) or len(x) > 10:
        raise vfail("requires must be an array of at most 10 requirements")
    out, seen = [], set()
    for i, r in enumerate(x):
        need_obj(r, ("package", "range"), what=f"requires[{i}]")
        name = need_pkg(r["package"], f"requires[{i}].package")
        if name == own:
            raise vfail("a release cannot require its own package")
        if name in seen:
            raise vfail("a release names a package at most once in requires")
        seen.add(name)
        lo, hi = validate_range(r["range"], i, eco, what=f"requires[{i}].range")
        out.append((name, r["range"]["introduced"], r["range"]["fixed"], lo, hi))
    return tuple(out)


def requires_json(reqs):
    """The release record's "requires", in the order given, bounds as written."""
    return [{"package": r[0], "range": {"introduced": r[1], "fixed": r[2]}} for r in reqs]


def validate_release(body):
    need_obj(body, ("package", "version", "day"), ("ecosystem", "requires"))
    eco = need_eco(body)
    need_pkg(body["package"])
    v = parse_version(body["version"], eco=eco)
    need_day(body["day"])
    reqs = validate_requires(body["requires"], eco, body["package"]) if "requires" in body else ()
    return {"pkg": (eco, body["package"]), "version": body["version"], "vt": v, "day": body["day"],
            "requires": reqs}


def validate_yank(body):
    need_obj(body, ("package", "version", "day"), ("ecosystem",))
    eco = need_eco(body)
    need_pkg(body["package"])
    v = parse_version(body["version"], eco=eco)
    need_day(body["day"])
    return {"pkg": (eco, body["package"]), "vt": v, "day": body["day"]}


def validate_range(r, i, eco, what=None):
    need_obj(r, ("introduced", "fixed"), what=what or f"ranges[{i}]")
    lo = None if r["introduced"] is None else parse_version(r["introduced"], "introduced", eco)
    hi = None if r["fixed"] is None else parse_version(r["fixed"], "fixed", eco)
    if lo is not None and hi is not None and not lo < hi:
        raise vfail("introduced must be older than fixed")
    return lo, hi


def validate_advisory(body):
    need_obj(body, ("advisory_id", "package", "ranges", "severity", "likelihood", "day"), ("ecosystem",))
    need_id(body["advisory_id"], "advisory_id")
    eco = need_eco(body)
    need_pkg(body["package"])
    rs = body["ranges"]
    if not isinstance(rs, list) or not (1 <= len(rs) <= 10):
        raise vfail("ranges must hold 1 to 10 ranges")
    parsed = [validate_range(r, i, eco) for i, r in enumerate(rs)]
    need_int(body["severity"], 0, 100, "severity")
    need_int(body["likelihood"], 0, 1000, "likelihood")
    need_day(body["day"])
    return dict(body, pkg=(eco, body["package"]), parsed=parsed)


def validate_exploited(body):
    need_obj(body, ("day",))
    need_day(body["day"])
    return body


def validate_scan(body):
    need_obj(body, ("day", "packages"))
    need_day(body["day"])
    ps = body["packages"]
    if not isinstance(ps, list):
        raise vfail("packages must be an array")
    out = {}
    for i, p in enumerate(ps):
        need_obj(p, ("package", "version"), ("ecosystem",), what=f"packages[{i}]")
        eco = need_eco(p, f"packages[{i}]")
        need_pkg(p["package"])
        vt = parse_version(p["version"], eco=eco)
        key = (eco, p["package"])
        if key in out:
            raise vfail("package listed twice")
        out[key] = (p["version"], vt)
    return {"day": body["day"], "packages": out}


def validate_change(body):
    need_obj(body, ("day",), ("criticality", "windows"))
    need_day(body["day"])
    if "criticality" not in body and "windows" not in body:
        raise vfail("a change needs criticality or windows")
    out = {"day": body["day"]}
    if "criticality" in body:
        out["criticality"] = need_int(body["criticality"], 1, 5, "criticality")
    if "windows" in body:
        out["windows"] = need_windows(body["windows"])
    return out


def validate_tokens(body):
    need_obj(body, ("token", "day"), ("role", "team_id"))
    need_token(body["token"])
    need_day(body["day"])
    has_role, has_team = "role" in body, "team_id" in body
    if has_role == has_team:
        raise vfail("name exactly one of role and team_id")
    if has_role:
        if body["role"] not in ("feed", "scanner") or not isinstance(body["role"], str):
            raise vfail("role must be feed or scanner")
    else:
        need_id(body["team_id"], "team_id")
    return body


def validate_plan(body):
    need_obj(body, ("day", "slots"))
    need_day(body["day"])
    need_int(body["slots"], 0, 1000, "slots")
    return body


def validate_freeze(body):
    need_obj(body, ("deployment_id", "from", "until", "day"))
    need_id(body["deployment_id"], "deployment_id")
    need_day(body["day"])
    need_day(body["from"])
    need_day(body["until"])
    if body["from"] < body["day"]:
        raise vfail("from must not be before day")
    if body["until"] < body["from"]:
        raise vfail("until must not be before from")
    return body


VALIDATORS = {
    "release": validate_release,
    "advisory": validate_advisory,
    "exploited": validate_exploited,
    "scan": validate_scan,
    "change": validate_change,
    "tokens": validate_tokens,
    "plan": validate_plan,
    "yank": validate_yank,
    "freeze": validate_freeze,
}


def validate_reset(body):
    need_obj(body, ("teams", "deployments", "feed_token", "scanner_token", "ops_token"))
    teams, deps = body["teams"], body["deployments"]
    if not isinstance(teams, list) or not isinstance(deps, list):
        raise vfail("teams and deployments must be arrays")
    tokens = []
    team_ids = set()
    for i, t in enumerate(teams):
        need_obj(t, ("team_id", "token"), what=f"teams[{i}]")
        need_id(t["team_id"], "team_id")
        if t["team_id"] in team_ids:
            raise vfail("duplicate team_id")
        team_ids.add(t["team_id"])
        tokens.append(need_token(t["token"]))
    dep_ids = set()
    for i, d in enumerate(deps):
        need_obj(d, ("deployment_id", "team_id", "criticality", "windows"), what=f"deployments[{i}]")
        need_id(d["deployment_id"], "deployment_id")
        if d["deployment_id"] in dep_ids:
            raise vfail("duplicate deployment_id")
        dep_ids.add(d["deployment_id"])
        need_id(d["team_id"], "team_id")
        if d["team_id"] not in team_ids:
            raise vfail("deployment team_id is not a listed team")
        need_int(d["criticality"], 1, 5, "criticality")
        need_windows(d["windows"])
    for k in ("feed_token", "scanner_token", "ops_token"):
        tokens.append(need_token(body[k], k))
    if len(set(tokens)) != len(tokens):
        raise vfail("tokens must be distinct")
    return body


# ---------------------------------------------------------------- state

class Dep:
    __slots__ = ("did", "team", "crit", "windows", "wset", "init_crit", "init_windows",
                 "changes", "pk", "last_scan_day", "freezes", "grp", "otext", "xtext",
                 "sdays", "spks", "svia")

    def __init__(self, did, team, crit, windows):
        self.did = did
        self.team = team
        self.crit = crit
        self.windows = list(windows)
        self.wset = frozenset(windows)
        self.init_crit = crit
        self.init_windows = list(windows)
        self.changes = []          # [{"day", "criticality"?, "windows"?}]
        self.pk = {}               # (ecosystem, name) -> (version text, version key)
        self.last_scan_day = None
        self.freezes = []          # [(from, until, day)] in acceptance order
        # derived caches, rebuilt on demand (see State._dep_groups / export_text)
        self.grp = None            # [(package, running version tuple, fix_by tuple, aid tuple)]
        self.otext = None          # canonical export text of this deployment's open exposures
        self.xtext = None          # canonical export text of this deployment record
        # scan history (stage 3, as_of): day, packages and (lazily) via of every scan, in order;
        # the last entry is the current scan (spks[-1] is pk)
        self.sdays = []
        self.spks = []
        self.svia = []

    def record(self):
        return {"deployment": {
            "deployment_id": self.did,
            "team_id": self.team,
            "criticality": self.crit,
            "windows": list(self.windows),
            "packages": [{"ecosystem": p[0], "package": p[1], "version": self.pk[p][0]} for p in sorted(self.pk)],
            "last_scan_day": self.last_scan_day,
        }}

    def frozen(self, day):
        for f, u, _ in self.freezes:
            if f <= day <= u:
                return True
        return False


class Adv:
    __slots__ = ("aid", "package", "ranges_json", "ranges", "severity", "likelihood",
                 "published_day", "exploited_day")
    # package is the (ecosystem, name) pair

    def record(self):
        return {"advisory": {
            "advisory_id": self.aid,
            "ecosystem": self.package[0],
            "package": self.package[1],
            "ranges": [dict(r) for r in self.ranges_json],
            "severity": self.severity,
            "likelihood": self.likelihood,
            "published_day": self.published_day,
            "exploited_day": self.exploited_day,
        }}


class PkgInfo:
    __slots__ = ("versions", "vstrs", "aids", "bit", "masks", "reps")


class State:
    def __init__(self):
        self.teams = []            # team ids in fixture order
        self.team_set = set()
        self.deps = {}             # did -> Dep
        self.dep_order = []        # fixture order
        self.token_of = {}         # caller -> current token
        self.caller_of = {}        # token -> caller
        self.token_hist = {}       # caller -> [tokens, oldest first]
        self.ever = set()          # every token ever held
        self.releases = []         # [(package, version, day, version key)] in acceptance order
        self.rel = {}              # package -> sorted [version key]
        self.rel_str = {}          # package -> {version key: version text as released}
        self.reqs = {}             # (package, version key) -> requirements (validate_requires), if any
        self.yanked = {}           # package -> {version key}
        self.yanks = []            # [(package, release text, day)] in acceptance order
        self.advs = {}             # aid -> Adv
        self.adv_order = []
        self.advs_by_pkg = {}      # package -> [aid]
        self.runners = {}          # package -> set(did)
        self.open = {}             # (did, aid) -> [opened_day, fix_by]
        self.open_by_dep = {}      # did -> sorted [aid]
        self.open_by_adv = {}      # aid -> set(did)
        self.agg = {}              # fix_by -> [open count, base weight sum, exploited count]
        self.closed = []           # [[did, aid, opened_day, fix_by, closed_day]]
        # every exposure ever open, per deployment: [aid, opened_day, fix_by, closed_day or None]
        self.exp_hist = {}
        self._open_rec = {}        # (did, aid) -> its exp_hist record while open
        self.floor = 0             # lowest as_of (the highest day of an imported stage-1/2 document)
        # summary snapshots: at the end of day sum_days[i] the risk aggregates were sum_aggs[i]
        self.sum_days = []
        self.sum_aggs = []
        self._scan_text = []       # canonical export text of every scan, in acceptance order
        self._sum_text = []
        self._hist_cache = {}      # did -> (record count, records sorted by advisory)
        self.plans = {}            # day -> plan body (dict); None for a plan read from an export (text only)
        self.plan_order = []
        self.highest = 0
        # caller -> {key: [method, path, canon body, status, response text, plan day or None,
        #                  canonical export text of the record]}
        self.idem = {}
        self.rev = 0
        # canonical export text, kept alongside the append-only parts of the state
        self._open_text = {}       # (did, aid) -> canonical export text of the open exposure
        self._closed_text = []
        self._rel_text = []
        self._yank_text = []
        self._plan_text = {}
        self._idem_seg = {}        # caller -> canonical text of its stored keys
        self._pkg_cache = {}
        self._pkg_gen = {}         # package -> count of changes to its releases, yanks or advisories
        self._plan_items = {}      # did -> planner's cached rows of the deployment (planner.build_items)
        self._summary = None
        self.import_bytes = None   # set by from_doc: this state's export, taken while checking the checksum

    # ---------- helpers

    def touch(self, pkg=None):
        self.rev += 1
        self._summary = None
        if pkg is not None:
            self._pkg_cache.pop(pkg, None)
            self._pkg_gen[pkg] = self._pkg_gen.get(pkg, 0) + 1

    def released(self, pkg, vt):
        s = self.rel_str.get(pkg)
        return s is not None and vt in s

    # Risk aggregates: base weight = criticality x severity x (10 if exploited).
    # An exploited advisory's exploited_day is never above the highest accepted
    # day, so on the summary day its factor 10 always applies.
    def _agg(self, did, aid, fb, sign):
        adv = self.advs[aid]
        expl = adv.exploited_day is not None
        base = self.deps[did].crit * adv.severity * (10 if expl else 1)
        a = self.agg.get(fb)
        if a is None:
            a = self.agg[fb] = [0, 0, 0]
        a[0] += sign
        a[1] += sign * base
        a[2] += sign * expl
        if a[0] == 0:
            del self.agg[fb]

    def _insert_open(self, did, aid, od, fb):
        dep = self.deps[did]
        dep.grp = dep.otext = None
        self.open[(did, aid)] = [od, fb]
        rec = [aid, od, fb, None]
        self.exp_hist.setdefault(did, []).append(rec)
        self._open_rec[(did, aid)] = rec
        # ids match ID_RE, so they never need JSON escaping
        self._open_text[(did, aid)] = '{"advisory_id":"%s","deployment_id":"%s","fix_by":%d,"opened_day":%d}' % (
            aid, did, fb, od)
        bisect.insort(self.open_by_dep.setdefault(did, []), aid)
        self.open_by_adv.setdefault(aid, set()).add(did)
        self._agg(did, aid, fb, 1)

    def _open_exposure(self, did, aid, day):
        self._insert_open(did, aid, day, day + fix_delta(self.advs[aid].severity))

    def _close_exposure(self, did, aid, day):
        od, fb = self.open.pop((did, aid))
        self._open_rec.pop((did, aid))[3] = day
        del self._open_text[(did, aid)]
        dep = self.deps[did]
        dep.grp = dep.otext = None
        self._agg(did, aid, fb, -1)
        self._add_closed(did, aid, od, fb, day)
        lst = self.open_by_dep[did]
        i = bisect.bisect_left(lst, aid)
        del lst[i]
        if not lst:
            del self.open_by_dep[did]
        self.open_by_adv[aid].discard(did)

    def _add_closed(self, did, aid, od, fb, day):
        self.closed.append([did, aid, od, fb, day])
        # canon() of the record: ids match ID_RE, so they never need JSON escaping
        self._closed_text.append('{"advisory_id":"%s","closed_day":%d,"deployment_id":"%s","fix_by":%d,"opened_day":%d}'
                                 % (aid, day, did, fb, od))

    def _add_release(self, pkg, vs, day, vt, reqs):
        self.releases.append((pkg, vs, day, vt))
        if reqs:
            self.reqs[(pkg, vt)] = reqs
        self._rel_text.append(canon({"ecosystem": pkg[0], "package": pkg[1], "version": vs, "day": day,
                                     "requires": requires_json(reqs)}))

    def _add_yank(self, pkg, vt, day):
        vs = self.rel_str[pkg][vt]
        self.yanked.setdefault(pkg, set()).add(vt)
        self.yanks.append((pkg, vs, day))
        self._yank_text.append(canon({"ecosystem": pkg[0], "package": pkg[1], "version": vs, "day": day}))
        return vs

    def _add_plan(self, plan, text=None):
        """`text`, when given, is canon(plan) already assembled by the caller."""
        self.plans[plan["day"]] = plan
        self.plan_order.append(plan["day"])
        self._plan_text[plan["day"]] = canon(plan) if text is None else text

    def _add_scan(self, dep, day, pk=None):
        """Record a scan (by default the deployment's current one, dep.pk) in its history."""
        if pk is None:
            pk = dep.pk
        dep.sdays.append(day)
        dep.spks.append(pk)
        dep.svia.append(None)
        # canon() of the scan record: ids, package names and versions are pattern-restricted
        # to characters that never need JSON escaping
        self._scan_text.append('{"day":%d,"deployment_id":"%s","packages":[%s]}' % (day, dep.did, ",".join(
            ['{"ecosystem":"%s","package":"%s","version":"%s"}' % (p[0], p[1], pk[p][0]) for p in sorted(pk)])))

    def via_of(self, dep, i):
        """{package: JSON text of its via list} for scan i of the deployment (cached).
        A package that is missing is reached by no top-level package ([])."""
        m = dep.svia[i]
        if m is None:
            m = dep.svia[i] = self._via_map(dep.spks[i])
        return m

    def _via_map(self, pk):
        """Stage-3 contract section G over the packages a deployment runs."""
        reqs = self.reqs
        out = {}
        inc = set()
        for a, (vs, vt) in pk.items():
            for r in reqs.get((a, vt), ()):
                b = (a[0], r[0])
                if b in pk:
                    out.setdefault(a, []).append(b)
                    inc.add(b)
        if not out:
            return {p: '["%s"]' % p[1] for p in pk}
        reach = {}
        for t in pk:
            if t in inc:
                continue
            seen = {t}
            stack = [t]
            while stack:
                x = stack.pop()
                reach.setdefault(x, set()).add(t[1])
                for y in out.get(x, ()):
                    if y not in seen:
                        seen.add(y)
                        stack.append(y)
        # package names match PKG_RE: no JSON escaping
        return {p: "[" + ",".join('"%s"' % n for n in sorted(names)) + "]" for p, names in reach.items()}

    def _via_text(self, dep, pkg):
        if not dep.spks:
            return "[]"
        return self.via_of(dep, len(dep.spks) - 1).get(pkg, "[]")

    def _add_plan_text(self, day, text):
        """A plan known only by its canonical text (read from an export). Plan
        bodies are only ever sent, and sent as this text (plan_response_text)."""
        self.plans[day] = None
        self.plan_order.append(day)
        self._plan_text[day] = text

    def put_idem(self, caller, key, method, path, body_c, status, resp_text, plan_day):
        """Store an idempotent response. A successful plan's response is exactly
        {"plan": <the stored plan>}, so the export refers to the plan by its day
        instead of repeating it (plan_day); everything else keeps its text."""
        # canon() of the record, written directly (sorted keys; strings as json.dumps writes them)
        if type(status) is not int or (plan_day is not None and type(plan_day) is not int):
            raise vfail("bad stored response")
        if plan_day is None:
            text = '{"body":%s,"method":%s,"path":%s,"response":%s,"status":%d}' % (
                _js(body_c), _js(method), _js(path), _js(resp_text), status)
        else:
            text = '{"body":%s,"method":%s,"path":%s,"plan_day":%d,"status":%d}' % (
                _js(body_c), _js(method), _js(path), plan_day, status)
        self.idem.setdefault(caller, {})[key] = [method, path, body_c, status, resp_text, plan_day, text]
        self._idem_seg.pop(caller, None)

    def plan_response_text(self, day):
        """json.dumps({"plan": plan}) as sent: every plan dict is built with its
        keys in sorted order (day, slots, upgrades; deployment_id, ecosystem,
        package, version), so that is the stored canonical plan text wrapped."""
        return '{"plan":' + self._plan_text[day] + "}"

    def exposure_obj(self, did, aid):
        od, fb = self.open[(did, aid)]
        adv = self.advs[aid]
        dep = self.deps[did]
        return {
            "deployment_id": did,
            "advisory_id": aid,
            "ecosystem": adv.package[0],
            "package": adv.package[1],
            "version": dep.pk[adv.package][0],
            "via": json.loads(self._via_text(dep, adv.package)),
            "opened_day": od,
            "fix_by": fb,
            "exploited": adv.exploited_day is not None,
            "overdue": self.highest > fb,
        }

    def exposure_json(self, did, aid):
        """exposure_obj as JSON text. Ids, package names and versions are
        pattern-restricted to characters that never need JSON escaping."""
        od, fb = self.open[(did, aid)]
        adv = self.advs[aid]
        dep = self.deps[did]
        return ('{"deployment_id":"%s","advisory_id":"%s","ecosystem":"%s","package":"%s","version":"%s",'
                '"via":%s,"opened_day":%d,"fix_by":%d,"exploited":%s,"overdue":%s}' % (
                    did, aid, adv.package[0], adv.package[1], dep.pk[adv.package][0],
                    self._via_text(dep, adv.package), od, fb,
                    "false" if adv.exploited_day is None else "true",
                    "true" if self.highest > fb else "false"))

    def stale(self, day):
        if day < self.highest:
            raise ApiError(409, "stale_time", f"day {day} is before the highest accepted day {self.highest}")

    def accept_day(self, day):
        if day > self.highest:
            self.highest = day
            self._summary = None

    # ---------- reset

    @classmethod
    def from_fixture(cls, body):
        st = cls()
        for t in body["teams"]:
            st.teams.append(t["team_id"])
            st.team_set.add(t["team_id"])
            st._set_token("team:" + t["team_id"], t["token"])
        for d in body["deployments"]:
            dep = Dep(d["deployment_id"], d["team_id"], d["criticality"], sorted(d["windows"]))
            st.deps[dep.did] = dep
            st.dep_order.append(dep.did)
        st._set_token("feed", body["feed_token"])
        st._set_token("scanner", body["scanner_token"])
        st._set_token("ops", body["ops_token"])
        return st

    def _set_token(self, caller, token):
        old = self.token_of.get(caller)
        if old is not None:
            self.caller_of.pop(old, None)
        self.token_of[caller] = token
        self.caller_of[token] = caller
        self.token_hist.setdefault(caller, []).append(token)
        self.ever.add(token)

    # ---------- operations (steps 6-7 and the effect)

    def op_release(self, v, params, replay):
        self.stale(v["day"])
        pkg, vt = v["pkg"], v["vt"]
        if self.released(pkg, vt):
            raise ApiError(409, "already_released", "this package version is already released")
        bisect.insort(self.rel.setdefault(pkg, []), vt)
        self.rel_str.setdefault(pkg, {})[vt] = v["version"]
        self._add_release(pkg, v["version"], v["day"], vt, v["requires"])
        self.touch(pkg)
        self.accept_day(v["day"])
        return 201, {"release": {"ecosystem": pkg[0], "package": pkg[1], "version": v["version"],
                                 "day": v["day"], "requires": requires_json(v["requires"])}}, None

    def op_yank(self, v, params, replay):
        day = v["day"]
        self.stale(day)
        pkg, vt = v["pkg"], v["vt"]
        if not self.released(pkg, vt):
            raise ApiError(409, "unknown_release", "no release of this package is that version")
        if vt in self.yanked.get(pkg, ()):
            raise ApiError(409, "already_yanked", "that release is already yanked")
        vs = self._add_yank(pkg, vt, day)
        self.touch(pkg)
        self.accept_day(day)
        return 200, {"yank": {"ecosystem": pkg[0], "package": pkg[1], "version": vs, "day": day}}, None

    def op_freeze(self, v, params, replay):
        day = v["day"]
        self.stale(day)
        dep = self.deps.get(v["deployment_id"])
        team = params.get("team")
        if dep is None or (team is not None and dep.team != team):
            raise ApiError(404, "not_found", "unknown deployment")
        dep.freezes.append((v["from"], v["until"], day))
        dep.xtext = None
        self.touch()
        self.accept_day(day)
        return 201, {"freeze": {"deployment_id": dep.did, "from": v["from"], "until": v["until"], "day": day}}, None

    def op_advisory(self, v, params, replay):
        day = v["day"]
        self.stale(day)
        aid = v["advisory_id"]
        if aid in self.advs:
            raise ApiError(409, "already_exists", "advisory id already known")
        adv = Adv()
        adv.aid = aid
        adv.package = v["pkg"]
        adv.ranges_json = [{"introduced": r["introduced"], "fixed": r["fixed"]} for r in v["ranges"]]
        adv.ranges = v["parsed"]
        adv.severity = v["severity"]
        adv.likelihood = v["likelihood"]
        adv.published_day = day
        adv.exploited_day = None
        self.advs[aid] = adv
        self.adv_order.append(aid)
        self.advs_by_pkg.setdefault(adv.package, []).append(aid)
        for did in sorted(self.runners.get(adv.package, ())):
            vt = self.deps[did].pk[adv.package][1]
            if in_ranges(vt, adv.ranges):
                self._open_exposure(did, aid, day)
        self.touch(adv.package)
        self.accept_day(day)
        return 201, adv.record(), None

    def op_exploited(self, v, params, replay):
        day = v["day"]
        self.stale(day)
        adv = self.advs[params["advisory_id"]]
        if adv.exploited_day is not None:
            raise ApiError(409, "already_exploited", "advisory already flagged exploited")
        affected = sorted(self.open_by_adv.get(adv.aid, ()))
        for did in affected:
            self._agg(did, adv.aid, self.open[(did, adv.aid)][1], -1)
        adv.exploited_day = day
        for did in affected:
            self._agg(did, adv.aid, self.open[(did, adv.aid)][1], 1)
        self.touch()
        self.accept_day(day)
        return 200, adv.record(), None

    def op_scan(self, v, params, replay):
        day = v["day"]
        self.stale(day)
        pk = v["packages"]
        for p in sorted(pk):
            vs, vt = pk[p]
            if not self.released(p, vt):
                raise ApiError(409, "unknown_release", f"{p[0]} {p[1]} {vs} has not been released")
        dep = self.deps[params["deployment_id"]]
        did = dep.did
        old = dep.pk
        for p in old:
            if p not in pk:
                self.runners[p].discard(did)
        for p in pk:
            self.runners.setdefault(p, set()).add(did)
        same = pk == old
        dep.pk = dict(pk)
        dep.last_scan_day = day
        dep.xtext = None
        if not same:               # an unchanged scan keeps the derived caches (plans, export)
            dep.grp = None
        self._add_scan(dep, day)
        for p in sorted(set(old) | set(pk)):
            for aid in self.advs_by_pkg.get(p, ()):
                adv = self.advs[aid]
                holds = p in pk and in_ranges(pk[p][1], adv.ranges)
                is_open = (did, aid) in self.open
                if is_open and not holds:
                    self._close_exposure(did, aid, day)
                elif holds and not is_open:
                    self._open_exposure(did, aid, day)
        self.touch()
        self.accept_day(day)
        return 200, dep.record(), None

    def op_change(self, v, params, replay):
        day = v["day"]
        self.stale(day)
        dep = self.deps[params["deployment_id"]]
        ch = {"day": day}
        if "criticality" in v:
            mine = list(self.open_by_dep.get(dep.did, ()))
            for aid in mine:
                self._agg(dep.did, aid, self.open[(dep.did, aid)][1], -1)
            dep.crit = v["criticality"]
            for aid in mine:
                self._agg(dep.did, aid, self.open[(dep.did, aid)][1], 1)
            ch["criticality"] = v["criticality"]
        if "windows" in v:
            dep.windows = list(v["windows"])
            dep.wset = frozenset(v["windows"])
            ch["windows"] = list(v["windows"])
        dep.changes.append(ch)
        dep.xtext = None
        self.touch()
        self.accept_day(day)
        return 200, dep.record(), None

    def op_tokens(self, v, params, replay):
        day = v["day"]
        self.stale(day)
        if "team_id" in v:
            if v["team_id"] not in self.team_set:
                raise ApiError(404, "not_found", "unknown team")
            caller = "team:" + v["team_id"]
            resp = {"token": {"team_id": v["team_id"], "day": day}}
        else:
            caller = v["role"]
            resp = {"token": {"role": v["role"], "day": day}}
        if v["token"] in self.ever:
            raise ApiError(409, "token_taken", "token is or was already in use")
        self._set_token(caller, v["token"])
        self.touch()
        self.accept_day(day)
        return 200, resp, None

    def op_plan(self, v, params, replay):
        day, slots = v["day"], v["slots"]
        self.stale(day)
        if day in self.plans:
            raise ApiError(409, "already_planned", "this day already has a plan")
        if replay is not None:
            upgrades = replay
        else:
            upgrades = self.compute_plan(day, slots)
        plan = {"day": day, "slots": slots, "upgrades": upgrades}
        self._add_plan(plan)
        self.touch()
        self.accept_day(day)
        return 201, {"plan": plan}, upgrades

    OPS = {
        "release": op_release,
        "advisory": op_advisory,
        "exploited": op_exploited,
        "scan": op_scan,
        "change": op_change,
        "tokens": op_tokens,
        "plan": op_plan,
        "yank": op_yank,
        "freeze": op_freeze,
    }

    def run_op(self, name, validated, params, replay=None):
        """Steps 6-7 and the effect. Returns (status, response obj, extra).
        When the request moves the highest day on, the risk aggregates as they
        stood before it are the end of the old highest day (as_of summaries)."""
        h = self.highest
        pre = None
        if validated.get("day", -1) > h:
            pre = sorted((fb, a[0], a[1], a[2]) for fb, a in self.agg.items())
        try:
            res = State.OPS[name](self, validated, params, replay)
        except ApiError as e:
            res = e.status, {"error": {"code": e.code, "message": e.message}}, None
        if pre is not None and self.highest > h:
            self._add_summary_snap(h, pre)
        return res

    def _add_summary_snap(self, day, rows):
        self.sum_days.append(day)
        self.sum_aggs.append(rows)
        self._sum_text.append('{"agg":%s,"day":%d}' % (canon(rows), day))

    # ---------- reading the past (as_of)

    def asof_ok(self, d):
        return self.floor <= d <= self.highest

    def summary_asof(self, d):
        """The summary at the end of day d (floor <= d < highest)."""
        i = bisect.bisect_right(self.sum_days, d) - 1
        n = over = expl = risk = 0
        for fb, c, base, e in (self.sum_aggs[i] if i >= 0 else ()):
            n += c
            expl += e
            if d > fb:
                over += c
                risk += 5 * base
            else:
                risk += base
        return {"day": d, "open_exposures": n, "overdue": over, "exploited_open": expl, "risk": risk}

    def summary_asof_bruteforce(self, d):
        """Reference: straight from the exposure history (used by checks)."""
        n = over = expl = risk = 0
        for did, recs in self.exp_hist.items():
            dep = self.deps[did]
            crit = self.dep_asof(dep, d)["criticality"]
            for aid, od, fb, cd in recs:
                if od <= d and (cd is None or cd > d):
                    adv = self.advs[aid]
                    w = crit * adv.severity
                    n += 1
                    if adv.exploited_day is not None and adv.exploited_day <= d:
                        expl += 1
                        w *= 10
                    if d > fb:
                        over += 1
                        w *= 5
                    risk += w
        return {"day": d, "open_exposures": n, "overdue": over, "exploited_open": expl, "risk": risk}

    def _scan_index(self, dep, d):
        return bisect.bisect_right(dep.sdays, d) - 1

    def dep_asof(self, dep, d):
        """The deployment record body at the end of day d."""
        crit, windows = dep.init_crit, dep.init_windows
        for c in dep.changes:
            if c["day"] > d:
                break
            crit = c.get("criticality", crit)
            windows = c.get("windows", windows)
        i = self._scan_index(dep, d)
        if i < 0:
            pk, lsd = {}, None
        else:
            pk, lsd = dep.spks[i], dep.sdays[i]
        return {
            "deployment_id": dep.did,
            "team_id": dep.team,
            "criticality": crit,
            "windows": list(windows),
            "packages": [{"ecosystem": p[0], "package": p[1], "version": pk[p][0]} for p in sorted(pk)],
            "last_scan_day": lsd,
        }

    def _hist_sorted(self, did):
        """The deployment's exposure records in advisory order (stable: oldest first)."""
        c = self._hist_cache.get(did)
        recs = self.exp_hist.get(did, ())
        if c is None or c[0] != len(recs):
            c = self._hist_cache[did] = (len(recs), sorted(recs, key=itemgetter(0)))
        return c[1]

    def list_exposures_asof(self, d, dep_ids, after, limit, eco=None):
        """list_exposures as of the end of day d (floor <= d < highest)."""
        out = []
        start = 0
        if after is not None:
            start = bisect.bisect_left(dep_ids, after[0])
        advs = self.advs
        for k in range(start, len(dep_ids)):
            did = dep_ids[k]
            if did not in self.exp_hist:
                continue
            recs = self._hist_sorted(did)
            lo = after[1] if after is not None and did == after[0] else None
            dep = None
            for aid, od, fb, cd in recs:
                if od > d or (cd is not None and cd <= d):
                    continue
                if lo is not None and aid <= lo:
                    continue
                adv = advs[aid]
                if eco is not None and adv.package[0] != eco:
                    continue
                if len(out) == limit:
                    return out, True
                if dep is None:
                    dep = self.deps[did]
                    i = self._scan_index(dep, d)
                    pk = dep.spks[i]
                    via = self.via_of(dep, i)
                ed = adv.exploited_day
                out.append('{"deployment_id":"%s","advisory_id":"%s","ecosystem":"%s","package":"%s",'
                           '"version":"%s","via":%s,"opened_day":%d,"fix_by":%d,"exploited":%s,"overdue":%s}' % (
                               did, aid, adv.package[0], adv.package[1], pk[adv.package][0],
                               via.get(adv.package, "[]"), od, fb,
                               "true" if ed is not None and ed <= d else "false",
                               "true" if d > fb else "false"))
        return out, False

    # ---------- plans

    def pkg_info(self, pkg):
        """Plan targets of a package: its released, not-yanked versions in order,
        with a bitmask per version of the package's advisories whose ranges hold it."""
        info = self._pkg_cache.get(pkg)
        if info is not None:
            return info
        info = PkgInfo()
        gone = self.yanked.get(pkg, ())
        info.versions = [vt for vt in self.rel.get(pkg, ()) if vt not in gone]
        strs = self.rel_str.get(pkg, {})
        info.vstrs = [strs[vt] for vt in info.versions]
        info.aids = list(self.advs_by_pkg.get(pkg, ()))
        info.bit = {aid: i for i, aid in enumerate(info.aids)}
        ranges = [self.advs[a].ranges for a in info.aids]
        masks = []
        for vt in info.versions:
            m = 0
            for i, rs in enumerate(ranges):
                if in_ranges(vt, rs):
                    m |= 1 << i
            masks.append(m)
        info.masks = masks
        info.reps = [j for j in range(len(masks)) if j == 0 or masks[j] != masks[j - 1]]
        self._pkg_cache[pkg] = info
        return info

    def _dep_groups(self, dep):
        """This deployment's open exposures grouped by package:
        [(package, running version key, fix_by tuple, aid tuple)], aids sorted.
        Cached on the deployment until its open set or its packages change."""
        grp = dep.grp
        if grp is None:
            by_pkg = {}
            advs = self.advs
            for aid in self.open_by_dep.get(dep.did, ()):
                by_pkg.setdefault(advs[aid].package, []).append(aid)
            grp = []
            did = dep.did
            for pkg in sorted(by_pkg):
                aids = tuple(by_pkg[pkg])
                fbs = tuple(self.open[(did, aid)][1] for aid in aids)
                grp.append((pkg, dep.pk[pkg][1], fbs, aids))
            dep.grp = grp
        return grp

    def compute_plan(self, day, slots):
        """Stage-3 contract section P (app/planner.py)."""
        return [{"deployment_id": did, "ecosystem": p[0], "package": p[1], "version": self.pkg_info(p).vstrs[j]}
                for did, p, j in planner.compute(self, day, slots)]

    # ---------- reads

    def summary(self):
        if self._summary is not None:
            return self._summary
        h = self.highest
        n = over = expl = risk = 0
        for fb, (c, base, e) in self.agg.items():
            n += c
            expl += e
            if h > fb:
                over += c
                risk += 5 * base
            else:
                risk += base
        self._summary = {"day": h, "open_exposures": n, "overdue": over,
                         "exploited_open": expl, "risk": risk}
        return self._summary

    def summary_bruteforce(self):
        """Reference computation straight from the spec formula (used by checks)."""
        h = self.highest
        n = over = expl = risk = 0
        for (did, aid), (od, fb) in self.open.items():
            adv = self.advs[aid]
            w = self.deps[did].crit * adv.severity
            n += 1
            if adv.exploited_day is not None:
                expl += 1
                if adv.exploited_day <= h:
                    w *= 10
            if h > fb:
                over += 1
                w *= 5
            risk += w
        return {"day": h, "open_exposures": n, "overdue": over, "exploited_open": expl, "risk": risk}

    def list_exposures(self, dep_ids, after, limit, eco=None):
        """dep_ids: sorted list of deployment ids to consider; eco: only exposures on
        packages of that ecosystem. Returns ([JSON text], has_more)."""
        out = []
        start = 0
        if after is not None:
            start = bisect.bisect_left(dep_ids, after[0])
        for i in range(start, len(dep_ids)):
            did = dep_ids[i]
            lst = self.open_by_dep.get(did)
            if not lst:
                continue
            j = 0
            if after is not None and did == after[0]:
                j = bisect.bisect_right(lst, after[1])
            advs = self.advs
            for aid in lst[j:]:
                if eco is not None and advs[aid].package[0] != eco:
                    continue
                if len(out) == limit:
                    return out, True
                out.append(self.exposure_json(did, aid))
        return out, False

    # ---------- export / import

    @staticmethod
    def _dep_doc(d):
        return {
            "deployment_id": d.did, "team_id": d.team,
            "initial": {"criticality": d.init_crit, "windows": list(d.init_windows)},
            "criticality": d.crit, "windows": list(d.windows),
            "changes": [dict(c) for c in d.changes],
            "packages": [{"ecosystem": p[0], "package": p[1], "version": d.pk[p][0]} for p in sorted(d.pk)],
            "last_scan_day": d.last_scan_day,
            "freezes": [{"from": f, "until": u, "day": day} for f, u, day in d.freezes],
        }

    def to_doc_state(self):
        deps = [self._dep_doc(self.deps[did]) for did in self.dep_order]
        advs = []
        for aid in self.adv_order:
            a = self.advs[aid]
            rec = a.record()["advisory"]
            advs.append(rec)
        return {
            "teams": list(self.teams),
            "deployments": deps,
            "tokens": dict(self.token_of),
            "token_history": {c: list(h) for c, h in self.token_hist.items()},
            "releases": [{"ecosystem": p[0], "package": p[1], "version": v, "day": d,
                          "requires": requires_json(self.reqs.get((p, vt), ()))} for p, v, d, vt in self.releases],
            "advisories": advs,
            "exposures_open": [{"deployment_id": did, "advisory_id": aid, "opened_day": od, "fix_by": fb}
                               for (did, aid), (od, fb) in sorted(self.open.items())],
            "exposures_closed": [{"deployment_id": c[0], "advisory_id": c[1], "opened_day": c[2],
                                  "fix_by": c[3], "closed_day": c[4]} for c in self.closed],
            "plans": [json.loads(self._plan_text[d]) for d in self.plan_order],
            "highest_day": self.highest,
            "idempotency": {c: {k: _idem_export(r) for k, r in keys.items()}
                            for c, keys in self.idem.items()},
            "yanks": [{"ecosystem": p[0], "package": p[1], "version": v, "day": d} for p, v, d in self.yanks],
            "floor": self.floor,
            "scans": [json.loads(t) for t in self._scan_text],
            "summary_history": [{"agg": [list(r) for r in rows], "day": d}
                                for d, rows in zip(self.sum_days, self.sum_aggs)],
        }

    def export_doc(self):
        """Reference form of the export document (used by checks)."""
        st = self.to_doc_state()
        return {"format": EXPORT_FORMAT, "version": EXPORT_VERSION, "state": st,
                "checksum": checksum_of(st)}

    def state_text(self, plans=True):
        """canon(self.to_doc_state()), assembled from cached canonical pieces:
        append-only parts (releases, closed exposures, plans, stored responses)
        are serialised once when they are created, per-deployment parts when
        that deployment changes. plans=False: with an empty plans array."""
        deps = []
        for did in self.dep_order:
            d = self.deps[did]
            t = d.xtext
            if t is None:
                t = d.xtext = canon(self._dep_doc(d))
            deps.append(t)
        opened = []
        for did in sorted(self.open_by_dep):
            d = self.deps[did]
            t = d.otext
            if t is None:
                ot = self._open_text
                t = d.otext = ",".join([ot[(did, aid)] for aid in self.open_by_dep[did]])
            if t:
                opened.append(t)
        idem = []
        for caller in sorted(self.idem):
            t = self._idem_seg.get(caller)
            if t is None:
                keys = self.idem[caller]
                t = self._idem_seg[caller] = "{" + ",".join(
                    _js(k) + ":" + keys[k][6] for k in sorted(keys)) + "}"
            idem.append(_js(caller) + ":" + t)
        return "".join((
            '{"advisories":', canon([self.advs[a].record()["advisory"] for a in self.adv_order]),
            ',"deployments":[', ",".join(deps),
            '],"exposures_closed":[', ",".join(self._closed_text),
            '],"exposures_open":[', ",".join(opened),
            '],"floor":', str(self.floor),
            ',"highest_day":', str(self.highest),
            ',"idempotency":{', ",".join(idem),
            '},"plans":[', ",".join(self._plan_text[d] for d in self.plan_order) if plans else "",
            '],"releases":[', ",".join(self._rel_text),
            '],"scans":[', ",".join(self._scan_text),
            '],"summary_history":[', ",".join(self._sum_text),
            '],"teams":', canon(self.teams),
            ',"token_history":', canon(self.token_hist),
            ',"tokens":', canon(self.token_of),
            ',"yanks":[', ",".join(self._yank_text),
            "]}"))

    def _state_digest(self):
        st = self.state_text().encode("utf-8")
        h = hashlib.sha256(CHECKSUM_SALT.encode("utf-8"))
        h.update(st)
        return st, h.hexdigest()

    @staticmethod
    def _doc_bytes(st, hexdigest):
        return b"".join((b'{"format":"%s","version":%d,"state":' % (EXPORT_FORMAT.encode(), EXPORT_VERSION),
                         st, b',"checksum":"%s"}' % hexdigest.encode()))

    def export_bytes(self):
        """The export document as UTF-8 JSON; the state is serialised once and
        the checksum is taken over that same canonical text (no extra copies
        of the multi-megabyte state)."""
        return self._doc_bytes(*self._state_digest())

    def export_text(self):
        return self.export_bytes().decode("utf-8")

    _HEAD = b'{"format":"%s","version":%d,"state":' % (EXPORT_FORMAT.encode(), EXPORT_VERSION)
    _HEAD1 = b'{"format":"%s","version":%d,"state":' % (EXPORT_FORMAT.encode(), STAGE1_VERSION)
    _HEAD2 = b'{"format":"%s","version":%d,"state":' % (EXPORT_FORMAT.encode(), STAGE2_VERSION)
    _TAIL = re.compile(rb',"checksum":"([0-9a-f]{64})"\}')
    _TAIL_LEN = len(b',"checksum":""}') + 64
    _PLAN_HEAD = re.compile(rb'\{"day":(0|[1-9][0-9]{0,15}),"slots":(0|[1-9][0-9]{0,3}),"upgrades":\[')

    @classmethod
    def from_export_bytes(cls, raw):
        """Fast reading of an export document exactly as this service writes it
        (export_bytes): the checksum is over the very state bytes it carries,
        so the document is one this service wrote. Plans, nearly all of a
        full-volume export, are kept as their canonical text instead of being
        decoded into objects (nothing reads plan objects; plans are only sent,
        as text); everything else is read and checked by _from_state as usual.
        The state rebuilt from it must serialise back to the same bytes.
        Returns None when any of that does not hold; the caller then reads the
        body as JSON with from_doc, which accepts and refuses as before."""
        n, t = len(cls._HEAD), cls._TAIL_LEN
        if type(raw) is not bytes or len(raw) < n + t:
            return None
        if raw.startswith(cls._HEAD1):
            return cls._from_stage1_bytes(raw)
        if raw.startswith(cls._HEAD2):
            salt, stage2 = STAGE2_SALT, True
        elif raw.startswith(cls._HEAD):
            salt, stage2 = CHECKSUM_SALT, False
        else:
            return None
        e = len(raw) - t                  # the state is raw[n:e]
        m = cls._TAIL.fullmatch(raw, e)
        if m is None:
            return None
        # the checksum is computed in a thread meanwhile (hashlib releases the GIL)
        h = hashlib.sha256(salt.encode("utf-8"))
        hasher = threading.Thread(target=h.update, args=(memoryview(raw)[n:e],))
        hasher.start()
        try:
            st = cls._read_canonical(raw, n, e, stage2)
        except Exception:                 # e.g. text that is not UTF-8: the JSON reading reports it
            st = None
        finally:
            hasher.join()
        if st is None or h.hexdigest().encode() != m.group(1):
            return None
        # a stage-2 document: the checksum over its exact bytes stands for the one
        # over canon(state); its snapshot is the stage-3 export of the result
        if not stage2:
            st.import_bytes = raw
        return st

    @classmethod
    def _from_stage1_bytes(cls, raw):
        """A stage-1-pass export as that service writes it (the same layout,
        its own salt): the checksum over its exact state bytes stands for the
        one over canon(state), so the state is not serialised again here. It
        is read as JSON and converted as from_doc does; its snapshot is the
        stage-2 export of the result (import_bytes stays None)."""
        n, t = len(cls._HEAD1), cls._TAIL_LEN
        e = len(raw) - t
        m = cls._TAIL.fullmatch(raw, e)
        if m is None:
            return None
        h = hashlib.sha256(STAGE1_SALT.encode("utf-8"))
        hasher = threading.Thread(target=h.update, args=(memoryview(raw)[n:e],))
        hasher.start()

        def no_constant(name):
            raise ValueError(name)

        try:
            doc = json.loads(raw, parse_constant=no_constant)
        except Exception:
            doc = None
        finally:
            hasher.join()
        if doc is None or h.hexdigest().encode() != m.group(1):
            return None
        try:
            return cls._from_state(_stage2_state(_stage1_state(doc["state"])))
        except Exception:                 # refused: from_doc says why, as before
            return None

    @classmethod
    def _read_canonical(cls, raw, n, e, stage2=False):
        # the top-level plans array: keys are sorted (... idempotency, plans, releases ...)
        # and an unescaped quote never occurs inside a JSON string
        i = raw.find(b',"plans":[', n, e)
        j = raw.find(b'],"releases":[', i, e) if i >= 0 else -1
        if j < 0:
            return None
        body = raw[i + 10:j]
        plans = []
        if body:
            parts = body.split(b'},{"day":')
            last = len(parts) - 1
            for k, part in enumerate(parts):
                pt = (b'{"day":' if k else b"") + part + (b"}" if k < last else b"")
                pm = cls._PLAN_HEAD.match(pt)
                if pm is None or not pt.endswith(b"]}"):
                    return None
                plans.append((int(pm.group(1)), int(pm.group(2)), pt.decode("utf-8")))
            del parts, part, pt
        del body

        def no_constant(name):
            raise ValueError(name)

        rest = b"".join((raw[n:i], b',"plans":[]', raw[j + 1:e]))
        try:
            s = json.loads(rest, parse_constant=no_constant)
            if stage2:
                return cls._from_state(_stage2_state(s), plans)
            st = cls._from_state(s, plans)
        except Exception:
            return None
        # rebuilt, it serialises to the same bytes (the plans are those bytes, as text)
        if st.state_text(plans=False).encode("utf-8") != rest:
            return None
        return st

    @classmethod
    def from_doc(cls, doc):
        """Build a State from an export document; raise ApiError 422 on anything off."""
        try:
            return cls._from_doc(doc)
        except ApiError:
            raise
        except Exception as e:  # any structural surprise means we did not produce it
            raise vfail(f"not an export of this service ({type(e).__name__})")

    @classmethod
    def _from_doc(cls, doc):
        need_obj(doc, ("format", "version", "state", "checksum"), what="document")
        if doc["format"] != EXPORT_FORMAT or not is_int(doc["version"]) \
                or doc["version"] not in (EXPORT_VERSION, STAGE2_VERSION, STAGE1_VERSION):
            raise vfail("unknown export format or version")
        s = doc["state"]
        salt = {EXPORT_VERSION: CHECKSUM_SALT, STAGE2_VERSION: STAGE2_SALT,
                STAGE1_VERSION: STAGE1_SALT}[doc["version"]]

        def checksum_ok():
            return isinstance(doc["checksum"], str) and \
                hashlib.sha256((salt + canon(s)).encode("utf-8")).hexdigest() == doc["checksum"]

        if doc["version"] == STAGE1_VERSION:
            if not checksum_ok():
                raise vfail("checksum mismatch")
            return cls._from_state(_stage2_state(_stage1_state(s)))
        if doc["version"] == STAGE2_VERSION:
            if not checksum_ok():
                raise vfail("checksum mismatch")
            return cls._from_state(_stage2_state(s))
        # A stage-2 document of this service is canonical: its checksum is the
        # one over the state rebuilt from it, so the multi-megabyte state is not
        # serialised a second time. Anything else gets the plain check over
        # canon(state), first, as before: same acceptance, same reasons.
        if not isinstance(doc["checksum"], str):
            raise vfail("checksum mismatch")
        try:
            st = cls._from_state(s)
        except Exception:
            if not checksum_ok():
                raise vfail("checksum mismatch")
            raise
        sb, hx = st._state_digest()
        if hx != doc["checksum"] and not checksum_ok():
            raise vfail("checksum mismatch")
        st.import_bytes = cls._doc_bytes(sb, hx)    # the export of the new state, for its snapshot
        return st

    @classmethod
    def _from_state(cls, s, plan_texts=None):
        """plan_texts: [(day, slots, canonical text)] read by from_export_bytes,
        standing for s["plans"] (then empty)."""
        need_obj(s, STAGE2_KEYS + ("floor", "scans", "summary_history"), what="state")
        st = cls()
        for t in s["teams"]:
            need_id(t, "team_id")
            if t in st.team_set:
                raise vfail("duplicate team")
            st.teams.append(t)
            st.team_set.add(t)
        for d in s["deployments"]:
            if d["team_id"] not in st.team_set or d["deployment_id"] in st.deps:
                raise vfail("inconsistent deployment")
            dep = Dep(need_id(d["deployment_id"], "deployment_id"), d["team_id"],
                      need_int(d["initial"]["criticality"], 1, 5, "criticality"),
                      need_windows(d["initial"]["windows"]))
            dep.crit = need_int(d["criticality"], 1, 5, "criticality")
            dep.windows = need_windows(d["windows"])
            dep.wset = frozenset(dep.windows)
            dep.changes = [dict(c) for c in d["changes"]]
            if d["last_scan_day"] is not None:
                need_day(d["last_scan_day"])
            dep.last_scan_day = d["last_scan_day"]
            for fz in d["freezes"]:
                need_obj(fz, ("from", "until", "day"), what="freeze")
                v = validate_freeze(dict(fz, deployment_id=dep.did))
                dep.freezes.append((v["from"], v["until"], v["day"]))
            st.deps[dep.did] = dep
            st.dep_order.append(dep.did)
        hist = s["token_history"]
        for caller, toks in hist.items():
            for tok in toks:
                need_token(tok)
                if tok in st.ever:
                    raise vfail("token reused in history")
                st.ever.add(tok)
            st.token_hist[caller] = list(toks)
        valid_callers = {"feed", "scanner", "ops"} | {"team:" + t for t in st.teams}
        if set(s["tokens"]) != valid_callers or not set(hist) <= valid_callers:
            raise vfail("token table names unknown callers")
        for caller, tok in s["tokens"].items():
            if caller not in hist or not hist[caller] or hist[caller][-1] != tok:
                raise vfail("token table inconsistent")
            st.token_of[caller] = tok
            st.caller_of[tok] = caller
        for r in s["releases"]:
            need_obj(r, ("ecosystem", "package", "version", "day", "requires"), what="release")
            v = validate_release(r)
            pkg, vt = v["pkg"], v["vt"]
            if st.released(pkg, vt):
                raise vfail("duplicate release")
            bisect.insort(st.rel.setdefault(pkg, []), vt)
            st.rel_str.setdefault(pkg, {})[vt] = r["version"]
            st._add_release(pkg, r["version"], r["day"], vt, v["requires"])
        for y in s["yanks"]:
            need_obj(y, ("ecosystem", "package", "version", "day"), what="yank")
            v = validate_yank(y)
            pkg, vt = v["pkg"], v["vt"]
            if not st.released(pkg, vt) or vt in st.yanked.get(pkg, ()) or st.rel_str[pkg][vt] != y["version"]:
                raise vfail("yank of no release, or twice")
            st._add_yank(pkg, vt, v["day"])
        for a in s["advisories"]:
            v = validate_advisory({"advisory_id": a["advisory_id"], "ecosystem": a["ecosystem"],
                                   "package": a["package"], "ranges": a["ranges"], "severity": a["severity"],
                                   "likelihood": a["likelihood"], "day": a["published_day"]})
            if v["advisory_id"] in st.advs:
                raise vfail("duplicate advisory")
            adv = Adv()
            adv.aid = v["advisory_id"]
            adv.package = v["pkg"]
            adv.ranges_json = [{"introduced": r["introduced"], "fixed": r["fixed"]} for r in v["ranges"]]
            adv.ranges = v["parsed"]
            adv.severity = v["severity"]
            adv.likelihood = v["likelihood"]
            adv.published_day = v["day"]
            adv.exploited_day = None if a["exploited_day"] is None else need_day(a["exploited_day"])
            st.advs[adv.aid] = adv
            st.adv_order.append(adv.aid)
            st.advs_by_pkg.setdefault(adv.package, []).append(adv.aid)
        # running packages
        for d in s["deployments"]:
            dep = st.deps[d["deployment_id"]]
            sv = validate_scan({"day": 0, "packages": d["packages"]})
            for p, (vs, vt) in sv["packages"].items():
                if not st.released(p, vt):
                    raise vfail("deployment runs an unreleased version")
                st.runners.setdefault(p, set()).add(dep.did)
            dep.pk = sv["packages"]
        # scan history: each deployment's last scan is what it runs. Scans repeat the same
        # entries: each distinct entry is validated once.
        seen_entry = {}
        entry_key = itemgetter("ecosystem", "package", "version")

        def scan_packages(ps):
            if not isinstance(ps, list):
                raise vfail("packages must be an array")
            # fast path: every entry an object of exactly the three fields, each seen before
            try:
                if set(map(type, ps)) <= {dict} and set(map(len, ps)) <= {3}:
                    out = dict(map(seen_entry.__getitem__, map(entry_key, ps)))
                    if len(out) == len(ps):
                        return out
                    raise vfail("package listed twice")
            except (KeyError, TypeError):
                pass
            out = {}
            for e in ps:
                try:
                    k = entry_key(e) if type(e) is dict and len(e) == 3 else None
                    hit = None if k is None else seen_entry.get(k)
                except (KeyError, TypeError):
                    k = hit = None
                if hit is None:
                    hit = next(iter(validate_scan({"day": 0, "packages": [e]})["packages"].items()))
                    if not st.released(hit[0], hit[1][1]):
                        raise vfail("a scan names an unreleased version")
                    if k is not None:
                        seen_entry[k] = hit
                if hit[0] in out:
                    raise vfail("package listed twice")
                out[hit[0]] = hit[1]
            return out

        for sc in s["scans"]:
            need_obj(sc, ("day", "deployment_id", "packages"), what="scan")
            dep = st.deps.get(sc["deployment_id"])
            if dep is None:
                raise vfail("scan of an unknown deployment")
            day = need_day(sc["day"])
            if dep.sdays and day < dep.sdays[-1]:
                raise vfail("scans out of order")
            st._add_scan(dep, day, scan_packages(sc["packages"]))
        for dep in st.deps.values():
            if dep.sdays:
                if dep.sdays[-1] != dep.last_scan_day or dep.spks[-1] != dep.pk:
                    raise vfail("scan history does not end in the deployment's scan")
                dep.spks[-1] = dep.pk
            elif dep.last_scan_day is not None or dep.pk:
                raise vfail("scan history misses a scan")
        # The advisories holding a running (package, version), worked out once
        # per distinct pair (deployments mostly share them). Keyed by the version
        # text (a short string) rather than its key (crane keys are long tuples).
        hold = {}

        def holding(p, r):
            h = hold.get((p, r[0]))
            if h is None:
                h = hold[(p, r[0])] = frozenset(a for a in st.advs_by_pkg.get(p, ())
                                                if in_ranges(r[1], st.advs[a].ranges))
            return h

        # what _insert_open does, in bulk: per-deployment lists are sorted once at the end
        by_dep = {}
        deps, advs, opn, otext, by_adv, agg = st.deps, st.advs, st.open, st._open_text, st.open_by_adv, st.agg
        for e in s["exposures_open"]:
            did, aid = e["deployment_id"], e["advisory_id"]
            dep, adv = deps[did], advs[aid]
            r = dep.pk.get(adv.package)
            if r is None or aid not in (hold.get((adv.package, r[0])) or holding(adv.package, r)):
                raise vfail("open exposure does not hold")
            k = (did, aid)
            if k in opn:
                raise vfail("duplicate open exposure")
            od, fb = e["opened_day"], e["fix_by"]
            if type(od) is not int or type(fb) is not int or od < 0 or fb < 0:
                need_day(od), need_day(fb)
            opn[k] = [od, fb]
            rec = [aid, od, fb, None]
            hist = st.exp_hist.get(did)
            if hist is None:
                st.exp_hist[did] = [rec]
            else:
                hist.append(rec)
            st._open_rec[k] = rec
            # ids match ID_RE, so they never need JSON escaping
            otext[k] = '{"advisory_id":"%s","deployment_id":"%s","fix_by":%d,"opened_day":%d}' % (aid, did, fb, od)
            lst = by_dep.get(did)
            if lst is None:
                by_dep[did] = [aid]
            else:
                lst.append(aid)
            ds = by_adv.get(aid)
            if ds is None:
                by_adv[aid] = {did}
            else:
                ds.add(did)
            # _agg(did, aid, fb, 1)
            expl = adv.exploited_day is not None
            a = agg.get(fb)
            if a is None:
                a = agg[fb] = [0, 0, 0]
            a[0] += 1
            a[1] += dep.crit * adv.severity * (10 if expl else 1)
            a[2] += expl
        for did, lst in by_dep.items():
            lst.sort()
            st.open_by_dep[did] = lst
        # every holding pair must be open: each open pair holds and is unique,
        # so equal counts mean the same pairs
        if sum(len(holding(p, r)) for dep in st.deps.values() for p, r in dep.pk.items()) \
                != len(st.open):
            raise vfail("missing open exposure")
        add_closed, eh = st._add_closed, st.exp_hist
        for c in s["exposures_closed"]:
            did, aid = c["deployment_id"], c["advisory_id"]
            if did not in deps or aid not in advs:
                raise vfail("closed exposure references unknown ids")
            od, fb, cd = c["opened_day"], c["fix_by"], c["closed_day"]
            if type(od) is not int or type(fb) is not int or type(cd) is not int or od < 0 or fb < 0 or cd < 0:
                need_day(od), need_day(fb), need_day(cd)
            add_closed(did, aid, od, fb, cd)
            hist = eh.get(did)
            if hist is None:
                eh[did] = [[aid, od, fb, cd]]
            else:
                hist.append([aid, od, fb, cd])
        # Plans repeat the same upgrades day after day: each distinct upgrade is
        # validated, built and serialised once (all four values are strings, so
        # a cache hit means the same four strings).
        seen_obj, seen_txt = {}, {}
        up_key = itemgetter("deployment_id", "ecosystem", "package", "version")
        for p in s["plans"]:
            need_obj(p, ("day", "slots", "upgrades"), what="plan")
            if need_day(p["day"]) in st.plans:
                raise vfail("duplicate plan")
            need_int(p["slots"], 0, 1000, "slots")
            if not isinstance(p["upgrades"], list):
                raise vfail("upgrades must be an array")
            ul = p["upgrades"]
            try:
                # every upgrade an object of exactly the four fields, each seen before
                if not set(map(type, ul)) <= {dict} or not set(map(len, ul)) <= {4}:
                    raise KeyError
                keys = list(map(up_key, ul))
                ups = list(map(seen_obj.__getitem__, keys))
            except (KeyError, TypeError):
                for u in ul:
                    if type(u) is dict and len(u) == 4:
                        try:
                            if up_key(u) in seen_obj:
                                continue
                        except (KeyError, TypeError):
                            pass
                    need_obj(u, ("deployment_id", "ecosystem", "package", "version"), what="upgrade")
                    eco = need_eco(u, "upgrade")
                    parse_version(u["version"], eco=eco)
                    nu = {"deployment_id": need_id(u["deployment_id"], "deployment_id"),
                          "ecosystem": eco,
                          "package": need_pkg(u["package"]),
                          "version": u["version"]}
                    k = (nu["deployment_id"], eco, nu["package"], nu["version"])
                    seen_obj[k] = nu
                    seen_txt[k] = '{"deployment_id":%s,"ecosystem":%s,"package":%s,"version":%s}' % (
                        _js(k[0]), _js(k[1]), _js(k[2]), _js(k[3]))
                keys = list(map(up_key, ul))
                ups = list(map(seen_obj.__getitem__, keys))
            st._add_plan({"day": p["day"], "slots": p["slots"], "upgrades": ups},
                         '{"day":%d,"slots":%d,"upgrades":[%s]}' % (
                             p["day"], p["slots"], ",".join(map(seen_txt.__getitem__, keys))))
        for day, slots, text in plan_texts or ():
            if s["plans"] or day in st.plans:
                raise vfail("duplicate plan")
            need_int(slots, 0, 1000, "slots")
            st._add_plan_text(day, text)
        st.highest = need_day(s["highest_day"])
        for adv in st.advs.values():
            if adv.exploited_day is not None and adv.exploited_day > st.highest:
                raise vfail("exploited_day after the highest accepted day")
        st.floor = need_day(s["floor"])
        if st.floor > st.highest:
            raise vfail("floor above the highest accepted day")
        for sh in s["summary_history"]:
            need_obj(sh, ("agg", "day"), what="summary snapshot")
            day = need_day(sh["day"])
            if day >= st.highest or (st.sum_days and day <= st.sum_days[-1]):
                raise vfail("summary snapshots out of order")
            if not isinstance(sh["agg"], list):
                raise vfail("bad summary snapshot")
            rows = []
            for r in sh["agg"]:
                if type(r) is not list or len(r) != 4 or set(map(type, r)) != {int}:
                    raise vfail("bad summary snapshot")
                rows.append(tuple(r))
            st._add_summary_snap(day, rows)
        for caller, keys in s["idempotency"].items():
            if not isinstance(keys, dict):
                raise vfail("stored responses must be an object")
            st.idem[caller] = {}
            for k, r in keys.items():
                if not isinstance(k, str) or not (1 <= len(k) <= 200):
                    raise vfail("bad stored key")
                if "plan_day" in r:
                    need_obj(r, ("method", "path", "body", "status", "plan_day"), what="stored response")
                    if (r["method"], r["path"], r["status"]) != ("POST", "/plans", 201) \
                            or not is_int(r["plan_day"]) or r["plan_day"] not in st.plans:
                        raise vfail("stored response refers to no plan")
                    resp = st.plan_response_text(r["plan_day"])
                else:
                    need_obj(r, ("method", "path", "body", "status", "response"), what="stored response")
                    resp = need_str(r["response"], "response")
                    json.loads(resp)
                json.loads(need_str(r["body"], "body"))
                need_int(r["status"], 200, 499, "status")
                st.put_idem(caller, k, need_str(r["method"], "method"), need_str(r["path"], "path"),
                            r["body"], r["status"], resp, r.get("plan_day"))
        return st
