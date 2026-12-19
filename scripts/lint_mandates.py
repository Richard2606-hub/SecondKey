#!/usr/bin/env python3
"""Lint the factory's mandates for track-specific terms (gate 4, pre-dispatch).

A mandate describes a seat's role, not the track. This script re-implements the
identifier-shape scan the event harness applies, so a mandate that leaks a
term from a track's vocabulary.json is caught at setup instead of at judging.

Usage:
    python lint_mandates.py <mandates-dir> <vocabulary.json> [more.json ...]

Exits 1 with one line per hit; exits 0 silently when clean.
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

# Identifier shapes only, as the event harness defines them: an endpoint path,
# a snake_case identifier, a kebab-case test id. Prose and numbers are not
# evidence of overfitting.
SHAPES = (
    ("endpoint", re.compile(r"(?<![a-z0-9_])/[a-z][a-z0-9_]*(?:[/-][a-z0-9_{}]+)*")),
    ("identifier", re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")),
    ("test id", re.compile(r"\b[a-z][a-z0-9]*(?:-[a-z0-9]+)+\b")),
)


def terms_in(text: str):
    lowered = text.lower()
    for kind, pattern in SHAPES:
        for term in pattern.findall(lowered):
            yield kind, term


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    mandates_dir = pathlib.Path(argv[1])
    if not mandates_dir.is_dir():
        print(f"not a directory: {mandates_dir}", file=sys.stderr)
        return 2
    vocabulary: set[str] = set()
    for vocab_path in argv[2:]:
        vocabulary.update(json.loads(pathlib.Path(vocab_path).read_text()))

    findings: list[str] = []
    files = sorted(mandates_dir.glob("*.md"))
    if not files:
        print(f"no mandate files in {mandates_dir}", file=sys.stderr)
        return 1
    for mandate in files:
        for number, line in enumerate(
                mandate.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for kind, term in terms_in(line):
                if term in vocabulary:
                    findings.append(
                        f"{mandate.name}:{number}: {kind} `{term}` is track vocabulary")
    if findings:
        print(f"{len(findings)} track-specific term(s) in the mandates:")
        for finding in findings:
            print(f"  {finding}")
        return 1
    print(f"mandate lint: clean ({len(files)} files, {len(vocabulary)} banned terms)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
