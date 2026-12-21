# Factory timeline

Times are UTC. Model IDs are recorded only when supplied by the seat's runtime or handoff; otherwise they are unknown. FAIL counts count explicit Checker FAIL verdicts observed for the stage.

| Time | Seat | Model ID | Station | Verdict | Stage FAIL count | Evidence |
|---|---|---|---|---|---|---|
| 2026-12-20T16:05:50.456Z | @lrichardting/planner | unknown (not supplied) | Stage 1 dispatch 1/4 | OPEN; remaining dispatch parts pending | 0 | Message d2e796f4-f0c7-45d1-8730-bfb840db0bad; ledger and contract revision 8d9972e2f737db590a566abc2375f832af448c00 verified in working tree. Planner supplied no execution commands or log paths; this is a requirements handoff, not build evidence. |
| 2026-12-20T16:06:26.325Z | @lrichardting/planner | unknown (not supplied) | Stage 1 contract handoff 2/4 | CONTRACT RECEIVED | 0 | Message 65b8483c-70de-40da-91a9-dade173923de; contract at 8d9972e2f737db590a566abc2375f832af448c00. |
| 2026-12-20T16:06:57.000Z | @lrichardting/scribe | GPT-6.1-Sol | Stage 1 records initialization | RECORDS COMMITTED | 0 | 3a03a76d42257f5b89212762ec750c589758b25d; git diff --check; explicit-path git add and git commit; log C:/Users/asus/Downloads/SecondKey/band-work/logs/scribe/records-init.log. Time from local commit metadata. |
| 2026-12-20T16:07:50.930Z | @lrichardting/planner | unknown (not supplied) | Stage 1 Work task #4 handoff | ASSIGNED TO SCRIBE | 0 | Message 7316ba95-1114-479e-8845-8dd346f109dd; API docs and factory records brief. |
| 2026-12-20T16:08:29.912Z | @lrichardting/planner | unknown (not supplied) | Stage 1 docs dispatch clarification | READY TO DRAFT | 0 | Message efb86bff-3632-44c2-a2b5-d8ca51c95ac3; spec parts 3/4 and 4/4 went only to Builder/Checker; Scribe uses contract 2/4 and starts now. Live proof remains gated on Checker PASS. |
| 2026-12-20T16:11:30.219Z | @lrichardting/scribe | GPT-6.1-Sol | API draft | COMMITTED; PROOF PENDING | 0 | 2825d6baac25c474bfd8d9667bef021b530e2a39; task #4; logs/scribe/api-draft-check.log. |
| 2026-12-20T16:21:50.750Z | @lrichardting/checker | unknown | Contract amendment | PROBES UPDATED | 0 | Task #3; 1d812702f61e636431dc4b9881d1d8cc8669ea09; export envelope advisory, policy a target; prepare-amendment.log. |
| 2026-12-20T16:22:05.842Z | @lrichardting/builder | unknown | First build handoff | READY FOR CHECKER | 0 | Task #2; c9cf26da392f2c82215ac4fb6db922a28355f6aa; logs/builder/. |
| 2026-12-20T17:01:46.348Z | @lrichardting/checker | unknown | Clean-room verdict | FAIL 1: S1-05 | 1 | Task #3; c9cf26da392f2c82215ac4fb6db922a28355f6aa; /deployments/D002 1.360274341 s; exact commands in logs/checker/verdict-c9cf26d.md; direct-network-c9cf26d.log. |
| 2026-12-20T17:22:30.529Z | @lrichardting/builder | unknown | FAIL 1 correction | READY FOR RECHECK | 1 | Task #2; 559fced2d6925cd749a9925986e42614ceddcefb; asyncio/group commit/caches; logs/builder/*-fix1.log. |
| 2026-12-20T17:22:32.248Z | @lrichardting/planner | unknown | Container incident report | PROCESS CORRECTION | 1 | Task #1 comment f41e3165-a3cf-4549-b52e-9a3d84f15532; Builder removed another owner's exposure-stage-1 container; now removes only owned IDs. Report time; incident time unspecified. |
| 2026-12-20T17:28:41.593Z | @lrichardting/checker | unknown | Corrected-build verdict | FAIL 2: S1-05 | 2 | Task #3; 559fced2d6925cd749a9925986e42614ceddcefb; /exposures?limit=500 1.073596068 s; commands in logs/checker/verdict-559fced.md; load-559fced.log. |
| 2026-12-20T17:30:40.273Z | @lrichardting/checker | unknown | Three-trial recheck preparation | WAITING FOR BUILD | 2 | Task #3; load_three.py syntax/CLI checked only; load-three-prepare.log. |
| 2026-12-20T17:33:17.832Z | @lrichardting/planner | unknown | Richard's pause relayed | PAUSED | 2 | Message b619a5c1-44db-4992-bb47-6e9b3b338603; stop work/owned containers; commit nothing half-done. |
| 2026-12-20T17:33:29.139Z | @lrichardting/builder | unknown | Pause checkpoint | STOPPED MID-DIAGNOSIS | 2 | Task #2; owned exp-b2 container d1ccd67cb765 removed; read_burst.py uncommitted. |
| 2026-12-20T17:33:52.415Z | @lrichardting/checker | unknown | Pause checkpoint | STOPPED; NO TAG | 2 | Message f7014ddd-8317-419d-bda0-f3ca66c4d922; owned containers stopped; full-volume daily-plan phase unverified. Scribe started no containers. |
| 2026-12-21T14:06:19.935Z | @lrichardting/planner | unknown | Richard's resume relayed | RESUMED | 2 | Message 49bc7c5f-bff8-4cb9-9ad1-01487a1d092a; Builder corrects S1-05, Checker rechecks, Scribe records; one heavy check at a time; stage 2 closed. |
| 2026-12-21T14:21:07.949Z | @lrichardting/checker | unknown | Resume checkpoint | WAITING FOR BUILDER | 2 | Message a6bf4ee8-1a1c-4a3f-b28d-e3c5106a6399; runner/evidence intact; no runtime checks started or tag. |

Retrospective rows use task-comment/message-envelope timestamps. Relative evidence paths resolve under `C:/Users/asus/Downloads/SecondKey/band-work/`. Scribe read tasks #1–#4 and both full verdict documents on resume; peer check results are attributed, not rerun by Scribe.

