"""Writes the shift report as plain text and as a small web page."""

from __future__ import annotations

from datetime import timedelta
from html import escape

from .models import Anomaly, Cause, CauseGroup, EarlyWarning, ShiftReport, Stop


def minutes_text(minutes: float) -> str:
    whole = round(minutes)
    return f"{whole} min" if whole < 60 else f"{whole // 60} h {whole % 60:02d} min"


def group_title(group: CauseGroup) -> str:
    what = group.cause.label if group.cause is not Cause.UNKNOWN else "Needs a person to read it"
    return f"{group.machine}: {what}" + (f", {group.component}" if group.component else "")


def anomaly_text(anomaly: Anomaly) -> str:
    change = anomaly.change_percent
    moved = (
        "changed" if change is None else f"{'rose' if change > 0 else 'fell'} {abs(change):.0f}%"
    )
    return (
        f"{anomaly.machine}: {anomaly.sensor} {moved} "
        f"(usual {anomaly.usual:.3g}, reached {anomaly.peak:.3g}) "
        f"from {anomaly.detected:%d %b %H:%M}"
    )


def warning_text(warning: EarlyWarning) -> str:
    a, change = warning.anomaly, warning.anomaly.change_percent
    moved = (
        "changed" if change is None else f"{'rose' if change > 0 else 'fell'} {abs(change):.0f}%"
    )
    lead = minutes_text(warning.lead / timedelta(minutes=1))
    return (
        f"{a.machine}: {a.sensor} {moved}, {lead} before the stop at "
        f"{warning.stop.start:%H:%M} ({warning.stop.note or 'no note'})"
    )


def headline(report: ShiftReport) -> str:
    if report.unplanned_minutes < 0.5:
        return "No unplanned downtime."
    worst = next(g for g in report.groups if not g.cause.planned)
    return (
        f"{minutes_text(report.unplanned_minutes)} of unplanned downtime. "
        f"The most went to {group_title(worst)} ({minutes_text(worst.minutes)})."
    )


def _down(stop: Stop) -> str:
    return f"{stop.machine}: since {stop.start:%d %b %H:%M} ({stop.note or 'no note'})"


def _sections(report: ShiftReport) -> list[tuple[str, list[str]]]:
    """Every list in the report, without the empty ones."""
    sections = [
        ("Still down", [_down(s) for s in report.still_down]),
        (
            "Signs before a stop (these came first, which does not prove the cause)",
            [warning_text(w) for w in report.warnings],
        ),
        ("Odd readings to check", [anomaly_text(a) for a in report.open_anomalies]),
        (
            "Same part, three or more stops in seven days",
            [
                f"{group_title(g)}: {len(g.stops)} stops, {minutes_text(g.minutes)}"
                for g in report.repeats
            ],
        ),
        ("About this report", list(report.notes)),
    ]
    return [(title, lines) for title, lines in sections if lines]


def _title(report: ShiftReport) -> str:
    s = report.shift
    return f"{report.plant}: {s.name} shift, {s.start:%d %b %Y %H:%M} to {s.end:%H:%M}"


def to_text(report: ShiftReport) -> str:
    lines = [_title(report), headline(report), "", "Lost time by cause"]
    for g in report.groups:
        planned = " (planned)" if g.cause.planned else ""
        count = f"{len(g.stops)} stop{'s' if len(g.stops) > 1 else ''}"
        lines.append(f"  {minutes_text(g.minutes):>12}  {group_title(g)}{planned}, {count}")
        if g.cause is Cause.UNKNOWN:
            lines += [f'{"":16}"{s.note}"' for s in g.stops if s.note]
    if not report.groups:
        lines.append("  Nothing was logged.")
    lines += ["", "Machines"]
    for m in report.machines:
        repair = "" if m.mttr_minutes is None else f", mean repair {minutes_text(m.mttr_minutes)}"
        lines.append(
            f"  {m.machine:<14} {m.availability:6.1%} available, "
            f"{m.failures} breakdown{'' if m.failures == 1 else 's'}{repair}"
        )
    for title, items in _sections(report):
        lines += ["", title, *(f"  {item}" for item in items)]
    return "\n".join(lines) + "\n"


_STYLE = """
:root{color-scheme:light dark;--ink:#1d2733;--soft:#5b6875;--line:#d9dfe5;--bar:#c2410c;
--plan:#64748b;--page:#fff}
@media(prefers-color-scheme:dark){:root{--ink:#e8edf2;--soft:#9fb0c0;--line:#33404d;
--bar:#fb923c;--plan:#94a3b8;--page:#12181f}}
body{font:16px/1.5 system-ui,sans-serif;color:var(--ink);background:var(--page);
max-width:46rem;margin:2rem auto;padding:0 1rem}
h1{font-size:1.4rem;margin-bottom:.2rem}h2{font-size:1.05rem;margin-top:2rem}
p.lead{color:var(--soft);margin-top:0}
.row{display:grid;grid-template-columns:1fr 6rem;gap:0 1rem;margin:.6rem 0}
.row b{font-weight:600}.row span{text-align:right;font-variant-numeric:tabular-nums}
.bar{grid-column:1/-1;height:.5rem;border-radius:.25rem;background:var(--bar)}
.plan .bar{background:var(--plan)}small{color:var(--soft)}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:.35rem .5rem .35rem 0;
border-bottom:1px solid var(--line)}
"""


def to_html(report: ShiftReport) -> str:
    """One self-contained page. Everything from the log is escaped."""
    longest = max((g.minutes for g in report.groups), default=0) or 1
    rows = "".join(
        f'<div class="row{" plan" if g.cause.planned else ""}"><b>{escape(group_title(g))}</b>'
        f"<span>{minutes_text(g.minutes)}</span>"
        f'<div class="bar" style="width:{max(1, g.minutes / longest * 100):.0f}%"></div>'
        f"<small>{escape('; '.join(s.note or 'no note' for s in g.stops))}</small></div>"
        for g in report.groups
    )
    machines = "".join(
        f"<tr><td>{escape(m.machine)}</td><td>{m.availability:.1%}</td><td>{m.failures}</td>"
        f"<td>{'' if m.mttr_minutes is None else minutes_text(m.mttr_minutes)}</td></tr>"
        for m in report.machines
    )
    lists = "".join(
        f"<h2>{escape(title)}</h2><ul>{''.join(f'<li>{escape(i)}</li>' for i in items)}</ul>"
        for title, items in _sections(report)
    )
    title = escape(_title(report))
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{title}</title>'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<style>{_STYLE}</style></head><body><h1>{title}</h1>"
        f'<p class="lead">{escape(headline(report))}</p><h2>Lost time by cause</h2>'
        f"{rows or '<p>Nothing was logged.</p>'}<h2>Machines</h2><table><tr><th>Machine</th>"
        f"<th>Available</th><th>Breakdowns</th><th>Mean repair</th></tr>{machines}</table>"
        f"{lists}</body></html>\n"
    )
