# Factory recovery record

## Stage 3 — opening checkpoint

### Stage-3 FAIL 1 — dependency plan timing

Final evidence handoff received at 2026-12-22T16:36:44.383Z (message `f843c11c-1d37-472f-a833-ca7598996faa`). Full fixture, exact reproduction commands, logs, acceptance coverage and limitations are in `logs/checker/verdict-s3-a821818.md`, read by Scribe. First cited service line: POST /plans status201 ms11421 in `trial1-s3-a821818.service.jsonl`. The fixture has valid pair/cycle dependencies; server2CPU/3GiB, peers quiet, client CPU only2–3ms during each timeout. Checker confirms all owned containers stopped, heavy slot released, task#11 verdict recorded and no tag. Builder owns correction. This final handoff confirms the same FAIL1; it does not increment the failure count. Pending evidence/cleanup statements below describe the earlier trial-end checkpoint.

Checker announced FAIL1 on `a821818994bfd7142cc9c34fd2d4a48412ab12a0` at 2026-12-22T16:33:44.040Z (message `9cbfa5b9-4db0-4278-86bc-5e6348091b8a`). Trial1 completed eight plans with service times 5.7–11.4 seconds before a 12-second client timeout; fresh trials2/3 timed out on their first plan. POST /plans has a one-second limit. Largest-history exports and 50-process as_of bursts were not reached and remain unverified. The three attempts constitute one station FAIL, not one verdict per timeout. Peer quiet confirmations were honored, including no Scribe edits/checks/commits during the window.

Evidence read by Scribe: `logs/checker/service-trial1-s3-a821818.json` and `trial1-s3-a821818.log` through `trial3-s3-a821818.log`; timeouts are retained. Checker keeps the heavy slot for final evidence/cleanup; final verdict reproduction commands and cleanup confirmation are pending. Builder owns diagnosis and correction; no root cause or successful fix is claimed. Ordinary checks reported passing before timing include independent API/40 exhaustive fleets, four quarter baselines, 41-day history across restart/import, real Stage1/2 migration and dependency races. These do not establish full-volume plan or historical-read performance. Live API example proof still waits for clean stage3PASS. Earlier opening notes below are historical checkpoints.

Builder's copy prerequisite is now satisfied by `7c3f8ddb2c1586808023b7ecc56f40bdfd3844a5`; it intentionally excludes API.md. Scribe drafted stage-3/API.md at `bb3515f5ed013c3a1210b06b529ee9a1e202f4e0` from final stage-2 docs plus the written stage-3 contract. It covers requires/via, all three as_of reads, the api/worker/libz upgrade set and real legacy import-floor examples. Literal JSON bodies parse; service examples remain unproven until Checker PASS. The earlier absence/copy status below is the opening checkpoint.

Task #12 assigns Scribe the stage-3 API docs and records from contract `0231103ece72cfdbb75c1aad99f0bf7c9115a209`. No stage-3 FAIL observed. Requires, via, historical as_of reads, import floors and new plan constraints need documentation. Builder's plain-copy commit is a prerequisite to editing stage-3/API.md; it has not landed at this checkpoint. Live proof waits for Checker PASS. Earlier stage folders remain frozen. S3-01 uses final stage-2 docs/records baseline `c32a3d6d6e356cce44d238a41c00a83413f241eb`: `git diff c32a3d6 -- stage-1/ stage-2/` must be empty. Scribe verified that condition after Planner's opening clarification.

## Stage 2 — opening checkpoint

Stage 2 is PASS at ca10c02fc59676f08b1ff2b91e8e34b120ea1a35, verified annotated stage-2-pass target. Scribe proved all 19 documented requests and the dashboard walkthrough on 2026-12-22. Historical FAIL count remains one. Pending statuses below are historical checkpoints.

### Stage-2 FAIL 1 — full-volume import exceeds ten seconds

At 2026-12-22T10:59:27.043Z Checker announced the blocking result on `87850464d89f4e3ce59143e82f3e6cde80b7f9aa` (message `790afcb3-c2e1-4d67-95ae-59612bfe819c`). The initial trial logged a 27,527 ms service-side POST /_test/import. Fresh trial 2 imports took 21.07/22.06/20.30 s; fresh trial 3 took 24.46/20.78/24.08 s. Allowed import latency is ten seconds. All three completed 180 daily plans; plans, exports and read/write bursts stayed within their hard limits. Complete-repeat client CPU was reported as 23.4/22.8%; all peers explicitly confirmed quiet and Scribe honored the timed window.

Scribe read the initial/fresh trial logs and service import-detail summary under `logs/checker/`: `trial1-s2-8785046.log`, `trial2-fresh-s2-8785046.log`, `trial3-fresh-s2-8785046.log`, `import-detail-s2-8785046.json`. Initial and fresh2 logs retain timeout tracebacks; service evidence still records the over-limit import. Trial3's complete result lists all three import violations with 180 plans and client CPU 22.8024%. No violations are discarded; these repeats constitute one station FAIL verdict, not additional FAIL counts per trial.

