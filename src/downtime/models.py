"""The plain data types that the rest of the package passes around."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum


class Cause(StrEnum):
    MECHANICAL = "mechanical"
    ELECTRICAL = "electrical"
    TOOLING = "tooling"
    MATERIAL = "material"
    QUALITY = "quality"
    WAITING = "waiting"
    CHANGEOVER = "changeover"
    PLANNED_MAINTENANCE = "planned_maintenance"
    UNKNOWN = "unknown"

    @property
    def planned(self) -> bool:
        return self in (Cause.CHANGEOVER, Cause.PLANNED_MAINTENANCE)

    @property
    def is_failure(self) -> bool:
        """Whether the machine itself broke, which is what the mean repair time counts."""
        return self in (Cause.MECHANICAL, Cause.ELECTRICAL, Cause.TOOLING)

    @property
    def label(self) -> str:
        return self.value.replace("_", " ").capitalize()


@dataclass(frozen=True, slots=True)
class Stop:
    """One line of the downtime log. ``end`` is None while the machine is still down."""

    id: str
    machine: str
    start: datetime
    end: datetime | None
    note: str


@dataclass(frozen=True, slots=True)
class Series:
    """Readings of one sensor on one machine, in time order."""

    machine: str
    sensor: str
    times: tuple[datetime, ...]
    values: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class Grouped:
    """What a note was read as. ``by`` says whether the rules or the AI model decided."""

    cause: Cause
    component: str
    by: str
    matched: str = ""


@dataclass(frozen=True, slots=True)
class Anomaly:
    """A stretch of readings that left the sensor's own recent normal range."""

    machine: str
    sensor: str
    start: datetime
    detected: datetime
    end: datetime
    usual: float
    peak: float

    @property
    def change_percent(self) -> float | None:
        if abs(self.usual) < 1e-9:
            return None
        return (self.peak - self.usual) / abs(self.usual) * 100


@dataclass(frozen=True, slots=True)
class Shift:
    name: str
    start: datetime
    end: datetime

    @property
    def length(self) -> timedelta:
        return self.end - self.start


@dataclass(frozen=True, slots=True)
class CauseGroup:
    """Stops on one machine that share a cause and a component."""

    machine: str
    cause: Cause
    component: str
    minutes: float
    stops: tuple[Stop, ...]


@dataclass(frozen=True, slots=True)
class EarlyWarning:
    """An anomaly that was visible before a stop. It came before; that is not proof of cause."""

    anomaly: Anomaly
    stop: Stop
    lead: timedelta


@dataclass(frozen=True, slots=True)
class MachineStats:
    machine: str
    planned_minutes: float
    unplanned_minutes: float
    availability: float
    failures: int
    mttr_minutes: float | None


@dataclass(frozen=True, slots=True)
class ShiftReport:
    plant: str
    shift: Shift
    machines: tuple[MachineStats, ...]
    groups: tuple[CauseGroup, ...]
    warnings: tuple[EarlyWarning, ...]
    open_anomalies: tuple[Anomaly, ...]
    still_down: tuple[Stop, ...]
    repeats: tuple[CauseGroup, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def unplanned_minutes(self) -> float:
        return sum(m.unplanned_minutes for m in self.machines)

    @property
    def planned_minutes(self) -> float:
        return sum(m.planned_minutes for m in self.machines)
