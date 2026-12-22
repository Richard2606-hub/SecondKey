"""S2-08..S2-13 own check: contract section V reference cases, in-process.

  python checks/check_versions.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import versions  # noqa: E402

FAILS = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        FAILS.append(name)


def key(e, t):
    return versions.parse(e, t)


def bad(e, t):
    try:
        versions.parse(e, t)
        return False
    except ValueError:
        return True


CHAINS = {
    "plain": ["0.0.0", "0.0.1", "0.1.0", "1.0.0", "1.2.10", "1.10.0", "999999999.0.0"],
    "wren": ["1.0.0-alpha", "1.0.0-alpha.beta", "1.0.0-alpha.1", "1.0.0-beta", "1.0.0-beta.2",
             "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0-1", "1.0.0", "1.0.1-x", "1.0.1-x.y", "1.0.1-x.0",
             "1.0.1-x.7", "1.0.1-0", "1.0.1-0.a", "1.0.1-0.0", "1.0.1-3", "1.0.1-12", "1.0.1", "2.0.0"],
    "heron": ["1.0.dev0", "1.0a1", "1.0b1", "1.0rc1", "1.0", "1.0.post1", "1.1", "9.9", "1!0.1"],
    "crane": ["1.0~rc1", "1.0", "1.0a", "1.0.1", "1.0+b1", "1.2", "1:0.5", "1:9", "2:0.1"],
}
SAME = {
    "wren": [("1.0.0+a", "1.0.0+b"), ("1.0.0+a", "1.0.0")],
    "heron": [("2.0", "2.0.0"), ("2", "2.0.0.0.0"), ("0!1.0", "1.0")],
    "crane": [("1.2", "1.2-0"), ("1.2", "1.02"), ("0:1.2", "1.2"), ("1.0-1", "1.0-01")],
}
INVALID = {
    "plain": ["1.0", "01.0.0", "1.0.0-a", "", "1.0.0.0", "1234567890.0.0"],
    "wren": ["1.0.0-01", "1.0", "1.0.0-", "1.0.0+", "01.0.0", "1.0.0-a..b", "1.0.0+a..b", "1.0.0-1234567890"],
    "heron": ["1.0.0.0.0.0", "1.0a1.post1", "v1.0", "1.0-1", "01.0", "1.0.post", "1.0c1", "1!"],
    "crane": ["a1.0", "1.0-", "1.0-1-2", "01:1.0", "1.1234567890", "1.0-1234567890", "", "1:"],
}

for e, chain in CHAINS.items():
    ks = [key(e, t) for t in chain]
    check(f"{e} strictly increasing chain", all(ks[i] < ks[i + 1] for i in range(len(ks) - 1)))
for e, pairs in SAME.items():
    for a, b in pairs:
        check(f"{e} {a} same as {b}", key(e, a) == key(e, b))
for e, texts in INVALID.items():
    for t in texts:
        check(f"{e} invalid {t!r}", bad(e, t))
for e in versions.ECOSYSTEMS:
    check(f"{e} longer than 64 chars refused", bad(e, "1.0." + "1" * 61) if e != "plain" else bad(e, "1." * 33 + "1"))
check("crane 0123456789-digit run (10) refused, 9 allowed", bad("crane", "1.0123456789") and not bad("crane", "1.012345678"))
check("wren build identifiers unrestricted", not bad("wren", "1.0.0+001.x-y"))
check("crane digit run leading zeros allowed", not bad("crane", "007.0"))
print("PASS" if not FAILS else f"FAIL {len(FAILS)}")
sys.exit(1 if FAILS else 0)
