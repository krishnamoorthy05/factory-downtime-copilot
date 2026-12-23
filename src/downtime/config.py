"""Settings from plant.toml: the shifts, the machines and any plant vocabulary."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any

from .models import Cause, Shift


class ConfigError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ShiftPattern:
    name: str
    start: time
    end: time

    def on(self, day: datetime) -> Shift:
        """The shift that starts on ``day``. One that ends earlier than it starts runs overnight."""
        start = datetime.combine(day.date(), self.start)
        end = datetime.combine(day.date(), self.end)
        if end <= start:
            end += timedelta(days=1)
        return Shift(self.name, start, end)


@dataclass(frozen=True, slots=True)
class DetectorSettings:
    """How far, and for how long, a reading must leave its usual range to count."""

    baseline_hours: float = 24.0
    gap_hours: float = 2.0
    threshold: float = 5.0
    persist: int = 3
    warmup_minutes: float = 30.0
    accept_after_hours: float = 12.0
    min_change_percent: float = 3.0


@dataclass(frozen=True, slots=True)
class Plant:
    name: str
    shifts: tuple[ShiftPattern, ...]
    machines: tuple[str, ...]
    detector: DetectorSettings = field(default_factory=DetectorSettings)
    vocabulary: dict[Cause, tuple[str, ...]] = field(default_factory=dict)
    warning_hours: float = 12.0

    def shift_at(self, moment: datetime) -> Shift:
        """The shift that covers ``moment``."""
        for back in (0, 1):
            for pattern in self.shifts:
                shift = pattern.on(moment - timedelta(days=back))
                if shift.start <= moment < shift.end:
                    return shift
        raise ConfigError(f"No shift in plant.toml covers {moment:%Y-%m-%d %H:%M}")

    def last_finished_shift(self, moment: datetime) -> Shift:
        """The latest shift that had ended by ``moment``."""
        candidates = [
            pattern.on(moment - timedelta(days=back))
            for back in range(9)
            for pattern in self.shifts
        ]
        return max((s for s in candidates if s.end <= moment), key=lambda s: (s.end, s.start))


def load_plant(path: Path) -> Plant:
    try:
        raw: dict[str, Any] = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"{path} does not exist") from None
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"{path} is not valid TOML: {error}") from None
    try:
        shifts = tuple(
            ShiftPattern(s["name"], time.fromisoformat(s["start"]), time.fromisoformat(s["end"]))
            for s in raw["shifts"]
        )
        vocabulary = {
            Cause(cause): tuple(words) for cause, words in raw.get("vocabulary", {}).items()
        }
        machines = tuple(raw["machines"])
        name = str(raw["name"])
        detector = DetectorSettings(**raw.get("detector", {}))
        warning_hours = float(raw.get("warning_hours", 12.0))
    except KeyError as error:
        raise ConfigError(f"{path}: {error} is missing") from None
    except (TypeError, ValueError) as error:
        raise ConfigError(f"{path}: {error}") from None
    if not shifts or not machines:
        raise ConfigError(f"{path}: list at least one shift and one machine")
    if len(set(machines)) != len(machines):
        raise ConfigError(f"{path}: a machine is listed twice")
    if detector.persist < 1 or detector.baseline_hours <= 0 or detector.threshold <= 0:
        raise ConfigError(f"{path}: detector settings must be positive")
    return Plant(name, shifts, machines, detector, vocabulary, warning_hours)
