from datetime import datetime, time, timedelta

import pytest

from downtime.analysis import build_report, lost_minutes
from downtime.causes import RuleReader
from downtime.config import ConfigError, Plant, ShiftPattern
from downtime.models import Cause, Series, Shift, Stop

PLANT = Plant(
    "Test plant",
    (
        ShiftPattern("Day", time(6), time(18)),
        ShiftPattern("Night", time(18), time(6)),
    ),
    ("M1", "M2"),
)
DAY = Shift("Day", datetime(2026, 6, 5, 6), datetime(2026, 6, 5, 18))


def at(hour, minute=0, day=5):
    return datetime(2026, 6, day, hour, minute)


NIGHT_START = at(4)


def report(stops, readings=(), shift=DAY, **more):
    return build_report(PLANT, shift, stops, readings, RuleReader(), **more)


def test_night_shift_crosses_midnight():
    night = PLANT.shift_at(at(2))
    assert (night.name, night.start, night.end) == ("Night", at(18, day=4), at(6))
    assert PLANT.shift_at(at(6)).name == "Day"
    assert PLANT.last_finished_shift(at(17, 59)) == night
    assert PLANT.last_finished_shift(at(18)).name == "Day"


def test_a_gap_between_shifts_is_an_error():
    plant = Plant("P", (ShiftPattern("Day", time(6), time(14)),), ("M1",))
    with pytest.raises(ConfigError, match="No shift"):
        plant.shift_at(at(15))


def test_only_the_part_inside_the_shift_counts():
    stops = [
        Stop("A", "M1", at(5, 30), at(6, 20), "bearing"),
        Stop("B", "M1", at(17, 50), at(19), "bearing"),
        Stop("C", "M1", at(4), at(6), "bearing"),
        Stop("D", "M1", at(18), at(19), "bearing"),
    ]
    assert lost_minutes(stops, DAY.start, DAY.end) == {"A": 20, "B": 10}


def test_overlapping_entries_count_once():
    stops = [
        Stop("A", "M1", at(8), at(10), "bearing"),
        Stop("B", "M1", at(9), at(11), "sensor"),
        Stop("C", "M1", at(9), at(9, 30), "sensor"),
        Stop("D", "M2", at(9), at(10), "sensor"),
    ]
    assert lost_minutes(stops, DAY.start, DAY.end) == {"A": 120, "B": 60, "C": 0, "D": 60}


def test_totals_and_availability():
    r = report(
        [
            Stop("A", "M1", at(8), at(9), "bearing noisy"),
            Stop("B", "M1", at(10), at(10, 30), "bearing hot"),
            Stop("C", "M1", at(12), at(14), "changeover"),
            Stop("D", "M2", at(12), at(12, 15), "???"),
        ]
    )
    assert (r.unplanned_minutes, r.planned_minutes) == (105, 120)
    first, second = r.machines
    assert first.availability == pytest.approx(1 - 90 / 600)
    assert (first.failures, first.mttr_minutes) == (2, 45)
    assert (second.failures, second.mttr_minutes) == (0, None)
    assert [(g.cause, g.minutes, len(g.stops)) for g in r.groups] == [
        (Cause.CHANGEOVER, 120, 1),
        (Cause.MECHANICAL, 90, 2),
        (Cause.UNKNOWN, 15, 1),
    ]


def test_a_shift_that_was_all_planned_is_not_a_division_by_zero():
    r = report([Stop("A", "M1", at(6), at(18), "planned maintenance")])
    assert r.machines[0].availability == 1.0


def test_open_stops_count_up_to_now():
    r = report([Stop("A", "M1", at(8), None, "bearing")], as_of=at(9))
    assert r.unplanned_minutes == 60
    assert [s.id for s in r.still_down] == ["A"]
    assert r.shift.end == at(9)
    with pytest.raises(ValueError, match="not started"):
        report([], as_of=at(5))


def test_a_past_shift_is_not_judged_with_hindsight():
    r = report([Stop("A", "M1", at(17), at(20), "bearing"), Stop("B", "M1", at(21), None, "belt")])
    assert [s.id for s in r.still_down] == ["A"]
    assert r.unplanned_minutes == 60


def test_repeat_stops_on_one_part_over_a_week():
    stops = [
        Stop("A", "M1", at(8, day=1), at(9, day=1), "bearing"),
        Stop("B", "M1", at(8, day=3), at(9, day=3), "bearing hot"),
        Stop("C", "M1", at(8), at(9), "bearing noisy"),
        Stop("D", "M2", at(8), at(9), "bearing noisy"),
    ]
    (group,) = report(stops).repeats
    assert (group.machine, group.component, len(group.stops)) == ("M1", "bearing", 3)
    assert report(stops[1:]).repeats == ()


def rising(begins=NIGHT_START, ends=DAY.end):
    step = timedelta(minutes=15)
    times = [at(6, day=3) + step * i for i in range(300)]
    times = [t for t in times if t <= ends]
    values = [2.0 + (i % 5) * 0.01 + (1.0 if t >= begins else 0) for i, t in enumerate(times)]
    return Series("M1", "vibration", tuple(times), tuple(values))


def test_a_rise_before_a_breakdown_is_a_warning():
    stop = Stop("A", "M1", at(8), at(9), "bearing seized")
    r = report([stop], [rising(ends=at(8))])
    (warning,) = r.warnings
    assert warning.lead == timedelta(hours=3, minutes=30)
    assert r.open_anomalies == ()


@pytest.mark.parametrize(
    "stop",
    [
        Stop("A", "M2", at(8), at(9), "bearing seized"),
        Stop("A", "M1", at(8), at(9), "changeover"),
        Stop("A", "M1", at(4, 10), at(4, 20), "bearing seized"),
    ],
)
def test_a_rise_with_no_later_breakdown_there_stays_open(stop):
    r = report([stop], [rising(ends=at(8))])
    assert r.warnings == ()
    assert len(r.open_anomalies) == 1


def test_readings_after_the_shift_are_not_used():
    assert report([], [rising(begins=at(17, 50), ends=at(23))]).open_anomalies == ()


def test_only_the_first_sign_from_a_sensor_is_shown():
    series = rising(ends=at(14))
    values = [
        2.0 if at(6) <= t < at(9) else v for t, v in zip(series.times, series.values, strict=True)
    ]
    twice = Series("M1", "vibration", series.times, tuple(values))
    r = report([Stop("A", "M1", at(14), at(15), "bearing seized")], [twice])
    (warning,) = r.warnings
    assert warning.anomaly.start == at(4)
    assert r.open_anomalies == ()
