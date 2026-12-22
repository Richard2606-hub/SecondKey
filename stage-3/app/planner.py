"""Stage-3 plans: rule 3 with requirements (R3''), rule 4 replaced (R4'').

Stage-3 contract section P. A plan is a set of upgrades (deployment, package,
target), at most one per deployment and package, of eligible deployments to
allowed targets (released, not yanked, newer than running), within `slots`
slots (a wren/heron/crane upgrade joining a (package, version) already on the
plan costs no slot). R3'': for every deployment with upgrades, in post(D)
(every upgrade of D applied), every requirement of an upgraded package holds
and every requirement on an upgraded package holds. R4'': while slots remain,
no eligible deployment has a set of new upgrades, valid together with the
plan, that closes an open exposure.

The plan is the stage-3 starting policy, as the spec words it: walk the §14
list (open exposures of eligible deployments with a closing allowed target,
weight descending, then deployment, advisory); for each exposure whose
(deployment, package) has no upgrade yet, add the oldest closing version rule 3
allows (requirements and slots); walk again while a walk adds; when a walk adds
nothing, add the smallest set (fewest upgrades) that closes the first exposure
on the list a set can close, and walk again. It stops only when no addable
closing set is left, so R4'' holds.

(Value-ordered plans, as in stage 2, were measured against it on seeded
quarters with requirements: a fraction of a percent lower loss on average but
higher on several seeds, so S3-12, "at least as well on every seed", is met by
planning exactly as the starting policy does. checks/quarter_sim3.py.)

Searching a set: a deployment's upgrades are grown from a closing upgrade by
repairing the first broken requirement that involves an upgraded package,
either by upgrading the required package into the range or by upgrading the
requiring one (to any target). Every valid set containing the current one
contains one of these repairs, so the search, by increasing size, finds the
smallest valid set when one exists. A deployment's search only changes when its
own upgrades change: other deployments' upgrades only use up slots, and a new
(package, version) group costs the slot it saves.
"""
import bisect
import heapq

NODE_LIMIT = 4000          # search nodes per set search (each node: one candidate set)


def holds(v, lo, hi):
    return v is not None and (lo is None or lo <= v) and (hi is None or v < hi)


class Ctx:
    """One eligible deployment while a plan is built."""
    __slots__ = ("dep", "did", "run", "A", "req_on", "stamp", "items", "failed", "failed2")

    def __init__(self, dep):
        self.dep = dep
        self.did = dep.did
        self.run = {p: r[1] for p, r in dep.pk.items()}     # package -> running version key
        self.A = {}                # package -> (target index, target key): its upgrades in the plan
        self.req_on = None         # package -> [(requiring package, lo, hi)] over post(D); None: stale
        self.stamp = 0
        self.items = []            # indices into the walk list
        self.failed = []           # positions whose walk step found nothing since the last change
        self.failed2 = []          # positions whose set search found nothing since the last change


