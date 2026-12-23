import json
from datetime import datetime, timedelta

import httpx
import pytest

from downtime import cli
from downtime.evaluation import blind_notes, score_notes, score_sensors
from downtime.models import (
    Anomaly,
    Cause,
    CauseGroup,
    EarlyWarning,
    MachineStats,
    Shift,
    ShiftReport,
    Stop,
)
from downtime.report import minutes_text, to_html, to_text
from downtime.synthetic import make_world
from downtime.teams import MAX_ROWS, TeamsError, build_card, payload, post

NOW = datetime(2026, 6, 5, 8)
NASTY = '<script>alert(1)</script> [click](https://bad.example) "*bold*"'
STOP = Stop("A", "M1", NOW, None, NASTY)
ANOMALY = Anomaly("M1", "vibration", NOW, NOW, NOW, 2.0, 3.0)


def full_report(**changes):
    group = CauseGroup("M1", Cause.UNKNOWN, "", 75, (STOP,))
    values = {
        "plant": "Plant <1>",
        "shift": Shift("Day", NOW, NOW + timedelta(hours=8)),
        "machines": (MachineStats("M1", 0, 75, 0.84, 1, 30.0),),
        "groups": (group, CauseGroup("M1", Cause.CHANGEOVER, "", 20, (STOP,))),
        "warnings": (EarlyWarning(ANOMALY, STOP, timedelta(hours=2)),),
        "open_anomalies": (ANOMALY, Anomaly("M1", "flow", NOW, NOW, NOW, 0.0, 3.0)),
        "still_down": (STOP,),
        "repeats": (group,),
        "notes": ("The AI service failed.",),
    }
    return ShiftReport(**{**values, **changes})


def test_text_has_every_section():
    text = to_text(full_report())
    for part in (
        "1 h 15 min of unplanned downtime",
        "Needs a person to read it",
        "Still down",
        "2 h 00 min before the stop",
        "vibration rose 50%",
        "flow changed",
        "three or more stops",
        "The AI service failed.",
        "(planned)",
    ):
        assert part in text


def test_an_empty_shift_reads_well():
    empty = full_report(
        machines=(MachineStats("M1", 0, 0, 1.0, 0, None),),
        groups=(), warnings=(), open_anomalies=(), still_down=(), repeats=(), notes=(),
    )  # fmt: skip
    assert "No unplanned downtime." in to_text(empty)
    assert "Nothing was logged." in to_text(empty)
    assert "Nothing was logged." in to_html(empty)
    assert len(build_card(empty)["body"]) == 3


def test_notes_cannot_put_code_in_the_page():
    page = to_html(full_report())
    assert "<script>" not in page
    assert "&lt;script&gt;" in page


def test_notes_cannot_put_a_link_in_the_card():
    card = json.dumps(build_card(full_report()))
    assert "](" not in card
    assert "<script>" not in card
    assert "https://bad.example" in card


def test_long_lists_are_cut_in_the_card():
    card = json.dumps(build_card(full_report(open_anomalies=(ANOMALY,) * (MAX_ROWS + 3))))
    assert "And 3 more." in card


def test_minutes():
    assert [minutes_text(m) for m in (0, 59.4, 59.6, 125)] == [
        "0 min", "59 min", "1 h 00 min", "2 h 05 min",
    ]  # fmt: skip


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_post_sends_the_card():
    seen = []

    def accept(request):
        seen.append(json.loads(request.content))
        return httpx.Response(202)

    post(full_report(), "https://hook.example/secret", client(accept))
    assert seen == [payload(full_report())]


def test_a_failed_post_never_shows_the_address():
    def refuse(request):
        return httpx.Response(400, text="https://hook.example/secret")

    def unplug(request):
        raise httpx.ConnectError("https://hook.example/secret")

    for handler in (refuse, unplug):
        with pytest.raises(TeamsError) as error:
            post(full_report(), "https://hook.example/secret", client(handler))
        assert "secret" not in str(error.value)
    with pytest.raises(TeamsError, match="https"):
        post(full_report(), "http://hook.example", client(refuse))


def test_command_line_from_sample_to_teams_message(tmp_path, capsys, monkeypatch):
    plant = tmp_path / "plant"
    assert cli.main(["sample", str(plant), "--seed", "7"]) == 0
    page = tmp_path / "out" / "shift.html"
    assert cli.main(["report", str(plant), "--html", str(page), "--dry-run"]) == 0
    assert "application/vnd.microsoft.card.adaptive" in capsys.readouterr().out
    assert page.read_text(encoding="utf-8").startswith("<!doctype html>")
    monkeypatch.delenv("DOWNTIME_TEAMS_WEBHOOK", raising=False)
    monkeypatch.delenv("DOWNTIME_AI_MODEL", raising=False)
    assert cli.main(["report", str(plant), "--at", "2026-06-08T10:00", "--teams"]) == 1
    assert "DOWNTIME_TEAMS_WEBHOOK" in capsys.readouterr().err
    assert cli.main(["report", str(plant), "--ai"]) == 1
    assert "DOWNTIME_AI_MODEL" in capsys.readouterr().err
    monkeypatch.setenv("DOWNTIME_TEAMS_WEBHOOK", "https://hook.example/secret")
    monkeypatch.setattr(cli, "post", lambda report, url, client: None)
    assert cli.main(["report", str(plant), "--teams"]) == 0
    assert "Posted to Teams." in capsys.readouterr().out
    assert cli.main(["report", str(tmp_path)]) == 1


def test_made_up_plants_are_repeatable():
    assert make_world(3) == make_world(3)
    assert make_world(3) != make_world(4)


def test_detector_stays_useful_on_its_tuning_plants():
    score = score_sensors(range(1, 6))
    assert score.warned / score.faults > 0.7
    assert score.false_alarms / score.machine_weeks < 1


def test_every_blind_note_gets_an_answer():
    score = score_notes()
    assert score.notes == len(blind_notes()) == 100
    assert score.right + score.left_to_a_person + score.wrong == score.notes