Root cause and corrective implementation are pending; Builder owns the fix. Checker retains the heavy slot briefly for final evidence/audit and cleanup, and has not tagged stage 2. Ordinary checks were reported passing before timing: both harness stages, inherited/new API, independent mixed quarter, real stage-1 export migration and dashboard/browser checks with ten visually reviewed screenshots. Those do not cancel the import deadline failure. Final reproduction commands and verdict log will be linked when Checker hands them off; Scribe has not rerun performance probes or attempted implementation changes.

Acceptance baseline issue resolved by Planner in `30abeecf96e0a3f9e0d08baa931af78b99f28926`. Literal `git diff stage-1-pass -- stage-1/` includes the authorized final API proof wording from `dfca0badad767ea320bc08280b4a5450f6736850`, committed after the tag and before stage 2. S2-01 now requires `git diff dfca0ba -- stage-1/` empty at handoff and confirms the tag-to-final-stage-1 diff touches only API.md. Scribe verified both conditions after the amendment; frozen files remain untouched. Evidence: `logs/scribe/stage2-amendments.log` and original `stage2-baseline-diff.log`; no stage-2 FAIL counted.

Wren-order correction: Planner's amendment `c91d2c1dfec91687cb1a762ba20c1aed09b65147` corrects the original contract to the supplied spec: a numeric pre-release identifier is newer than an alphanumeric one. Scribe's initial draft inherited the original contract; the version table and full reference ladder now follow the amendment, including alpha.beta < alpha.1 and rc.1 < 1 < final. This is a contract/docs correction, not a Checker FAIL. Live version validation remains Checker's work.

## Stage 1 — final status

Stage 1 is PASS at `04652eab495facd74aef0b5adb678022abce5001`, verified target of annotated `stage-1-pass`. Scribe verified all 16 API example requests covering 15 endpoints against Checker's RUN container on 2026-12-21. Historical FAIL count is three, all S1-05. Evidence paths below resolve under `C:/Users/asus/Downloads/SecondKey/band-work/`. Earlier pending statuses below are historical checkpoints.

## Final recovery and example proof

Checker's final verdict at 2026-12-21T15:20:06.049Z (message `4e28922a-3ec5-46e3-ad8e-e82c4502fd2d`) is PASS. Scribe read `logs/checker/verdict-04652ea.md`: exact commands, complete ledger coverage, three timing trials with 180 plans each, nine cold exports <=135 ms, 80 total atomicity races, all 180 stored plan responses byte-identical after KILL, 55 in-flight replays, import/reference rejection, boot/no-network and logs/audits passed. Plan maxima were 162/115/140 ms. Only Checker issued the tag; Scribe confirmed `git rev-parse stage-1-pass^{}` equals the passed SHA. The final candidate supersedes ec13eb6 with an added test; Checker fresh-cloned/rebuilt 04652ea and confirmed product/Dockerfile/RUN.md unchanged.

Planner accepted PASS at 15:20:16.212Z and authorized final example proof. Scribe used the provided RUN container `3ec52399f1720d3193e7ddb345bc82660de8c8ba88cb3e6a4c2f0fd2cdea798b` at localhost:8080, verified running with image ID `sha256:ed4033bd5faacd84717d14e83f00ac6bdc737007aa5c05c567cd346a2afb5def`, matching exposure-stage-1. Command: `python C:/Users/asus/Downloads/SecondKey/band-work/logs/scribe/prove_api.py`. The script extracts the actual curl example arguments from API.md and runs them sequentially with curl.exe, capturing status separately and comparing literal expected JSON, the two referenced responses and empty 204 bodies. The service-produced export was saved outside the result repo and accepted by import. All 16 requests passed; no example or contract defect found. Evidence: `logs/scribe/api-proof-04652ea.log`; script `logs/scribe/prove_api.py`. No product code changed; no new containers started or other owner's container stopped. API.md and stage-1 records are finalized.

## Latest recovery checkpoint — timing trials passed, stage verdict pending

At 2026-12-21T15:16:58.205Z Checker reported all three timed trials PASS on `04652eab495facd74aef0b5adb678022abce5001`, 180 plans each, plan maxima 162/115/140 ms and worst uncached export 135 ms. It also reported 60 atomicity races PASS with exact replay bytes. Explicit peer quiet confirmations were honored; Scribe did no work or commits during the trials. Source: message `6d88c227-b5cb-497f-8bb5-770e1069e580`. Results here are attributed to that message; full final commands/log evidence is still pending.

