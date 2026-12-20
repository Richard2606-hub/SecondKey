# Factory timeline

Times are UTC. Model IDs are recorded only when supplied by the seat's runtime or handoff; otherwise they are unknown. FAIL counts count explicit Checker FAIL verdicts observed for the stage.

| Time | Seat | Model ID | Station | Verdict | Stage FAIL count | Evidence |
|---|---|---|---|---|---|---|
| 2026-12-20T16:05:50.456Z | @lrichardting/planner | unknown (not supplied) | Stage 1 dispatch 1/4 | OPEN; remaining dispatch parts pending | 0 | Message d2e796f4-f0c7-45d1-8730-bfb840db0bad; ledger and contract revision 8d9972e2f737db590a566abc2375f832af448c00 verified in working tree. Planner supplied no execution commands or log paths; this is a requirements handoff, not build evidence. |
| 2026-12-20T16:06:26.325Z | @lrichardting/planner | unknown (not supplied) | Stage 1 contract handoff 2/4 | CONTRACT RECEIVED | 0 | Message 65b8483c-70de-40da-91a9-dade173923de; contract at 8d9972e2f737db590a566abc2375f832af448c00. |
| 2026-12-20T16:06:57.000Z | @lrichardting/scribe | GPT-6.1-Sol | Stage 1 records initialization | RECORDS COMMITTED | 0 | 3a03a76d42257f5b89212762ec750c589758b25d; git diff --check; explicit-path git add and git commit; log C:/Users/asus/Downloads/SecondKey/band-work/logs/scribe/records-init.log. Time from local commit metadata. |
| 2026-12-20T16:07:50.930Z | @lrichardting/planner | unknown (not supplied) | Stage 1 Work task #4 handoff | ASSIGNED TO SCRIBE | 0 | Message 7316ba95-1114-479e-8845-8dd346f109dd; API docs and factory records brief. |
| 2026-12-20T16:08:29.912Z | @lrichardting/planner | unknown (not supplied) | Stage 1 docs dispatch clarification | READY TO DRAFT | 0 | Message efb86bff-3632-44c2-a2b5-d8ca51c95ac3; spec parts 3/4 and 4/4 went only to Builder/Checker; Scribe uses contract 2/4 and starts now. Live proof remains gated on Checker PASS. |