class Builder:
    def __init__(self, st, day, slots, items, dep_items):
        self.st = st
        self.reqs = st.reqs
        self.day = day
        self.slots = slots
        self.used = 0
        self.groups = set()        # (package, target index) of non-plain upgrades on the plan
        self.ups = {}              # (did, package) -> target index
        self.items = items         # [(did, aid, package, closing target indices, weight)]
        self.ctx = {}
        for did, ks in dep_items.items():
            c = self.ctx[did] = Ctx(st.deps[did])
            c.items = ks

    # ---------- plan state

    def cost(self, p, j):
        return 0 if p[0] != "plain" and (p, j) in self.groups else 1

    def add(self, ctx, p, j):
        info = self.st.pkg_info(p)
        self.used += self.cost(p, j)
        if p[0] != "plain":
            self.groups.add((p, j))
        self.ups[(ctx.did, p)] = j
        vt = info.versions[j]
        ro = ctx.req_on
        if ro is not None and self.reqs:
            # p's requirements are now those of its target release
            reqs, run = self.reqs, ctx.run
            for r in reqs.get((p, ctx.run[p]), ()):
                b = (p[0], r[0])
                if b in run:
                    ro[b].remove((p, r[3], r[4]))
            for r in reqs.get((p, vt), ()):
                b = (p[0], r[0])
                if b in run:
                    ro.setdefault(b, []).append((p, r[3], r[4]))
        ctx.A[p] = (j, vt)
        ctx.stamp += 1

    def post(self, ctx, p, S=None):
        if S is not None:
            s = S.get(p)
            if s is not None:
                return s[1]
        a = ctx.A.get(p)
        if a is not None:
            return a[1]
        return ctx.run.get(p)

    def req_on(self, ctx):
        """Requirements on each running package by the running packages, each by the
        release of its post(D) version (its plan target when it has one)."""
        ro = ctx.req_on
        if ro is None:
            ro = {}
            reqs = self.reqs
            if reqs:
                run, A = ctx.run, ctx.A
                for y, vt in run.items():
                    a = A.get(y)
                    for r in reqs.get((y, vt if a is None else a[1]), ()):
                        b = (y[0], r[0])
                        if b in run:
                            ro.setdefault(b, []).append((y, r[3], r[4]))
            ctx.req_on = ro
        return ro

    def single_ok(self, ctx, p, vt):
        """Rule 3 (requirements) for adding the upgrade p -> vt to the deployment's upgrades."""
        reqs = self.reqs
        if not reqs:
            return True
        for r in reqs.get((p, vt), ()):
            if not holds(self.post(ctx, (p[0], r[0])), r[3], r[4]):
                return False
        for y, lo, hi in self.req_on(ctx).get(p, ()):
            if not holds(vt, lo, hi):
                return False
        return True

    def violation(self, ctx, S):
        """The first requirement broken in post(D) with the deployment's upgrades
        plus S that involves a package of S: (requiring, required, lo, hi) or None.
        (Requirements involving only the plan's upgrades already hold.)"""
        reqs = self.reqs
        ro = self.req_on(ctx)
        for p in sorted(S):
            vt = S[p][1]
            for r in reqs.get((p, vt), ()):
                b = (p[0], r[0])
                if not holds(self.post(ctx, b, S), r[3], r[4]):
                    return p, b, r[3], r[4]
            for y, lo, hi in ro.get(p, ()):
                if y in S:         # y moves too: its new release's requirements are checked as its own
                    continue
                if not holds(vt, lo, hi):
                    return y, p, lo, hi
        return None

    def targets(self, ctx, p):
        """Allowed targets of a running package: (first index, versions)."""
        info = self.st.pkg_info(p)
        return bisect.bisect_right(info.versions, ctx.run[p]), info.versions

    def can_hold(self, ctx, S, q, vt):
        """Necessary for q -> vt in a valid set grown from S: each requirement of the
        release (q, vt) can still hold (the required package runs, and its version in
        S, in the plan, or one it runs or could move to lies in the range)."""
        reqs = self.reqs.get((q, vt))
        if not reqs:
            return True
        run, A = ctx.run, ctx.A
        for r in reqs:
            b = (q[0], r[0])
            rv = run.get(b)
            if rv is None:
                return False
            lo, hi = r[3], r[4]
            s = S.get(b)
            if s is not None or b in A:
                if not holds(s[1] if s is not None else A[b][1], lo, hi):
                    return False
                continue
            if holds(rv, lo, hi):
                continue
            vers = self.st.pkg_info(b).versions
            i = bisect.bisect_right(vers, rv)
            if lo is not None:
                i = max(i, bisect.bisect_left(vers, lo))
            if i >= len(vers) or (hi is not None and not vers[i] < hi):
                return False
        return True

    def find_set(self, ctx, seeds, min_size=1, room=None):
        """Smallest set of new upgrades of the deployment containing one of the seed
        upgrades [(package, index)], valid with the plan (rule 3, slots). Returns
        {package: (index, key)} or None (self.exhausted: the node budget ran out)."""
        if room is None:
            room = self.slots - self.used
        free = len(ctx.run) - len(ctx.A)
        budget = self._budget = [NODE_LIMIT]
        for k in range(max(1, min_size), free + 1):
            seen = {}
            for p, j in seeds:
                c = self.cost(p, j)
                if c > room:
                    continue
                info = self.st.pkg_info(p)
                if not self.can_hold(ctx, {}, p, info.versions[j]):
                    continue
                seen.setdefault(None, 0)
                r = self._grow(ctx, {p: (j, info.versions[j])}, c, room, k - 1, seen, budget)
                if r is not None:
                    return r
                if budget[0] <= 0:
                    return None
            if not seen:           # no seed fits at all
                return None
        return None

    @property
    def exhausted(self):
        return self._budget[0] < 0

    def impossible(self, ctx, aid, closing):
        """True when no set of upgrades of the deployment closing the exposure is valid
        at all (with no other upgrade and no slot limit). Then none is valid with any
        plan either: the plan's upgrades of the deployment plus such a set would be
        one. Kept until the deployment's packages or open exposures change or one of
        its packages gets a new release (yanks only remove targets)."""
        st = self.st
        dep = ctx.dep
        grp = st._dep_groups(dep)
        sig = sum(len(st.rel.get(p, ())) for p in dep.pk)
        key = ("none", dep.did, aid)
        c = st._plan_items.get(key)
        if c is not None and c[0] is grp and c[1] == sig:
            return c[2]
        p = st.advs[aid].package
        bare = Ctx(dep)
        S = self.find_set(bare, [(p, j) for j in closing], min_size=1, room=1 << 30)
        res = S is None and not self.exhausted
        st._plan_items[key] = (grp, sig, res)
        return res

    def _grow(self, ctx, S, cost, room, left, seen, budget):
        key = frozenset((p, s[0]) for p, s in S.items())
        if seen.get(key, -1) >= left:
            return None
        seen[key] = left
        budget[0] -= 1
        if budget[0] < 0:
            return None
        v = self.violation(ctx, S)
        if v is None:
            return S
        if left == 0:
            return None
        y, b, lo, hi = v
        opts = []
        if b in ctx.run and b not in ctx.A and b not in S:
            start, vers = self.targets(ctx, b)
            for j in range(start, len(vers)):
                if holds(vers[j], lo, hi):
                    opts.append((b, j, vers[j]))
        if y not in ctx.A and y not in S:
            start, vers = self.targets(ctx, y)
            for j in range(start, len(vers)):
                opts.append((y, j, vers[j]))
        for q, j, vt in opts:
            c = cost + self.cost(q, j)
            if c > room or not self.can_hold(ctx, S, q, vt):
                continue
            S2 = dict(S)
            S2[q] = (j, vt)
            r = self._grow(ctx, S2, c, room, left - 1, seen, budget)
            if r is not None:
                return r
            if budget[0] < 0:
                return None
        return None

    # ---------- the walks

    def pick(self, ctx, p, closing):
        """Target for one exposure: the oldest closing version rule 3 allows."""
        if self.used >= self.slots:        # only joining a (package, version) on the plan is free
            if p[0] == "plain":
                return None
            groups = self.groups
            closing = [j for j in closing if (p, j) in groups]
            if not closing:
                return None
        vers = self.st.pkg_info(p).versions
        for j in closing:
            if self.single_ok(ctx, p, vers[j]):
                return j
        return None

    def run(self):
        """Walks and sets until neither adds anything (R4'' holds then).

        Only what can change is looked at again: a position whose walk step found
        nothing is retried only after its deployment's upgrades change (other
        deployments' upgrades only use up slots), and once no slot is left a plain
        exposure, or one no planned (package, version) closes, is dropped for good
        (no new group can appear without a slot)."""
        items = self.items
        n = len(items)
        ups = self.ups
        ctx_of = self.ctx
        slots = self.slots
        queued = bytearray(n)              # waiting in walk_q or nxt
        walk_q = []                        # heap: positions later in the current walk
        nxt = []                           # positions for the next walk
        p2 = None                          # heap: positions whose set search may have changed
        p2_in = bytearray(n)
        cur = [-1]

        def touched(ctx):
            for k in ctx.failed:
                if (ctx.did, items[k][2]) in ups or queued[k]:
                    continue
                queued[k] = 1
                if k > cur[0]:
                    heapq.heappush(walk_q, k)
                else:
                    nxt.append(k)
            ctx.failed = []
            if p2 is not None:
                for k in ctx.failed2:
                    if (ctx.did, items[k][2]) in ups or p2_in[k]:
                        continue
                    p2_in[k] = 1
                    heapq.heappush(p2, k)
            ctx.failed2 = []

        def step(k):
            did, aid, p, closing, _ = items[k]
            if (did, p) in ups:
                return False
            ctx = ctx_of[did]
            if self.used >= slots:         # only joining a (package, version) on the plan is free
                if p[0] == "plain":
                    return False
                groups = self.groups
                closing = [j for j in closing if (p, j) in groups]
                if not closing:
                    return False
            vers = self.st.pkg_info(p).versions
            for j in closing:
                if self.single_ok(ctx, p, vers[j]):
                    self.add(ctx, p, j)
                    touched(ctx)
                    return True
            ctx.failed.append(k)
            return False

        added = False
        for k in range(n):                 # the first walk: every position once, in order
            cur[0] = k
            if step(k):
                added = True
        while True:
            if added:
                added = False
                walk_q = nxt
                heapq.heapify(walk_q)
                nxt = []
                while walk_q:
                    k = heapq.heappop(walk_q)
                    queued[k] = 0
                    cur[0] = k
                    if step(k):
                        added = True
                continue
            # a walk added nothing: the first exposure a set of upgrades can close
            if not self.reqs:
                return             # without requirements a set closes nothing a single upgrade can't
            if p2 is None:
                p2 = sorted(k for c in ctx_of.values() for k in c.failed)
                for k in p2:
                    p2_in[k] = 1
            found = False
            cur[0] = n                     # what a set touches waits for the next walk
            while p2:
                k = heapq.heappop(p2)
                p2_in[k] = 0
                did, aid, p, closing, _ = items[k]
                if (did, p) in ups:
                    continue
                ctx = ctx_of[did]
                if self.used >= slots:     # no slot left: only sets joining planned groups
                    if p[0] == "plain":
                        continue
                    groups = self.groups
                    seeds = [(p, j) for j in closing if (p, j) in groups]
                else:
                    seeds = [(p, j) for j in closing]
                S = None
                # with no slot left the search is bounded by the planned groups and is
                # cheap, while proving a set impossible means an unbounded search: the
                # proof (cached) is only worth it while slots remain. Either way no set
                # is found when none is valid at all, so the plan is the same.
                if seeds and (self.used >= slots or not self.impossible(ctx, aid, closing)):
                    S = self.find_set(ctx, seeds, min_size=2)
                if S is None:
                    if seeds:
                        ctx.failed2.append(k)
                    continue
                for q in sorted(S):
                    self.add(ctx, q, S[q][0])
                touched(ctx)
                found = True
                break
            if not found:
                return
            added = True

