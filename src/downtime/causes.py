"""Reads an operator's note and says what stopped the machine, with rules and no network.

Each cause has a list of phrases. A phrase scores the number of words in it, so "waiting for
material" beats "waiting". When two causes tie, the note goes to a person instead of a guess.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Protocol

from .models import Cause, Grouped, Stop

# A trailing * matches any ending: "leak*" covers leak, leaks, leaking and leakage.
PHRASES: dict[Cause, tuple[str, ...]] = {
    Cause.MECHANICAL: (
        "bearing*", "belt*", "chain*", "gear*", "gearbox*", "shaft*", "coupling*", "pulley*",
        "roller*", "cylinder*", "valve*", "pump*", "hydraulic*", "pneumatic*", "air leak*",
        "oil leak*", "water leak*", "leak*", "hose*", "seal*", "jam*", "seized*", "vibrat*",
        "grinding noise*", "noise*", "misalign*", "bent", "loose bolt*", "broken guard*",
        "overheat*", "lubricat*", "conveyor*",
    ),
    Cause.ELECTRICAL: (
        "electric*", "sensor*", "photocell*", "photo eye*", "plc", "hmi", "encoder*", "fuse*",
        "breaker*", "trip*", "overload*", "drive fault*", "servo*", "inverter*", "vfd", "relay*",
        "contactor*", "wiring", "cable*", "power cut*", "power failure*", "power loss*",
        "lost power", "comms", "communication*", "network", "motor starter*", "burnt out",
        "e-stop*", "emergency stop*", "light curtain*", "limit switch*", "proximity switch*",
        "control panel*", "short circuit*", "probe*",
    ),
    Cause.TOOLING: (
        "tool", "tools", "tooling", "tool change*", "tool wear", "insert*", "drill*", "cutter*",
        "blade*", "knife", "knives", "die", "dies", "mould*", "mold*", "punch*", "nozzle*",
        "electrode*", "worn tool*", "sealing jaw*", "cutting edge*", "tap broke*",
    ),
    Cause.MATERIAL: (
        "material*", "no material*", "waiting for material*", "out of stock", "ran out of",
        "run out of", "shortage*", "raw material*", "bad batch*", "wrong material*", "film",
        "label*", "carton*", "cap", "caps", "preform*", "coil*", "resin*", "pallets missing",
        "supplier*", "wet material*", "from warehouse", "waiting on warehouse",
        "waiting for warehouse",
    ),
    Cause.QUALITY: (
        "quality*", "qa", "qc", "reject*", "scrap*", "rework*", "out of spec*", "out of tolerance",
        "tolerance*", "inspection failed", "failed inspection", "first off*", "burr*", "defect*",
        "on hold", "underweight", "overweight", "weight check*", "contaminat*",
    ),
    Cause.WAITING: (
        "waiting", "waiting for*", "no operator*", "nobody", "no cover", "break", "lunch",
        "meeting*", "training", "forklift*", "upstream", "downstream", "starved", "blocked",
        "no one available", "short staffed", "absent*", "fire drill*", "evacuat*",
    ),
    Cause.CHANGEOVER: (
        "changeover*", "change over*", "change-over*", "product change*", "format change*",
        "size change*", "colour change*", "color change*", "set up*", "setup*", "setting up",
        "new order*", "next order*", "new job*", "new batch*", "switching to", "switching over",
        "switch to",
    ),
    Cause.PLANNED_MAINTENANCE: (
        "planned maintenance*", "preventive maintenance*", "preventative maintenance*",
        "scheduled*", "planned*", "pm", "weekly clean*", "daily clean*", "deep clean*",
        "clean down*", "weekly greas*", "greasing", "annual service*", "routine service*",
        "service visit*", "calibration*",
    ),
}  # fmt: skip

# What to call the part, so that repeat stops on the same part can be added up.
COMPONENTS: tuple[tuple[str, str], ...] = (
    ("photo eye*|photocell*", "photo eye"),
    ("emergency stop*|e-stop*", "emergency stop"),
    ("sealing jaw*", "sealing jaw"),
    ("gearbox*|gear*", "gearbox"),
    ("bearing*", "bearing"),
    ("belt*|conveyor*", "belt or conveyor"),
    ("chain*", "chain"),
    ("pump*", "pump"),
    ("cylinder*", "cylinder"),
    ("valve*", "valve"),
    ("hose*|seal|seals", "hose or seal"),
    ("hydraulic*", "hydraulics"),
    ("pneumatic*|air leak*", "compressed air"),
    ("encoder*", "encoder"),
    ("sensor*|probe*", "sensor"),
    ("plc|hmi|control panel*|comms|network", "controls"),
    ("fuse*|breaker*|power*", "power supply"),
    ("drive*|servo*|inverter*|vfd", "drive"),
    ("motor*", "motor"),
    ("nozzle*", "nozzle"),
    ("blade*|knife|knives|cutter*", "blade"),
    ("die|dies|mould*|mold*|punch*", "die or mould"),
    ("insert*|drill*|tool*", "cutting tool"),
    ("film", "film"),
    ("label*", "labels"),
    ("caps|cap", "caps"),
    ("carton*", "cartons"),
    ("preform*", "preforms"),
    ("coil*", "coil"),
    ("resin*", "resin"),
    ("forklift*", "forklift"),
)


def _pattern(phrase: str) -> re.Pattern[str]:
    words = [
        re.escape(word[:-1]) + r"\w*" if word.endswith("*") else re.escape(word)
        for word in phrase.lower().split()
    ]
    return re.compile(r"(?<![\w-])" + r"[\s,]+".join(words) + r"(?![\w-])")


_COMPONENTS = tuple(
    (tuple(_pattern(option) for option in options.split("|")), name) for options, name in COMPONENTS
)
_DENIED = re.compile(r"\bnot (?:a |an |the )?\w+")


def component_of(note: str) -> str:
    text = note.lower()
    for patterns, name in _COMPONENTS:
        if any(p.search(text) for p in patterns):
            return name
    return ""


class CauseReader(Protocol):
    def read(self, stops: Sequence[Stop]) -> dict[str, Grouped]:
        """What each stop was, by stop id. Every stop gets an answer, even if it is unknown."""
        ...


class RuleReader:
    """The default reader. The plant's own words, from plant.toml, come on top of the list."""

    def __init__(self, vocabulary: Mapping[Cause, Sequence[str]] | None = None) -> None:
        extra = vocabulary or {}
        self._phrases = {
            cause: [(p, _pattern(p)) for p in (*phrases, *extra.get(cause, ()))]
            for cause, phrases in PHRASES.items()
        }

    def read_note(self, note: str) -> Grouped:
        text = _DENIED.sub(" ", note.lower())
        scores: dict[Cause, int] = {}
        best: dict[Cause, str] = {}
        for cause, phrases in self._phrases.items():
            hits = [(len(p.split()), p) for p, pattern in phrases if pattern.search(text)]
            if hits:
                top = max(hits)
                scores[cause], best[cause] = top[0], top[1].replace("*", "")
        if not scores:
            return Grouped(Cause.UNKNOWN, "", "rules")
        highest = max(scores.values())
        winners = [cause for cause, score in scores.items() if score == highest]
        if len(winners) > 1:
            clash = " or ".join(sorted(w.label.lower() for w in winners))
            return Grouped(Cause.UNKNOWN, "", "rules", f"could be {clash}")
        return Grouped(winners[0], component_of(note), "rules", best[winners[0]])

    def read(self, stops: Sequence[Stop]) -> dict[str, Grouped]:
        return {stop.id: self.read_note(stop.note) for stop in stops}
