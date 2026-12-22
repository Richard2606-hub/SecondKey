"""S3-22: edited stage-3 documents with a recomputed checksum (scans and closed
exposures that break the rules) are refused: the fast reading declines them and
the JSON reading answers 422. Usage: python checks/import_mutations.py <export.json>
(a stage-3 export with history, e.g. one saved from asof_burst.py's server)."""
import sys, os, json
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
import core
raw = open(sys.argv[1], "rb").read()
doc = json.loads(raw)
def enc(d):
    st = core.canon(d["state"]).encode()
    return core.State._doc_bytes(st, d["checksum"])
assert enc(doc) == raw, "encoding does not reproduce the document"

def build(mut):
    d = json.loads(raw)
    mut(d["state"])
    d["checksum"] = core.checksum_of(d["state"])
    return d

def refused(d):
    out = []
    b = enc(d)
    for reader in ("fast", "json"):
        try:
            st = core.State.from_export_bytes(b) if reader == "fast" else core.State.from_doc(d)
            if st is None and reader == "fast":
                out.append("declined"); continue
            out.append("ACCEPTED")
        except core.ApiError as e:
            out.append(str(e.status))
    return out

def last_scan(s, did):
    return max(i for i, sc in enumerate(s["scans"]) if sc["deployment_id"] == did)

cases = {
  "identity (control)": lambda s: None,
  "scan entry duplicated": lambda s: s["scans"][5]["packages"].append(dict(s["scans"][5]["packages"][0])),
  "scan entry extra field": lambda s: s["scans"][5]["packages"][0].__setitem__("x", 1),
  "scan entry missing field": lambda s: s["scans"][5]["packages"][0].pop("version"),
  "scan entry unreleased version": lambda s: s["scans"][5]["packages"][0].__setitem__("version", "9.9.9"),
  "scan entry version int": lambda s: s["scans"][5]["packages"][0].__setitem__("version", 1),
  "scan entry version list": lambda s: s["scans"][5]["packages"][0].__setitem__("version", ["1.0.0"]),
  "scan entry not object": lambda s: s["scans"][5]["packages"].__setitem__(0, "p"),
  "scan packages not list": lambda s: s["scans"][5].__setitem__("packages", {}),
  "last scan differs from deployment": lambda s: s["scans"][last_scan(s, "D002")]["packages"].pop(),
  "closed day negative": lambda s: s["exposures_closed"][3].__setitem__("closed_day", -1),
  "closed day float": lambda s: s["exposures_closed"][3].__setitem__("fix_by", 1.5),
  "closed day bool": lambda s: s["exposures_closed"][3].__setitem__("opened_day", True),
  "closed unknown deployment": lambda s: s["exposures_closed"][3].__setitem__("deployment_id", "D999"),
}
bad = 0
for name, mut in cases.items():
    r = refused(build(mut))
    ok = (r == ["ACCEPTED", "ACCEPTED"]) if name.startswith("identity") else ("ACCEPTED" not in r and "422" in r)
    bad += not ok
    print("ok  " if ok else "FAIL", name, r)
print("PASS" if not bad else f"FAIL {bad}")
