"""Spots readings that leave a sensor's own recent normal range, and stay out.

Every reading is compared with the median of the day before it. The spread is the median absolute
deviation, so a few wild values in the baseline don't widen the range. Three choices matter on a
real machine:

* Readings from a stopped or just restarted machine are left out. A cold motor is not a fault.
* The last two hours stay out of the baseline, or a slow drift would hide inside it.
* An alarm that lasts half a day is taken as the new normal, so that a new product or a new
  setpoint doesn't ring for ever.
"""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Iterable, Sequence
from datetime import timedelta

import numpy as np

from .config import DetectorSettings
from .models import Anomaly, Series, Stop

MIN_BASELINE = 24


def _running(series: Series, stops: Iterable[Stop], warmup: timedelta) -> list[int]:
    """Indexes of the readings taken while the machine was up and warm."""
    keep = np.ones(len(series.times), dtype=bool)
    for stop in stops:
        if stop.machine != series.machine:
            continue
        first = bisect_left(series.times, stop.start)
        last = (
            len(series.times) if stop.end is None else bisect_left(series.times, stop.end + warmup)
        )
        keep[first:last] = False
    return [int(i) for i in np.flatnonzero(keep)]


def find_anomalies(
    series: Series, stops: Sequence[Stop], settings: DetectorSettings | None = None
) -> list[Anomaly]:
    s = settings or DetectorSettings()
    index = _running(series, stops, timedelta(minutes=s.warmup_minutes))
    times = [series.times[i] for i in index]
    values = np.array([series.values[i] for i in index], dtype=float)
    normal = np.ones(len(times), dtype=bool)
    gap, span = timedelta(hours=s.gap_hours), timedelta(hours=s.baseline_hours)
    accept = timedelta(hours=s.accept_after_hours)
    found: list[Anomaly] = []
    run: list[int] = []  # readings outside the range in the current stretch
    calm = 0
    level_start = 0  # the baseline never reaches back past the last accepted new level
    usual = limit = 0.0

    def close() -> None:
        nonlocal run, calm
        if len(run) >= s.persist:
            stretch = values[run]
            peak = float(stretch[int(np.argmax(np.abs(stretch - usual)))])
            first, detected, last = times[run[0]], times[run[s.persist - 1]], times[run[-1]]
            found.append(Anomaly(series.machine, series.sensor, first, detected, last, usual, peak))
        run, calm = [], 0

    for i, moment in enumerate(times):
        if not run:  # the range is frozen while a stretch is open
            low = max(level_start, bisect_left(times, moment - gap - span))
            high = max(low, bisect_left(times, moment - gap))
            baseline = values[low:high][normal[low:high]]
            if len(baseline) < MIN_BASELINE:
                continue
            usual = float(np.median(baseline))
            spread = 1.4826 * float(np.median(np.abs(baseline - usual)))
            # A sensor that hardly moves still needs a real change before it counts.
            limit = max(s.threshold * spread, abs(usual) * s.min_change_percent / 100, 1e-9)
        if abs(values[i] - usual) > limit:
            run.append(i)
            normal[i] = False
            calm = 0
            if moment - times[run[0]] >= accept:
                level_start = run[0]
                normal[level_start : i + 1] = True
                close()
        elif run:
            calm += 1
            if calm >= s.persist:
                close()
    close()
    return found