This follows the ec13eb6 handoff and an updated-candidate recheck covering plan/scan atomicity and new export references. The preceding start message reported harness 8/8, behavior 1,228, quarter, 20 linearization races, raw plan replay after import/KILL, edited-reference rejection and boot/no-network PASS. These are component results, not a stage PASS. Checker retains the heavy slot for replay of all 180 plans across KILL, other durability checks and log/ledger audit. API examples remain gated on a passed build. Historical entries below describe the status at each earlier checkpoint.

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

## FAIL 3 — plan/export deadlines; station narrowed

Checker announced FAIL 3 at 2026-12-21T14:42:24.090Z (message `7179c0b4-8e97-4bfb-9a9c-756d262739e8`) on fresh-cloned `e622d96a3295de03a36b2044874a98bd88abcb76`. Measurement follows amendment `185150e3126accd5bfbf38e928534505d286902e`: client-side wall time without client bottleneck, connection/opener setup before timing or one process per in-flight request, client CPU and service logged milliseconds reported alongside. The one-second bound is unchanged. Checker used 50 independent processes with preconnected sockets and a 2 CPU/3 GiB server. Planner, Builder and Scribe explicitly confirmed quiet; Checker observed no other seat activity.

Scribe read all three trial result logs (no probes rerun):

| Trial | Plans completed | Largest plan time | Blocking violations | Client CPU | Result |
|---|---|---|---|---|---|
| 1 | 180 | 1.119280103 s | POST /plans: 1.011646417, 1.119280103, 1.062271287 s | 8.4126% | FAIL |
| 2 | 180 | 0.714559184 s | GET /_test/export: 1.364275169 s | 12.3699% | FAIL |
| 3 | 180 | 0.468707790 s | None | 11.3367% | PASS |

Evidence: `logs/checker/trial1-e622d96.log`, `trial2-e622d96.log`, `trial3-e622d96.log`. Read bursts were all below 187 ms; mixed-write maxima were 604.7/260.1/152.4 ms. Import maxima above one second in trials 1/2 stayed below its allowed ten seconds. There are three station FAIL verdicts total, not one new station verdict per failing trial. Earlier full-volume plan-phase uncertainty is now resolved for this candidate: all three trials completed the phase, exposing deadline violations. This does not make the stage PASS.

Planner narrowed the station at 2026-12-21T14:42:59.366Z (message `446f9ce3-8fcf-4e49-a78b-fa36ff398f4f`, commit prefix `35a5e7f`): S1-05a requires all 180 full-volume POST /plans requests with slots 1000, including those in bursts, below one second; S1-05b requires full-volume GET /_test/export below one second. Builder targets below 400 ms on both; root cause/fix remains pending. Read/write burst results passed in every trial. Checker retains the heavy-check slot for durability/log completion until its explicit release. Next handoff requires three-trial recheck of both narrowed deadlines and any other behavior the revision touches. Final verdict evidence and PASS tag remain pending.

## Stage-2 final PASS and import recovery

Checker tagged ca10c02 PASS at 2026-12-22T14:04:07.050Z; Planner accepted at14:04:16.315Z. Scribe read logs/checker/verdict-s2-ca10c02.md with complete commands and qualifications. The fix added an exact-byte export reading with validated JSON fallback, retained legacy conversion, reduced repeated version/upgrade reconstruction and wrote large import snapshots in a thread before atomic replacement. No deadline was relaxed. Three fresh 2CPU/3GiB trials completed180plans each: exact imports0.86–1.41s,JSON-layout4.68–4.91s; allplan/export/burst limits passed. Evidence also covers540stored-plan comparisons,60atomicity races,immediate large-import KILL,atomic malformed-document rejection,149in-flight replays and full realStage1 migration with184identical legacy responses. Both harness stages,API,quarter,fuzz,logs andledger audit passed.

A legacy-migration probe initially reused an imported idempotency namespace and correctly got409; Checker corrected its keys and reran successfully. This was a probe issue, not another station FAIL. Richard temporarily reassigned coverage and later restored normal roles; stage3 remained gated on independentPASS and final records. Scribe honored all declared quiet trial windows.

Scribe independently verified the stage-2-pass target, inspected supplied RUN container878cc31557e8d7098501d7e548a1a2d5908d579a25bde3fccb7ba220b3e9dbc4, and ran `python C:/Users/asus/Downloads/SecondKey/band-work/logs/scribe/prove_api_stage2.py` plus `python C:/Users/asus/Downloads/SecondKey/band-work/logs/scribe/prove_dashboard_stage2.py`. All19actual documented curl requests passed status/JSON/reference/empty204 checks, export/import, yanks/freezes and HTML response. Browser proof matched text input, day0/risk3750/exploited row, plain/heron filtering,empty list,preserved refresh token/filter and non-ops error hiding data. Logs: logs/scribe/api-proof-ca10c02.log and dashboard-proof-ca10c02.log, scripts alongside. No example failed or contract defect found; advisory response ecosystem is now explicitly required in docs, consistent with contract. No product or frozenStage1 changes, new containers or ownership changes. API/docs records finalized.
