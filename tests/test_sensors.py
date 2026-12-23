from datetime import datetime, timedelta

import numpy as np
import pytest

from downtime.config import DetectorSettings
from downtime.models import Series, Stop
from downtime.sensors import find_anomalies

T0 = datetime(2026, 6, 1)
STEP = timedelta(minutes=15)


def series(values):
    return Series(
        "M1", "vibration", tuple(T0 + STEP * i for i in range(len(values))), tuple(values)
    )


@pytest.fixture
def steady():
    return list(2.0 + np.random.default_rng(1).normal(0, 0.02, 400))


def test_steady_readings_raise_nothing(steady):
    assert find_anomalies(series(steady), []) == []


def test_single_wild_readings_raise_nothing(steady):
    for at in (150, 151, 220, 300):
        steady[at] = 9.0
    assert find_anomalies(series(steady), []) == []


def test_a_lasting_rise_is_one_anomaly_with_its_size(steady):
    for i in range(200, 220):
        steady[i] += 1.0
    (found,) = find_anomalies(series(steady), [])
    assert found.start == T0 + STEP * 200
    assert found.detected == T0 + STEP * 202
    assert found.end == T0 + STEP * 219
    assert found.change_percent == pytest.approx(50, abs=4)


def test_a_fall_counts_too(steady):
    for i in range(200, 210):
        steady[i] = 1.0
    (found,) = find_anomalies(series(steady), [])
    assert found.change_percent < -45


def test_a_slow_drift_does_not_hide_in_its_own_baseline(steady):
    drifting = [v + max(0, i - 200) * 0.02 for i, v in enumerate(steady[:250])]
    found = find_anomalies(series(drifting), [])
    assert len(found) == 1
    assert found[0].detected < T0 + STEP * 225


def test_a_stopped_or_warming_machine_is_left_out(steady):
    for i in range(200, 214):
        steady[i] = 0.0
    stop = Stop("S1", "M1", T0 + STEP * 200, T0 + STEP * 212, "")
    assert find_anomalies(series(steady), [stop]) == []
    assert len(find_anomalies(series(steady), [])) == 1
    other = Stop("S1", "M2", stop.start, stop.end, "")
    assert len(find_anomalies(series(steady), [other])) == 1


def test_nothing_after_an_open_stop_is_read(steady):
    for i in range(200, 400):
        steady[i] = 0.0
    assert find_anomalies(series(steady), [Stop("S1", "M1", T0 + STEP * 200, None, "")]) == []


def test_a_new_level_is_accepted_and_then_watched_again(steady):
    for i in range(200, 400):
        steady[i] += 0.5
    for i in range(350, 360):
        steady[i] += 0.5
    first, second = find_anomalies(series(steady), [])
    assert first.end - first.start == timedelta(hours=12)
    assert second.start == T0 + STEP * 350
    assert second.usual == pytest.approx(2.5, abs=0.05)


def test_a_flat_sensor_needs_a_real_change():
    values = [50.0] * 300
    for i in range(200, 210):
        values[i] = 50.5
    assert find_anomalies(series(values), []) == []
    loose = DetectorSettings(min_change_percent=0.5)
    assert len(find_anomalies(series(values), [], loose)) == 1


def test_a_usual_value_of_zero_has_no_percentage():
    values = [0.0] * 200 + [1.0] * 10
    (found,) = find_anomalies(series(values), [])
    assert found.change_percent is None


def test_too_little_history_says_nothing():
    assert find_anomalies(series([1.0] * 20 + [9.0] * 10), []) == []
    assert find_anomalies(series([]), []) == []
