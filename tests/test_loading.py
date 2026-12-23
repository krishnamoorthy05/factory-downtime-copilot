from pathlib import Path

import pytest

from downtime.config import ConfigError, load_plant
from downtime.loading import DataError, load_readings, load_stops
from downtime.models import Cause
from downtime.synthetic import PLANT_TOML, make_world, write_world

HEAD = "id,machine,start,end,note\n"
MACHINES = ("M1",)


def write(tmp_path: Path, text: str, name: str = "stops.csv") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_a_written_plant_reads_back_the_same(tmp_path):
    world = make_world(5)
    write_world(world, tmp_path)
    plant = load_plant(tmp_path / "plant.toml")
    assert plant.vocabulary == {Cause.MATERIAL: ("empty silo",)}
    assert tuple(load_stops(tmp_path / "stops.csv", plant.machines)) == world.stops
    readings = load_readings(tmp_path / "sensors.csv", plant.machines)
    assert {(r.machine, r.sensor): r.values for r in readings} == {
        (r.machine, r.sensor): r.values for r in world.readings
    }


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ("A,M9,2026-06-01 08:00,,x\n", "line 2: 'M9' is not a machine"),
        ("A,M1,yesterday,,x\n", "'yesterday' is not a date"),
        ("A,M1,2026-06-01 08:00+02:00,,x\n", "no UTC offset"),
        ("A,M1,2026-06-01 08:00,2026-06-01 07:00,x\n", "ends before it starts"),
        ("A,M1,2026-06-01 08:00,,x\nA,M1,2026-06-01 09:00,,x\n", "line 3: the id 'A'"),
        (",M1,2026-06-01 08:00,,x\n", "empty or used twice"),
    ],
)
def test_bad_rows_are_named(tmp_path, rows, message):
    with pytest.raises(DataError, match=None) as error:
        load_stops(write(tmp_path, HEAD + rows), MACHINES)
    assert message in str(error.value)


def test_missing_files_and_columns(tmp_path):
    with pytest.raises(DataError, match="does not exist"):
        load_stops(tmp_path / "none.csv", MACHINES)
    with pytest.raises(DataError, match="missing column"):
        load_stops(write(tmp_path, "id,machine\n"), MACHINES)


def test_excel_byte_order_mark_and_blank_readings(tmp_path):
    text = (
        "\ufefftime,machine,sensor,value\n2026-06-01 08:15,M1,t,2\n2026-06-01 08:00,M1,t,1\n"
        "2026-06-01 08:30,M1,t,\n2026-06-01 08:45,M1,t,nan\n"
    )
    (series,) = load_readings(write(tmp_path, text), MACHINES)
    assert series.values == (1.0, 2.0)
    with pytest.raises(DataError, match="not a machine"):
        load_readings(write(tmp_path, text), ("M2",))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("name =", "title ="), "'name' is missing"),
        (('"06:00"', '"6 am"'), "6 am"),
        (("material =", "gremlins ="), "gremlins"),
        (('"Press 2"', '"Press 1"'), "listed twice"),
        (("[vocabulary]", "[detector]\npersist = 0\n[vocabulary]"), "must be positive"),
        (("[vocabulary]", "[detector]\nmagic = 1\n[vocabulary]"), "magic"),
        (("[vocabulary]", "[vocabulary"), "not valid TOML"),
        (('["Press 1", "Press 2", "Filler", "Packer"]', "[]"), "at least one"),
    ],
)
def test_bad_settings_are_named(tmp_path, change, message):
    path = write(tmp_path, PLANT_TOML.replace(*change), "plant.toml")
    with pytest.raises(ConfigError) as error:
        load_plant(path)
    assert message in str(error.value)


def test_missing_settings(tmp_path):
    with pytest.raises(ConfigError, match="does not exist"):
        load_plant(tmp_path / "plant.toml")
