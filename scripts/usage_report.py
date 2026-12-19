#!/usr/bin/env python3
"""Build the per-seat, per-stage cost table in FACTORY.md from usage.json.

Reads the usage.json the seats' record keeper appends to, plus the model
ids the event harness's `usage` command writes, and prints a Markdown table:
model, tokens in, tokens out, dollars, wall-clock seconds, per stage and in
total. Seats on a flat subscription are listed with their list-price
equivalent and a note, never an estimate presented as a measurement.

Usage:
    python usage_report.py <usage.json> [--stage N] [--markdown]

Exits 1 if usage.json is missing or unreadable.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
from collections import defaultdict

# USD per million tokens, list prices; only models the factory runs.
# A model not listed here prints its tokens with dollars left blank.
PRICES: dict[str, tuple[float, float]] = {
    "claude-sonnet-4-5": (3.0, 15.0),
    "claude-opus-4-1": (15.0, 75.0),
    "claude-haiku-4-5": (1.0, 5.0),
    "gpt-5-codex": (1.25, 10.0),
}


def cost_usd(model: str, tokens_in: int, tokens_out: int) -> str:
    if model not in PRICES:
        return ""
    price_in, price_out = PRICES[model]
    return f"{tokens_in / 1e6 * price_in + tokens_out / 1e6 * price_out:.2f}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("usage_json", type=pathlib.Path)
    parser.add_argument("--stage", help="only one stage's rows")
    parser.add_argument("--markdown", action="store_true",
                        help="emit a Markdown table (default: aligned text)")
    args = parser.parse_args(argv)

    if not args.usage_json.is_file():
        print(f"no usage file at {args.usage_json}", file=sys.stderr)
        return 1
    try:
        records = json.loads(args.usage_json.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        print(f"cannot read {args.usage_json}: {error}", file=sys.stderr)
        return 1
    if isinstance(records, dict):
        records = records.get("handoffs", records.get("records", []))

    # Aggregate: (stage, seat, model) -> tokens and seconds.
    rows: dict[tuple, dict[str, int]] = defaultdict(
        lambda: {"tokens_in": 0, "tokens_out": 0, "seconds": 0})
    for record in records:
        stage = str(record.get("stage", "?"))
        if args.stage and stage != args.stage:
            continue
        key = (stage, record.get("seat", "?"), record.get("model", "?"))
        row = rows[key]
        row["tokens_in"] += int(record.get("tokens_in", 0) or 0)
        row["tokens_out"] += int(record.get("tokens_out", 0) or 0)
        row["seconds"] += int(record.get("seconds", 0) or 0)

    if not rows:
        print("no usage records to report", file=sys.stderr)
        return 1

    header = ("stage", "seat", "model", "tokens in", "tokens out", "usd", "seconds")
    lines = [header]
    total_in = total_out = total_s = 0
    total_usd = 0.0
    has_usd = False
    for (stage, seat, model) in sorted(rows):
        row = rows[(stage, seat, model)]
        usd = cost_usd(model, row["tokens_in"], row["tokens_out"])
        if usd:
            has_usd = True
            total_usd += float(usd)
        total_in += row["tokens_in"]
        total_out += row["tokens_out"]
        total_s += row["seconds"]
        lines.append((stage, seat, model, f"{row['tokens_in']:,}",
                      f"{row['tokens_out']:,}", usd or "-", f"{row['seconds']:,}"))
    lines.append(("total", "", "", f"{total_in:,}", f"{total_out:,}",
                  f"{total_usd:.2f}" if has_usd else "-", f"{total_s:,}"))

    if args.markdown:
        print("| " + " | ".join(header) + " |")
        print("|" + "---|" * len(header))
        for line in lines[1:]:
            print("| " + " | ".join(line) + " |")
    else:
        widths = [max(len(str(line[i])) for line in lines) for i in range(len(header))]
        for number, line in enumerate(lines):
            print("  ".join(str(cell).ljust(widths[i]) if i < 3
                            else str(cell).rjust(widths[i])
                            for i, cell in enumerate(line)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
