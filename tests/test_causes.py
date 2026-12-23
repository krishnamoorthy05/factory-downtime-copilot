import csv
from pathlib import Path

import pytest

from downtime.causes import PHRASES, RuleReader, component_of
from downtime.models import Cause


@pytest.mark.parametrize(
    ("note", "cause", "part"),
    [
        ("Bearing noisy, replaced", Cause.MECHANICAL, "bearing"),
        ("waiting for material from store", Cause.MATERIAL, ""),
        ("waiting for forklift", Cause.WAITING, "forklift"),
        ("Photo-eye? no: photo eye dirty", Cause.ELECTRICAL, "photo eye"),
        ("tool change on station 2", Cause.TOOLING, "cutting tool"),
        ("changeover to next order", Cause.CHANGEOVER, ""),
        ("", Cause.UNKNOWN, ""),
        ("ok now", Cause.UNKNOWN, ""),
    ],
)
def test_notes(note, cause, part):
    read = RuleReader().read_note(note)
    assert (read.cause, read.component) == (cause, part)


def test_a_tie_goes_to_a_person():
    read = RuleReader().read_note("bearing or sensor")
    assert read.cause is Cause.UNKNOWN
    assert read.matched == "could be electrical or mechanical"


def test_a_cause_that_the_note_rules_out_does_not_count():
    assert RuleReader().read_note("not a sensor, bearing gone").cause is Cause.MECHANICAL


def test_words_match_whole():
    assert RuleReader().read_note("modified the audience").cause is Cause.UNKNOWN
    assert component_of("capsule") == ""


def test_the_plant_can_add_its_own_words():
    assert RuleReader().read_note("empty silo").cause is Cause.UNKNOWN
    reader = RuleReader({Cause.MATERIAL: ("empty silo",)})
    assert reader.read_note("Empty silo again").cause is Cause.MATERIAL


def test_no_phrase_is_listed_under_two_causes():
    every = [p for phrases in PHRASES.values() for p in phrases]
    assert len(every) == len(set(every))


def test_notes_that_the_rules_were_written_with_still_read_right():
    path = Path(__file__).with_name("known_notes.csv")
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    reader = RuleReader()
    right = sum(reader.read_note(r["note"]).cause.value == r["cause"] for r in rows)
    assert right >= 59
