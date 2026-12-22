"""Per-ecosystem version syntax and order (stage-2 contract section V).

parse(ecosystem, text) returns a key; keys of one ecosystem compare with the
ecosystem's order, and two texts are the *same version* exactly when their
keys are equal. Invalid text (or longer than 64 characters) raises ValueError.
"""
import re

ECOSYSTEMS = ("plain", "wren", "heron", "crane")
MAX_LEN = 64

_N = r"(?:0|[1-9][0-9]{0,8})"

# plain: N.N.N
_PLAIN = re.compile(rf"({_N})\.({_N})\.({_N})")

# wren: N.N.N[-PRE][+BUILD]; identifiers [0-9A-Za-z-]+ joined by dots
_WREN = re.compile(rf"({_N})\.({_N})\.({_N})(?:-([0-9A-Za-z.-]+))?(?:\+([0-9A-Za-z.-]+))?")
_IDENT = re.compile(r"[0-9A-Za-z-]+")
_DIGITS = re.compile(r"[0-9]+")
_NUM = re.compile(_N)

# heron: [N!]N(.N){0,4}[aN|bN|rcN|.postN|.devN]
_HERON = re.compile(rf"(?:({_N})!)?({_N}(?:\.{_N}){{0,4}})(?:(a|b|rc)({_N})|\.(post|dev)({_N}))?")
_HERON_RANK = {"dev": 0, "a": 1, "b": 2, "rc": 3, None: 4, "post": 5}

# crane: [N:]upstream[-REV]
_CRANE = re.compile(rf"(?:({_N}):)?([0-9][0-9A-Za-z.+~]*)(?:-([0-9A-Za-z.+~]+))?")
_RUNS = re.compile(r"([^0-9]*)([0-9]*)")
_PAIRS = 34  # a <= 64-character part has at most 33 (non-digit, digit) pairs


def _crane_char(c):
    if c == "~":
        return -1
    if c.isalpha():
        return ord(c)          # letters, compared as strings: 65..122
    if c == ".":
        return 300
    return 301                 # "+"


def _crane_part(s):
    """Fixed-length key: (non-digit run, digit run) pairs, padded with empty
    pairs, which compare as end-of-run and 0, the same as missing pairs."""
    pairs = []
    for run, digits in _RUNS.findall(s):
        if not run and not digits:
            continue
        if len(digits) > 9:
            raise ValueError("digit run longer than 9 digits")
        pairs.append((tuple(_crane_char(c) for c in run) + (0,), int(digits) if digits else 0))
    pad = ((0,), 0)
    return tuple(pairs) + (pad,) * (_PAIRS - len(pairs))


def _wren(m):
    a, b, c, pre, build = m.groups()
    if build is not None:
        for ident in build.split("."):
            if not _IDENT.fullmatch(ident):
                raise ValueError("empty build identifier")
    if pre is None:
        return (int(a), int(b), int(c), 1, ())
    ids = []
    for ident in pre.split("."):
        if not _IDENT.fullmatch(ident):
            raise ValueError("empty pre-release identifier")
        if _DIGITS.fullmatch(ident):
            if not _NUM.fullmatch(ident):
                raise ValueError("numeric pre-release identifier with a leading zero or over 9 digits")
            ids.append((1, int(ident), ""))   # numeric identifiers are NEWER than alphanumeric (contract V, amended)
        else:
            ids.append((0, 0, ident))
    return (int(a), int(b), int(c), 0, tuple(ids))


def _heron(m):
    epoch, release, pre, pre_n, post_dev, pd_n = m.groups()
    nums = [int(x) for x in release.split(".")]
    nums += [0] * (5 - len(nums))
    kind = pre or post_dev
    n = int(pre_n if pre is not None else pd_n) if kind is not None else 0
    return (int(epoch) if epoch is not None else 0, tuple(nums), _HERON_RANK[kind], n)


def _crane(m):
    epoch, upstream, rev = m.groups()
    return (int(epoch) if epoch is not None else 0, _crane_part(upstream), _crane_part(rev if rev is not None else "0"))


_RE = {"plain": _PLAIN, "wren": _WREN, "heron": _HERON, "crane": _CRANE}


_MEMO = {}
_MEMO_MAX = 200000


def parse(eco, text):
    """Memoised: a state holds a few thousand distinct versions, each named many
    times (scans, advisories, plans). Keys are immutable; failures are not kept."""
    if type(text) is str:
        r = _MEMO.get((eco, text))
        if r is not None:
            return r
    r = _parse(eco, text)
    if len(_MEMO) >= _MEMO_MAX:
        _MEMO.clear()
    _MEMO[(eco, text)] = r
    return r


def _parse(eco, text):
    if not isinstance(text, str):
        raise ValueError("version must be a string")
    if len(text) > MAX_LEN:
        raise ValueError("version longer than 64 characters")
    m = _RE[eco].fullmatch(text)
    if not m:
        raise ValueError(f"not a {eco} version")
    if eco == "plain":
        return (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    if eco == "wren":
        return _wren(m)
    if eco == "heron":
        return _heron(m)
    return _crane(m)