def _dep_rows(st, dep):
    """The deployment's exposures that some allowed target closes:
    [(criticality x severity, aid, package, closing target indices, fix_by, advisory)],
    cached until its open set, packages or criticality, or the releases, yanks or
    advisories of one of those packages change."""
    grp = st._dep_groups(dep)
    gen = st._pkg_gen
    sig = sum(gen.get(g[0], 0) for g in grp)     # counts only grow: equal sums, no change
    c = st._plan_items.get(dep.did)
    if c is not None and c[0] is grp and c[1] == dep.crit and c[2] == sig:
        return c[3]
    rows = []
    advs = st.advs
    crit = dep.crit
    for pkg, r, fbs, aids in grp:
        info = st.pkg_info(pkg)
        idx = bisect.bisect_right(info.versions, r)
        if idx >= len(info.versions):
            continue
        cm = st._plan_items.setdefault(("closing",), {})
        g = gen.get(pkg, 0)
        m = cm.get(pkg)
        if m is None or m[0] != g:
            m = cm[pkg] = (g, {})
        memo = m[1]
        for aid, fb in zip(aids, fbs):
            b = info.bit[aid]
            cl = memo.get((idx, b))
            if cl is None:
                masks = info.masks
                cl = memo[(idx, b)] = [j for j in range(idx, len(masks)) if not (masks[j] >> b) & 1]
            if cl:
                adv = advs[aid]
                rows.append((crit * adv.severity, aid, pkg, cl, fb, adv))
    rows = (rows, sorted(r[4] for r in rows))
    st._plan_items[dep.did] = (grp, crit, sig, rows)
    return rows


