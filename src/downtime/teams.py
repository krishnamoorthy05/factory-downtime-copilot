"""Posts the shift summary to a Teams channel through a Workflows webhook."""

from __future__ import annotations

import re
from typing import Any

import httpx

from .models import ShiftReport
from .report import anomaly_text, group_title, headline, minutes_text, warning_text

MAX_ROWS = 6


class TeamsError(RuntimeError):
    pass


def _plain(text: str) -> str:
    """Cards read Markdown, so a note must not be able to add a link or formatting to one."""
    text = text.translate(str.maketrans("[]_", "() "))
    return " ".join(re.sub(r"[\\`*#~<>|]", "", text).split())


def _block(text: str, **style: Any) -> dict[str, Any]:
    return {"type": "TextBlock", "text": text, "wrap": True, **style}


def _list(title: str, items: list[str]) -> list[dict[str, Any]]:
    if not items:
        return []
    shown = [_block("- " + _plain(i), spacing="Small") for i in items[:MAX_ROWS]]
    if len(items) > MAX_ROWS:
        shown.append(_block(f"And {len(items) - MAX_ROWS} more.", isSubtle=True, spacing="Small"))
    return [_block(title, weight="Bolder", spacing="Medium"), *shown]


def build_card(report: ShiftReport) -> dict[str, Any]:
    s = report.shift
    unplanned = [g for g in report.groups if not g.cause.planned]
    planned = report.planned_minutes
    return {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.5",
        "body": [
            _block(_plain(f"{report.plant}: {s.name} shift"), size="Large", weight="Bolder"),
            _block(f"{s.start:%d %b %Y %H:%M} to {s.end:%H:%M}", isSubtle=True, spacing="None"),
            _block(_plain(headline(report))),
            *_list(
                "Still down",
                [f"{d.machine} since {d.start:%d %b %H:%M}" for d in report.still_down],
            ),
            *_list(
                "Lost time by cause",
                [f"{group_title(g)}, {minutes_text(g.minutes)}" for g in unplanned],
            ),
            *_list("Signs before a stop", [warning_text(w) for w in report.warnings]),
            *_list("Odd readings to check", [anomaly_text(a) for a in report.open_anomalies]),
            *_list(
                "Same part again this week",
                [f"{group_title(g)}, {len(g.stops)} stops" for g in report.repeats],
            ),
            *(
                [_block(f"Planned stops: {minutes_text(planned)}.", isSubtle=True)]
                if planned
                else []
            ),
            *[_block(_plain(note), isSubtle=True) for note in report.notes],
        ],
    }


def payload(report: ShiftReport) -> dict[str, Any]:
    return {
        "type": "message",
        "attachments": [
            {
                "contentType": "application/vnd.microsoft.card.adaptive",
                "contentUrl": None,
                "content": build_card(report),
            }
        ],
    }


def post(report: ShiftReport, webhook_url: str, client: httpx.Client) -> None:
    if not webhook_url.startswith("https://"):
        raise TeamsError("DOWNTIME_TEAMS_WEBHOOK must be an https address")
    try:
        response = client.post(webhook_url, json=payload(report))
    except httpx.HTTPError as error:
        # The address is a secret, and httpx puts it in some messages.
        raise TeamsError(f"Could not reach Teams ({type(error).__name__})") from None
    if response.status_code >= 300:
        raise TeamsError(f"Teams answered HTTP {response.status_code}")
