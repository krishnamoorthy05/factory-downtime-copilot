import json
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest
from openai import OpenAI

from downtime.ai import AIReader, reader_from_environment
from downtime.models import Cause, Stop

STOPS = [
    Stop("A", "M", datetime(2026, 6, 1), None, "bering gone"),
    Stop("B", "M", datetime(2026, 6, 1), None, "sensor dirty"),
    Stop("C", "M", datetime(2026, 6, 1), None, ""),
]


class Client:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []
        self.responses = self

    def create(self, **request):
        self.calls.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(output_text=answer)


def answer(*rows):
    return json.dumps(
        {"notes": [dict(zip(("number", "cause", "part"), r, strict=True)) for r in rows]}
    )


def test_the_model_reads_notes_and_known_parts_keep_their_name():
    client = Client(answer((1, "mechanical", "Bearings"), (2, "electrical", "eye")))
    reader = AIReader(client, "some-model")
    read = reader.read(STOPS)
    assert (read["A"].cause, read["A"].component, read["A"].by) == (
        Cause.MECHANICAL,
        "bearing",
        "ai",
    )
    assert read["B"].component == "sensor"
    assert read["C"].cause is Cause.UNKNOWN
    assert reader.problems == []


def test_only_note_text_is_sent_and_nothing_is_stored():
    client = Client(answer((1, "mechanical", ""), (2, "electrical", "")))
    AIReader(client, "some-model").read(STOPS)
    (request,) = client.calls
    assert json.loads(request["input"]) == [
        {"number": 1, "note": "bering gone"},
        {"number": 2, "note": "sensor dirty"},
    ]
    assert request["store"] is False
    assert request["text"]["format"]["strict"] is True


@pytest.mark.parametrize(
    "bad", [RuntimeError("down"), "not json", answer((1, "gremlins", "")), '{"notes": 3}']
)
def test_rules_take_over_when_the_service_fails(bad):
    reader = AIReader(Client(bad), "some-model")
    read = reader.read(STOPS)
    assert read["B"].cause is Cause.ELECTRICAL
    assert read["B"].by == "rules"
    assert len(reader.problems) == 1


def test_numbers_that_were_never_sent_or_come_twice_are_ignored():
    client = Client(answer((9, "quality", ""), (2, "tooling", ""), (2, "quality", "")))
    reader = AIReader(client, "some-model")
    read = reader.read(STOPS)
    assert read["B"].cause is Cause.TOOLING
    assert read["A"].by == "rules"
    assert "skipped 1 notes" in reader.problems[0]


def test_long_logs_go_in_parts():
    client = Client(answer((1, "mechanical", "")), answer((1, "electrical", "")))
    assert AIReader(client, "m", batch=1).read(STOPS)["B"].cause is Cause.ELECTRICAL
    assert len(client.calls) == 2


def test_settings():
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        reader_from_environment({}, {})
    with pytest.raises(RuntimeError, match="AZURE_OPENAI_API_KEY"):
        reader_from_environment({}, {"AZURE_OPENAI_ENDPOINT": "https://x", "OPENAI_API_KEY": "k"})
    azure = {
        "DOWNTIME_AI_MODEL": "m",
        "AZURE_OPENAI_ENDPOINT": "https://x.example/",
        "AZURE_OPENAI_API_KEY": "k",
    }
    assert (
        str(reader_from_environment({}, azure)._client.base_url) == "https://x.example/openai/v1/"
    )
    plain = {"DOWNTIME_AI_MODEL": "m", "OPENAI_API_KEY": "k"}
    assert reader_from_environment({}, plain)._model == "m"


def test_the_real_client_sends_the_request_and_reads_the_answer():
    seen = []

    def serve(request):
        seen.append((str(request.url), json.loads(request.content)))
        text = answer((1, "mechanical", ""), (2, "electrical", ""))
        content = [{"type": "output_text", "text": text, "annotations": []}]
        message = {"id": "m", "type": "message", "role": "assistant", "status": "completed"}
        body = {"id": "r", "object": "response", "created_at": 0, "model": "m", "tools": []}
        output = [{**message, "content": content}]
        return httpx.Response(200, json={**body, "status": "completed", "output": output})

    http = httpx.Client(transport=httpx.MockTransport(serve))
    client = OpenAI(api_key="k", base_url="https://x.example/openai/v1/", http_client=http)
    reader = AIReader(client, "some-model")
    assert reader.read(STOPS)["A"].by == "ai"
    assert reader.problems == []
    url, body = seen[0]
    assert url == "https://x.example/openai/v1/responses"
    assert body["text"]["format"]["name"] == "downtime_causes"
