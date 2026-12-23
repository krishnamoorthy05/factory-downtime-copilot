"""Does the arithmetic: lost minutes, availability, repeat stops and early warnings."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timedelta

from .causes import CauseReader
from .config import Plant
from .models import (
    Anomaly,
    CauseGroup,
    EarlyWarning,
    Grouped,
    MachineStats,
    Series,
    Shift,
    ShiftReport,
    Stop,
)
from .sensors import find_anomalies

REPEAT_DAYS = 7
REPEAT_STOPS = 3


def _known_at(stops: Sequence[Stop], moment: datetime) -> list[Stop]:
    """The log as it stood at ``moment``, so that a past shift isn't judged with hindsight."""
    return [
        replace(s, end=None) if s.end is not None and s.end > moment else s
        for s in stops
        if s.start < moment
    ]


def lost_minutes(stops: Sequence[Stop], start: datetime, end: datetime) -> dict[str, float]:
    """Minutes that each stop cost between two moments. Overlapping entries count once."""
    minutes: dict[str, float] = {}
    down_until: dict[str, datetime] = {}
    for stop in sorted(stops, key=lambda s: (s.start, s.id)):
        begins = max(stop.start, start, down_until.get(stop.machine, start))
        ends = min(stop.end or end, end)
        if (stop.end or end) <= start or stop.start >= end:
            continue
        minutes[stop.id] = max(0.0, (ends - begins).total_seconds() / 60)
        down_until[stop.machine] = max(ends, begins)
    return minutes


def group_stops(
    stops: Sequence[Stop], causes: Mapping[str, Grouped], minutes: Mapping[str, float]
) -> list[CauseGroup]:
    """Stops with the same machine, cause and part together, the most minutes first."""
    found: dict[tuple[str, str, str], list[Stop]] = defaultdict(list)
    for stop in stops:
        if stop.id in minutes:
            read = causes[stop.id]
            found[stop.machine, read.cause.value, read.component].append(stop)
    groups = [
        CauseGroup(
            machine,
            causes[members[0].id].cause,
            component,
            sum(minutes[s.id] for s in members),
            tuple(members),
        )
        for (machine, _, component), members in found.items()
    ]
    return sorted(groups, key=lambda g: (-g.minutes, g.machine, g.cause.value, g.component))


def _machine_stats(
    machine: str,
    stops: Sequence[Stop],
    causes: Mapping[str, Grouped],
    minutes: Mapping[str, float],
    window: float,
) -> MachineStats:
    mine = [s for s in stops if s.machine == machine and s.id in minutes]
    planned = sum(minutes[s.id] for s in mine if causes[s.id].cause.planned)
    unplanned = sum(minutes[s.id] for s in mine if not causes[s.id].cause.planned)
    failures = [s for s in mine if causes[s.id].cause.is_failure]
    repairs = [(s.end - s.start).total_seconds() / 60 for s in failures if s.end is not None]
    scheduled = window - planned
    return MachineStats(
        machine=machine,
        planned_minutes=planned,
        unplanned_minutes=unplanned,
        availability=1.0 if scheduled <= 0 else max(0.0, 1 - unplanned / scheduled),
        failures=len(failures),
        mttr_minutes=sum(repairs) / len(repairs) if repairs else None,
    )


def match_warnings(
    anomalies: Sequence[Anomaly],
    stops: Sequence[Stop],
    causes: Mapping[str, Grouped],
    within: timedelta,
) -> list[EarlyWarning]:
    """Pairs each anomaly with the first breakdown that followed it on the same machine."""
    pairs = []
    for anomaly in anomalies:
        for stop in sorted(stops, key=lambda s: s.start):
            lead = stop.start - anomaly.detected
            if (
                stop.machine == anomaly.machine
                and causes[stop.id].cause.is_failure
                and timedelta(0) < lead <= within
            ):
                pairs.append(EarlyWarning(anomaly, stop, lead))
                break
    return pairs


def build_report(
    plant: Plant,
    shift: Shift,
    stops: Sequence[Stop],
    readings: Sequence[Series],
    reader: CauseReader,
    as_of: datetime | None = None,
) -> ShiftReport:
    """The report for one shift, using only what was known at its end, or at ``as_of``."""
    until = min(shift.end, as_of or shift.end)
    if until <= shift.start:
        raise ValueError("The shift had not started at that time")
    known = _known_at(stops, until)
    week = [
        s
        for s in known
        if s.end is None or s.end > min(shift.start, until - timedelta(days=REPEAT_DAYS))
    ]
    causes = reader.read(week)
    minutes = lost_minutes(week, shift.start, until)
    in_shift = [s for s in week if s.id in minutes]
    window = (until - shift.start).total_seconds() / 60

    anomalies = [
        a
        for series in readings
        for a in find_anomalies(_until(series, until), known, plant.detector)
    ]
    warnings = match_warnings(anomalies, week, causes, timedelta(hours=plant.warning_hours))
    explained = {id(w.anomaly) for w in warnings}
    first_signs: dict[tuple[str, str], EarlyWarning] = {}
    for w in sorted(warnings, key=lambda w: w.anomaly.detected):
        if w.stop.id in minutes:
            first_signs.setdefault((w.stop.id, w.anomaly.sensor), w)
    week_minutes = lost_minutes(week, until - timedelta(days=REPEAT_DAYS), until)
    repeats = [
        g
        for g in group_stops(week, causes, week_minutes)
        if g.cause.is_failure and g.component and len(g.stops) >= REPEAT_STOPS
    ]
    return ShiftReport(
        plant=plant.name,
        shift=Shift(shift.name, shift.start, until),
        machines=tuple(
            _machine_stats(m, in_shift, causes, minutes, window) for m in plant.machines
        ),
        groups=tuple(group_stops(in_shift, causes, minutes)),
        warnings=tuple(first_signs.values()),
        open_anomalies=tuple(
            a for a in anomalies if id(a) not in explained and a.end >= shift.start
        ),
        still_down=tuple(s for s in in_shift if s.end is None),
        repeats=tuple(repeats),
        notes=tuple(getattr(reader, "problems", ())),
    )


def _until(series: Series, moment: datetime) -> Series:
    keep = sum(1 for t in series.times if t <= moment)
    return replace(series, times=series.times[:keep], values=series.values[:keep])