def build_items(st, day):
    """The §14 list: open exposures of eligible deployments with a closing allowed
    target, weight descending, then deployment, advisory. Returns the list and,
    per deployment, the positions of its exposures."""
    dow = day % 7
    elig, rows_of, over = [], [], []
    for did in sorted(st.open_by_dep):
        dep = st.deps[did]
        if dow not in dep.wset or (dep.freezes and dep.frozen(day)):
            continue
        elig.append(did)
        r = _dep_rows(st, dep)
        rows_of.append(r)
        over.append(bisect.bisect_left(r[1], day))      # how many are overdue on the day
    # Weights change only with the rows, exploit flags (an exploited_day is never
    # after a plan's day) and overdue crossings: the same list as last time is kept.
    nexpl = sum(1 for a in st.advs.values() if a.exploited_day is not None)
    last = st._plan_items.get(("list",))
    if last is not None and last[0] == elig and last[2] == over and last[3] == nexpl \
            and len(last[1]) == len(rows_of) and all(a is b for a, b in zip(last[1], rows_of)):
        return last[4], last[5]
    items = []
    for did, (rows, _) in zip(elig, rows_of):
        items.extend([(-w * (10 if adv.exploited_day is not None and adv.exploited_day <= day else 1)
                        * (5 if day > fb else 1), did, aid, pkg, cl)
                       for w, aid, pkg, cl, fb, adv in rows])
    items.sort()                   # (-weight, deployment, advisory) is unique
    out = []
    dep_items = {}
    for k, (w, did, aid, pkg, cl) in enumerate(items):
        out.append((did, aid, pkg, cl, -w))
        lst = dep_items.get(did)
        if lst is None:
            dep_items[did] = [k]
        else:
            lst.append(k)
    st._plan_items[("list",)] = (elig, rows_of, over, nexpl, out, dep_items)
    return out, dep_items


def compute(st, day, slots):
    """The stage-3 plan: [(did, package, target index)] sorted by deployment, package."""
    if slots == 0:
        return []
    items, dep_items = build_items(st, day)
    b = Builder(st, day, slots, items, dep_items)
    b.run()
    return sorted((did, p, j) for (did, p), j in b.ups.items())
