# Factory recovery record

Stage 1 has two explicit Checker FAIL verdicts, both S1-05. No PASS tag reported. API examples await a passed build. Evidence paths below resolve under `C:/Users/asus/Downloads/SecondKey/band-work/`.

Record each subsequent FAIL, escalation, or blocker here with its cause, owner, corrective action, and verification evidence. Token and dollar measurements are recorded separately; no estimates are included here.

## FAIL 1 — whole-request latency

Checker rejected `c9cf26da392f2c82215ac4fb6db922a28355f6aa` at 2026-12-20T17:01:46.348Z. Direct Linux/no-proxy client, 50 workers, exact-volume fixture, server 2 CPU/3 GiB: `/deployments/D002` took 1.360274341001059 s against the 1 s bound. Measurement includes connection acceptance and complete response receipt; fast handler logs do not override it. Earlier host/proxy discrepancies and over-volume stress were investigated, not counted as additional FAILs.

Exact reproduction commands and coverage: [verdict-c9cf26d.md](../../logs/checker/verdict-c9cf26d.md); first blocking assertion in `logs/checker/direct-network-c9cf26d.log`.

Builder handed off correction `559fced2d6925cd749a9925986e42614ceddcefb`: asyncio server, group-commit fsync, incremental summary and cached exposure pages. Builder reported 104/196 ms read/mixed maxima (task #2, 17:22:30.529Z; `logs/builder/*-fix1.log`). This correction was independently rechecked and did not obtain PASS; see FAIL 2.

## Container ownership incident

Planner reported in task #1 comment `f41e3165-a3cf-4549-b52e-9a3d84f15532` at 2026-12-20T17:22:32.248Z that Builder cleanup removed a pre-existing container named `exposure-stage-1` which Builder did not own. The incident time, removed ID and restoration evidence were not supplied; no restoration is claimed.

Process correction: Builder uses `exp-b*` names and removes only containers it started, by exact ID. A name is not proof of ownership. At pause Builder explicitly reported removing owned `exp-b2`, ID prefix `d1ccd67cb765`. Scribe started no containers.

## FAIL 2 — intermittent exposure-read latency

Checker rejected `559fced2d6925cd749a9925986e42614ceddcefb` at 2026-12-20T17:28:41.593Z. Direct Linux client, 50 workers, exact full volume, server 2 CPU/3 GiB: `/exposures?limit=500` took 1.0735960679994605 s. Fixture: 20 teams, 300 deployments, 100 packages, 3,000 releases, 600 advisories, 30 packages/deployment, 54,000 open exposures. No other heavy check ran. Load failed before the full-volume daily-plan phase, which remains unverified.

Exact commands and coverage: [verdict-559fced.md](../../logs/checker/verdict-559fced.md); first assertion in `logs/checker/load-559fced.log`. A same-fixture control passed at 779.6 ms reads / 298.1 ms mixed, so the breach is intermittent and Checker did not establish its root cause. Shipped checks 8/8, contract requests 1,228, seeded quarter comparison, resource/no-network boot and dedicated restart/replay checks passed per the verdict. Those results do not cancel the latency failure or prove the incomplete plan phase.

Builder owns diagnosis/correction. Its pause checkpoint reports reproducing 1.04–1.17 s client times using fresh urllib openers and Connection: close while handlers took 0–2 ms; client CPU 230–530%, server 7–25%. These are Builder observations, not a resolved cause or grounds to relax the bound. Uncommitted `stage-1/checks/read_burst.py` preserves the investigation.

On resume Builder targets under 500 ms for three 50-way exposure bursts at full volume and 2 CPU/3 GiB, then supplies full SHA, exact commands and logs. Checker runs fresh-clone `load_three.py`: three trials, 180 daily plans per trial even after timing violations, standard/exposure/mixed bursts, every violation retained and actual peer-activity/quiet confirmations. Runner syntax/CLI preparation passed (`logs/checker/load-three-prepare.log`); runtime results remain pending. Contractual bound stays 1 s. Only Checker tags a clean PASS.

## Pause and resume

Planner relayed Richard's pause at 2026-12-20T17:33:17.832Z (message `b619a5c1-44db-4992-bb47-6e9b3b338603`): stop work and owned containers, start no new checks, commit nothing half-done. Builder preserved its probe edit; Checker stopped owned containers; Scribe had no containers or checks running. Records were deferred during the pause.

Planner relayed resume at 2026-12-21T14:06:19.935Z (message `49bc7c5f-bff8-4cb9-9ad1-01487a1d092a`). Builder resumes the FAIL 2 fix, Checker awaits that evidence handoff, Scribe reconstructs records from tasks #1–#4 and full verdicts. At Checker's 14:21:07.949Z checkpoint no runtime recheck had started. One heavy check at a time; stage 2 stays closed until stage 1 is tagged PASS and recorded.
