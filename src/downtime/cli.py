"""The ``downtime`` command."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

import httpx

from .ai import reader_from_environment
from .analysis import build_report
from .causes import CauseReader, RuleReader
from .config import ConfigError, load_plant
from .evaluation import evaluation_text
from .loading import DataError, load_readings, load_stops
from .report import to_html, to_text
from .synthetic import make_world, write_world
from .teams import TeamsError, payload, post


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="downtime",
        description="Turns a downtime log and sensor readings into a shift summary.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    report = commands.add_parser("report", help="write the summary of one shift")
    report.add_argument("folder", type=Path, help="holds plant.toml, stops.csv and sensors.csv")
    report.add_argument(
        "--at",
        type=datetime.fromisoformat,
        help="any time in the shift, such as 2026-06-08T10:00 (default: the last finished shift)",
    )
    report.add_argument("--html", type=Path, help="also write the summary as a web page")
    report.add_argument("--ai", action="store_true", help="let an AI model read the notes")
    report.add_argument("--teams", action="store_true", help="post the summary to Teams")
    report.add_argument("--dry-run", action="store_true", help="print the Teams message instead")
    commands.add_parser("evaluate", help="score the tool on held-out made-up data")
    sample = commands.add_parser("sample", help="write a made-up plant to a folder")
    sample.add_argument("folder", type=Path)
    sample.add_argument("--seed", type=int, default=7)
    return parser


def _report(args: argparse.Namespace) -> None:
    folder: Path = args.folder
    plant = load_plant(folder / "plant.toml")
    stops = load_stops(folder / "stops.csv", plant.machines)
    sensors = folder / "sensors.csv"
    readings = load_readings(sensors, plant.machines) if sensors.exists() else []
    seen = [s.end or s.start for s in stops] + [r.times[-1] for r in readings]
    if not seen:
        raise DataError(f"{folder} has no stops and no readings")
    shift = plant.shift_at(args.at) if args.at else plant.last_finished_shift(max(seen))
    reader: CauseReader = (
        reader_from_environment(plant.vocabulary) if args.ai else RuleReader(plant.vocabulary)
    )
    report = build_report(plant, shift, stops, readings, reader, as_of=max(seen))
    print(to_text(report), end="")
    if args.html:
        args.html.parent.mkdir(parents=True, exist_ok=True)
        args.html.write_text(to_html(report), encoding="utf-8")
    if args.dry_run:
        print(json.dumps(payload(report), indent=2, ensure_ascii=False))
    elif args.teams:
        url = os.environ.get("DOWNTIME_TEAMS_WEBHOOK", "")
        if not url:
            raise TeamsError("Set DOWNTIME_TEAMS_WEBHOOK to post to Teams")
        with httpx.Client(timeout=30) as client:
            post(report, url, client)
        print("Posted to Teams.")


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "report":
            _report(args)
        elif args.command == "evaluate":
            print(evaluation_text(), end="")
        else:
            write_world(make_world(args.seed), args.folder)
            print(f"Wrote a made-up plant to {args.folder}")
    except (ConfigError, DataError, TeamsError, RuntimeError, ValueError) as error:
        print(f"downtime: {error}", file=sys.stderr)
        return 1
    return 0
