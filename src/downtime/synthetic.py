"""Makes up a plant: readings, stops and notes, with the hidden truth for checking the tool.

Nothing here comes from a real factory. The readings have the things that make real ones hard:
slow noise, a warm afternoon and a cool night, stops, cold starts, single wild readings, and
changes of load that look like a fault and are not one.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from .models import Cause, Series, Stop

MACHINES = ("Press 1", "Press 2", "Filler", "Packer")
STEP = timedelta(minutes=15)
START = datetime(2026, 6, 1, 6, 0)

# sensor: usual level, slow noise, fast noise, daily swing, all as a share of the level
SENSORS = {
    "vibration mm/s": (2.4, 0.015, 0.03, 0.0),
    "temperature C": (61.0, 0.004, 0.004, 0.025),
    "motor current A": (38.0, 0.008, 0.012, 0.0),
}

BREAKDOWNS: dict[str, tuple[tuple[Cause, str], ...]] = {
    "vibration mm/s": (
        (Cause.MECHANICAL, "bearing noisy then seized, replaced"),
        (Cause.MECHANICAL, "gearbox vibrating, stopped for repair"),
    ),
    "temperature C": (
        (Cause.ELECTRICAL, "motor overload trip, very hot"),
        (Cause.MECHANICAL, "hydraulic oil leak at the pump"),
    ),
    "motor current A": (
        (Cause.MECHANICAL, "conveyor belt slipping"),
        (Cause.ELECTRICAL, "drive fault, reset by electrician"),
    ),
}

ORDINARY: tuple[tuple[Cause, str], ...] = (
    (Cause.ELECTRICAL, "photo eye dirty, cleaned the sensor"),
    (Cause.ELECTRICAL, "breaker tripped, reset it"),
    (Cause.MECHANICAL, "carton jam at infeed"),
    (Cause.MECHANICAL, "belt off track"),
    (Cause.TOOLING, "changed worn tool"),
    (Cause.TOOLING, "blade blunt, fitted new one"),
    (Cause.MATERIAL, "waiting for material from store"),
    (Cause.MATERIAL, "film reel finished, no spare"),
    (Cause.QUALITY, "quality hold, seal strength low"),
    (Cause.QUALITY, "too many rejects, adjusting"),
    (Cause.WAITING, "no operator, lunch break"),
    (Cause.WAITING, "waiting for forklift"),
    (Cause.CHANGEOVER, "changeover to next order"),
    (Cause.CHANGEOVER, "product change, new labels"),
    (Cause.PLANNED_MAINTENANCE, "planned maintenance"),
    (Cause.PLANNED_MAINTENANCE, "weekly cleaning"),
    (Cause.UNKNOWN, "ok now"),
    (Cause.UNKNOWN, ""),
)


@dataclass(frozen=True, slots=True)
class Fault:
    """A breakdown that built up. ``starts`` is when the reading began to leave its usual level."""

    machine: str
    sensor: str
    starts: datetime
    stop_id: str


@dataclass(frozen=True, slots=True)
class World:
    stops: tuple[Stop, ...]
    readings: tuple[Series, ...]
    faults: tuple[Fault, ...]
    causes: dict[str, Cause]
    end: datetime


def make_world(seed: int, days: int = 9) -> World:
    rng = np.random.default_rng(seed)
    count = int(timedelta(days=days) / STEP)
    times = tuple(START + STEP * i for i in range(count))
    end = times[-1] + STEP
    stops: list[Stop] = []
    faults: list[Fault] = []
    causes: dict[str, Cause] = {}
    readings: list[Series] = []

    def add(machine: str, start: datetime, length: float, cause: Cause, note: str) -> str:
        key = f"S{len(stops) + 1:03d}"
        finish = start + timedelta(minutes=max(1, round(length)))
        stops.append(Stop(key, machine, start, finish if finish < end else None, note))
        causes[key] = cause
        return key

    for machine in MACHINES:
        curves = {}
        hours = np.array([(t - START) / timedelta(hours=1) for t in times])
        for sensor, (level, slow, fast, swing) in SENSORS.items():
            own = level * rng.uniform(0.85, 1.2)
            drift = np.zeros(count)
            for i in range(1, count):
                drift[i] = 0.97 * drift[i - 1] + rng.normal(0, slow * np.sqrt(1 - 0.97**2))
            shape = 1 + drift + rng.normal(0, fast, count)
            shape += swing * np.sin((hours - 3) / 24 * 2 * np.pi)
            curves[sensor] = own * shape

        # Breakdowns that build up over some hours, on about two sensors in three machines.
        busy: list[tuple[datetime, datetime]] = []
        for day in (3, 6):
            if rng.random() < 0.3:
                continue
            sensor = str(rng.choice(list(SENSORS)))
            begins = START + timedelta(days=day, hours=float(rng.uniform(0, 30)))
            length = float(rng.uniform(5, 16))
            breaks = begins + timedelta(hours=length)
            since = (hours - (begins - START) / timedelta(hours=1)) / length
            grow = np.where((since > 0) & (since <= 1), np.clip(since, 0, 1) ** 1.5, 0)
            strength = {"vibration mm/s": (0.4, 1.2), "temperature C": (0.10, 0.25)}.get(
                sensor, (0.12, 0.35)
            )
            curves[sensor] = curves[sensor] * (1 + grow * rng.uniform(*strength))
            cause, note = BREAKDOWNS[sensor][int(rng.integers(2))]
            repair = float(rng.uniform(45, 200))
            stop_id = add(machine, breaks.replace(second=0, microsecond=0), repair, cause, note)
            faults.append(Fault(machine, sensor, begins, stop_id))
            busy.append((begins, breaks + timedelta(minutes=repair + 60)))

        # A change of product shifts the load and stays. It is not a fault.
        if rng.random() < 0.5:
            at = int(rng.integers(count // 4, count - 40))
            curves["motor current A"][at:] *= 1 + rng.choice([-1, 1]) * rng.uniform(0.04, 0.10)

        # Ordinary stops, with no warning in the readings.
        moment = START + timedelta(hours=float(rng.uniform(1, 8)))
        while moment < end:
            length = float(rng.lognormal(3.0, 0.7))
            finish = moment + timedelta(minutes=length)
            if not any(a < finish and moment < b for a, b in busy):
                cause, note = ORDINARY[int(rng.integers(len(ORDINARY)))]
                add(machine, moment.replace(second=0, microsecond=0), length, cause, note)
            moment = finish + timedelta(hours=float(rng.exponential(9) + 0.5))

        for sensor, curve in curves.items():
            for at in rng.integers(0, count, 4):  # single wild readings
                curve[at] *= rng.choice([0.5, 1.6])
            for stop in stops:
                if stop.machine == machine:
                    for i, t in enumerate(times):
                        if stop.start <= t < (stop.end or end):
                            curve[i] *= 0.6 if sensor.startswith("temp") else 0.03
                        elif stop.end and stop.end <= t < stop.end + timedelta(minutes=30):
                            curve[i] *= 0.88
            values = tuple(round(float(v), 3) for v in curve)
            readings.append(Series(machine, sensor, times, values))
    in_order = tuple(sorted(stops, key=lambda s: (s.start, s.id)))
    return World(in_order, tuple(readings), tuple(faults), causes, end)


PLANT_TOML = """# The sample plant. Times are plant local time.
name = "Sample plant"
machines = ["Press 1", "Press 2", "Filler", "Packer"]

[[shifts]]
name = "Morning"
start = "06:00"
end = "14:00"

[[shifts]]
name = "Afternoon"
start = "14:00"
end = "22:00"

[[shifts]]
name = "Night"
start = "22:00"
end = "06:00"

# Words that only your plant uses, added to the built-in list.
[vocabulary]
material = ["empty silo"]
"""


def write_world(world: World, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "plant.toml").write_text(PLANT_TOML, encoding="utf-8")
    with (folder / "stops.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["id", "machine", "start", "end", "note"])
        for s in world.stops:
            finish = s.end.isoformat(" ", "minutes") if s.end else ""
            writer.writerow([s.id, s.machine, s.start.isoformat(" ", "minutes"), finish, s.note])
    with (folder / "sensors.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["time", "machine", "sensor", "value"])
        for series in world.readings:
            for t, v in zip(series.times, series.values, strict=True):
                writer.writerow([t.isoformat(" ", "minutes"), series.machine, series.sensor, v])
