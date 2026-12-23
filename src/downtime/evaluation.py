"""Scores the tool on made-up data that was not used to set it up."""

from __future__ import annotations

import csv
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta
from importlib.resources import files
from statistics import median

from .causes import RuleReader
from .models import Cause
from .sensors import find_anomalies
from .synthetic import MACHINES, make_world

HELD_OUT_SEEDS = range(1000, 1030)
DAYS = 9


@dataclass(frozen=True, slots=True)
class SensorScore:
    """``warned`` faults were flagged on the right sensor before the machine stopped."""

    faults: int
    warned: int
    alarms: int
    false_alarms: int
    machine_weeks: float
    median_lead_hours: float


@dataclass(frozen=True, slots=True)
class NoteScore:
    notes: int
    right: int
    left_to_a_person: int
    mistakes: tuple[tuple[str, Cause, Cause], ...]

    @property
    def wrong(self) -> int:
        return len(self.mistakes)


def score_sensors(seeds: Iterable[int] = HELD_OUT_SEEDS) -> SensorScore:
    faults = warned = alarms = false_alarms = worlds = 0
    leads: list[float] = []
    for seed in seeds:
        worlds += 1
        world = make_world(seed, DAYS)
        stops = {s.id: s for s in world.stops}
        found = [a for series in world.readings for a in find_anomalies(series, world.stops)]
        explained: set[int] = set()
        for fault in world.faults:
            stop = stops[fault.stop_id]
            hits = [
                a
                for a in found
                if (a.machine, a.sensor) == (fault.machine, fault.sensor)
                and fault.starts <= a.detected < stop.start
            ]
            explained.update(id(a) for a in hits)
            faults += 1
            if hits:
                warned += 1
                leads.append((stop.start - hits[0].detected) / timedelta(hours=1))
        alarms += len(found)
        false_alarms += len(found) - len(explained)
    weeks = worlds * len(MACHINES) * DAYS / 7
    return SensorScore(faults, warned, alarms, false_alarms, weeks, median(leads) if leads else 0.0)


def blind_notes() -> list[tuple[Cause, str]]:
    """Made up by an AI model that was not shown the rules. The rules were not changed after."""
    text = files("downtime").joinpath("blind_notes.csv").read_text(encoding="utf-8")
    return [(Cause(row["cause"]), row["note"]) for row in csv.DictReader(text.splitlines())]


def score_notes(notes: list[tuple[Cause, str]] | None = None) -> NoteScore:
    reader = RuleReader()
    notes = blind_notes() if notes is None else notes
    right = left = 0
    mistakes = []
    for truth, note in notes:
        read = reader.read_note(note).cause
        if read is truth:
            right += 1
        elif read is Cause.UNKNOWN:
            left += 1
        else:
            mistakes.append((note, truth, read))
    return NoteScore(len(notes), right, left, tuple(mistakes))


def evaluation_text() -> str:
    s, n = score_sensors(), score_notes()
    lines = [
        "Sensor checks, on 30 made-up plants that were not used to set the limits",
        f"  Breakdowns that built up:   {s.faults}",
        f"  Flagged before the stop:    {s.warned} ({s.warned / s.faults:.0%})",
        f"  Typical (median) warning:   {s.median_lead_hours:.1f} hours",
        f"  False alarms:               {s.false_alarms} of {s.alarms}, "
        f"{s.false_alarms / s.machine_weeks:.2f} for each machine each week",
        "",
        "Cause rules, on notes from a writer who had not seen them",
        f"  Notes:                      {n.notes}",
        f"  Right:                      {n.right} ({n.right / n.notes:.0%})",
        f"  Left for a person:          {n.left_to_a_person}",
        f"  Wrong:                      {n.wrong}",
        *(f'    "{note}" is {t.value}, read as {r.value}' for note, t, r in n.mistakes),
    ]
    return "\n".join(lines) + "\n"
