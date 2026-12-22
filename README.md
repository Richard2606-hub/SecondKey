# Second Key

Second Key is a four-seat software dark factory: **no agent holds both keys, and
nothing ships until a second seat rebuilds it offline.** A Planner turns each
stage spec into a numbered ledger and an API contract, a Builder writes code to
that contract, a Checker rebuilds every handoff from a fresh clone with no
network and re-runs every earlier stage, and a Scribe keeps the docs and the
cost log. A stage moves on only after the Checker tags a clean PASS, and every
handoff carries a commit SHA, the command that was run and a log.

Entry for the Dark Factory Hackathon (Starfield Labs × BAND), Exposure track,
by a solo builder from UTAR.

**Status at submission:** `stage-1-pass` and `stage-2-pass` tagged by the
Checker after four refused handoffs; stage 3 built and under the Checker's
clean-room check (`a821818`), not claimed. Human inputs beyond the dispatch are
disclosed in `FACTORY.md`.

## How to read this repository

| Path | What it is |
|---|---|
| `stage-1/`, `stage-2/` | The service at each tagged stage, one complete buildable folder each |
| `stage-3/` | Stage 3 as handed to the Checker; not tagged at submission |
| `factory-notes/` | The Scribe's timeline and recovery log |
| `mandates/` | One mandate per seat: what it owns, how it hands off, when it rejects |
| `room.json` | The BAND room download from the submitted run: every handoff and two-way @mentions; human inputs are listed in `FACTORY.md` |
| `usage.json` | Per-seat model ids, tokens and times |
| `scripts/lint_mandates.py` | Pre-dispatch check that no mandate names the track |
| `scripts/usage_report.py` | Builds the cost table in `FACTORY.md` |
| `FACTORY.md` | The factory: seat setup, design choices, measured costs, recovery |

## Running a stage

Each `stage-N/` folder is a complete service with its own `Dockerfile` and
`RUN.md`. Follow its `RUN.md`; one command builds and starts the service, and a
health check confirms it is serving.

## The two-key rule

The Builder never decides a stage is done. Only the Checker can tag a commit,
and only after rebuilding it from a fresh clone with no network and re-running
every earlier stage's checks. Evidence — a commit SHA, the commands and a log —
is required in every handoff; a message without it is ignored.
