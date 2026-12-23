"""Reads the two CSV exports and says exactly which row is wrong when one is."""

from __future__ import annotations

import csv
import math
from collections import defaultdict
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from .models import Series, Stop


class DataError(ValueError):
    pass


def _rows(path: Path, columns: set[str]) -> Iterator[tuple[int, dict[str, str]]]:
    try:
        handle = path.open(encoding="utf-8-sig", newline="")
    except FileNotFoundError:
        raise DataError(f"{path} does not exist") from None
    with handle:
        reader = csv.DictReader(handle)
        missing = columns - set(reader.fieldnames or ())
        if missing:
            raise DataError(f"{path.name}: missing column(s) {', '.join(sorted(missing))}")
        for row in reader:
            yield reader.line_num, {k: (v or "").strip() for k, v in row.items() if k}


def _moment(text: str, where: str) -> datetime:
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise DataError(f"{where}: '{text}' is not a date and time") from None
    if moment.tzinfo is not None:
        raise DataError(f"{where}: use plant local time with no UTC offset, not '{text}'")
    return moment


def load_stops(path: Path, machines: tuple[str, ...]) -> list[Stop]:
    """Stops in start order. An empty end means that the machine is still down."""
    stops: list[Stop] = []
    seen: set[str] = set()
    for line, row in _rows(path, {"id", "machine", "start", "end", "note"}):
        where = f"{path.name} line {line}"
        if row["id"] in seen or not row["id"]:
            raise DataError(f"{where}: the id '{row['id']}' is empty or used twice")
        seen.add(row["id"])
        if row["machine"] not in machines:
            raise DataError(f"{where}: '{row['machine']}' is not a machine in plant.toml")
        start = _moment(row["start"], where)
        end = _moment(row["end"], where) if row["end"] else None
        if end is not None and end <= start:
            raise DataError(f"{where}: the stop ends before it starts")
        stops.append(Stop(row["id"], row["machine"], start, end, row["note"]))
    return sorted(stops, key=lambda s: (s.start, s.id))


def load_readings(path: Path, machines: tuple[str, ...]) -> list[Series]:
    """One series for each machine and sensor. Blank and non-numeric values are skipped."""
    found: dict[tuple[str, str], dict[datetime, float]] = defaultdict(dict)
    for line, row in _rows(path, {"time", "machine", "sensor", "value"}):
        if row["machine"] not in machines:
            raise DataError(
                f"{path.name} line {line}: '{row['machine']}' is not a machine in plant.toml"
            )
        moment = _moment(row["time"], f"{path.name} line {line}")
        try:
            value = float(row["value"])
        except ValueError:
            continue
        if math.isfinite(value):
            found[row["machine"], row["sensor"]][moment] = value
    series = []
    for (machine, sensor), points in sorted(found.items()):
        times = tuple(sorted(points))
        series.append(Series(machine, sensor, times, tuple(points[t] for t in times)))
    return series
