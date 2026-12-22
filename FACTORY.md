# FACTORY.md — Second Key

## Seats and setup

Four seats in one BAND Desktop room (SecondKey 5), one coding-agent CLI per
seat, on two model families so the seat that judges never shares the builder's
blind spots:

- @planner and @builder: Claude Code, `claude-opus-5-5`, effort high.
- @checker: Codex, `GPT-6.1-Sol`, effort high.
- @scribe: Codex, `GPT-6.1-Sol`, effort medium.

| Seat | Mandate | Owns | Never |
|---|---|---|---|
| @planner | `mandates/planner.md` | The spec ledger, the API contract, opening and narrowing stages | Writes product code |
| @builder | `mandates/builder.md` | The code, the boot command, its own checks | Reads or runs the shipped tests |
| @checker | `mandates/checker.md` | The verdict, the tag, the clean-room rebuild | Changes the implementation |
| @scribe | `mandates/scribe.md` | The API docs, `factory-notes/timeline.md` and `recovery.md` | Writes product code |

To stand the factory up:

1. Install BAND Desktop; create the four seats with the mandates above.
2. Run `python scripts/lint_mandates.py mandates <vocabulary.json>` against the
   track's vocabulary — it must print clean.
3. Run the toy track in a fresh room, unchanged, and let the room show the loop
   (dispatch → build → handoff with evidence → clean-room check → verdict).
4. Open a fresh room and result repo for the submitted run and send the
   dispatch message. From there, hands off, apart from the human inputs listed
   below under "Human inputs".

## Design choices and the reasons

- **The two-key rule.** No seat accepts its own work; only the Checker can tag
  a commit, after a fresh-clone rebuild with no network. Same-family verifiers
  tend to agree with their builders, so the Checker is given a different
  mandate, a fresh clone and its own probe of every endpoint.
- **The contract is the product.** Field names, status codes and error shapes
  are written down by the Planner before code exists; the code, the docs and
  the checks all follow the one contract. Grading is literal, so drift is the
  cheapest way to lose points that discipline can prevent.
- **Evidence-only handoffs.** Every handoff carries a commit SHA, the commands
  and a log path; anything less is ignored. `room.json` reads as an audit
  trail.
- **Cumulative regression.** The Checker re-runs every earlier stage from the
  same clone before any tag; a stage 3 change that breaks stage 1 is a FAIL.
- **Generic mandates, linted.** The mandates name no endpoint, field or error
  code of the track; `lint_mandates.py` blocks them pre-dispatch, and the toy
  track proves the same mandates run elsewhere.

## What we tried that failed

Result at submission: **stage-1-pass** (tagged Mon 21 Dec 23:19 MYT) and
**stage-2-pass** (Tue 22 Dec 22:03 MYT). Stage 3 (ledger S3-01…S3-22) was built
and handed to the Checker at `a821818` (Wed 00:18) and was still under its
clean-room check when the window closed, so it is not claimed. Stage 4 was not
reached.

Every tag came after refusals. The Checker sent back four handoffs:

- **Stage 1, FAIL 1** (after `c9cf26d`): S1-05 latency under 50 concurrent
  requests. Fixed in `559fced`.
- **Stage 1, FAIL 2** (`559fced`): one request took 1.0736 s against a 1 s
  bound while the shipped tests were 8/8 green and 1,228 contract probes
  passed (`logs/checker/verdict-559fced.md`).
- **Stage 1, FAIL 3**: deadline misses in two of three full-volume trials.
  Per the three-FAIL rule the Planner narrowed S1-05 into S1-05a (plans) and
  S1-05b (export) (`35a5e7f`); the Builder fixed both (`ec13eb6`) and the
  Checker tagged stage 1.
- **Stage 2, FAIL 1**: the full-volume import missed its deadline. Fixed in
  `ca10c02` without relaxing any limit; tagged after three fresh trials.

The shipped tests passed on the stage 1 handoffs that the Checker refused; the
refusals came from its own contract probes and repeated full-volume trials.
Details: `factory-notes/timeline.md` and `factory-notes/recovery.md`.

## Human inputs

The dispatch was meant to be the only human input. These other human actions
happened in the room and are disclosed here; none of them wrote code, changed a
spec, a ledger row or a verdict:

- Mon 21 Dec ~00:27: approved a PowerShell permission prompt from a seat.
- Mon 01:31: "Stop guys, will continue later @Planner" (sent twice), pausing
  the run when the Claude usage limit was reached.
- Mon ~22:06 and Tue afternoon: resume messages to @Planner after the usage
  limit reset. Seats stopped by a usage-limit error do not resume without an
  @mention.
- Tue: Richard temporarily reassigned coverage between seats while one seat
  was out of quota, then restored the normal roles (recorded in
  `factory-notes/recovery.md`).
- Tue 23:50: "@Planner @Builder still building?" (a status ping).
- Wed 23 Dec 00:26: approved a Checker PowerShell command for a stage 3 trial.

## Cost

Per-seat, per-stage, from `usage.json` (run `python scripts/usage_report.py
usage.json --markdown`):

All seats ran on flat subscriptions, so the BAND room shows $0.00; per-seat
token counts come from `python -m harness usage` (`usage.json`).

The binding constraint was the Claude allowance: Planner and Builder, both on
Opus, used it up in about 90 minutes of stage 1 work, so the run advanced one
usage window at a time (Mon 00:04–01:30, Mon 22:06–23:21, Tue 18:02 onward).
Codex, running Checker and Scribe, never ran out. Next time: Planner on a
cheaper model, Opus for the Builder only.

## Recovery

- Three FAILs at one station: the Checker escalates to @planner, who re-reads
  the spec and narrows the task in two.
- Quota pause: the Scribe records the pause in `factory-notes/recovery.md`;
  the run resumes when the limit resets (see "Human inputs").
- The run freezes at a fixed time; only tagged stages are submitted.

## How the factory catches bad work

The Builder's word is never evidence. A handoff must carry the SHA, commands
and logs; the Checker clones that SHA into an empty folder, builds with no
network, follows the `RUN.md` exactly, runs the shipped checks, re-runs every
earlier stage, and probes every endpoint against the contract before a PASS
and its tag. A failed boot is a FAIL whatever the tests say.
