# FACTORY.md — Second Key

> Fill the bracketed numbers from the real run before submission; the
> structure and the setup steps are final.

## Seats and setup

Four seats in one BAND Desktop room, one coding-agent CLI per seat. All seats
run Claude Code on `claude-sonnet-4-5` (adjust to the model you actually ran;
see "Cost" below).

| Seat | Mandate | Owns | Never |
|---|---|---|---|
| @planner | `mandates/planner.md` | The spec ledger, the API contract, opening and narrowing stages | Writes product code |
| @builder | `mandates/builder.md` | The code, the boot command, its own checks | Reads or runs the shipped tests |
| @checker | `mandates/checker.md` | The verdict, the tag, the clean-room rebuild | Changes the implementation |
| @scribe | `mandates/scribe.md` | The API docs, `usage.json` | Writes product code |

To stand the factory up:

1. Install BAND Desktop; create the four seats with the mandates above.
2. Run `python scripts/lint_mandates.py mandates <vocabulary.json>` against the
   track's vocabulary — it must print clean.
3. Run the toy track in a fresh room, unchanged, and let the room show the loop
   (dispatch → build → handoff with evidence → clean-room check → verdict).
4. Open a fresh room and result repo for the submitted run and send the
   dispatch message. From there, hands off: no human message until the
   coordinator's final report.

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

> Fill from the real run: FAILs the Checker caught, escalations to @planner,
> quota pauses. Nothing here is a cost: each FAIL the room shows is evidence
> the checking worked.

## Cost

Per-seat, per-stage, from `usage.json` (run `python scripts/usage_report.py
usage.json --markdown`):

> Paste the table after the run.

Tokens, dollars and wall-clock time are reported as measured. Seats on a flat
subscription report token counts and the list-price equivalent, and say so.

## Recovery

- Three FAILs at one station: the Checker escalates to @planner, who re-reads
  the spec and narrows the task in two.
- Quota pause: the pause is recorded in `usage.json`; the run resumes when the
  limit resets and the lost time is reported.
- The run freezes at a fixed time; only tagged stages are submitted.

## How the factory catches bad work

The Builder's word is never evidence. A handoff must carry the SHA, commands
and logs; the Checker clones that SHA into an empty folder, builds with no
network, follows the `RUN.md` exactly, runs the shipped checks, re-runs every
earlier stage, and probes every endpoint against the contract before a PASS
and its tag. A failed boot is a FAIL whatever the tests say.
