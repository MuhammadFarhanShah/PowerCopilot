"""Export AI skill reports and QSTS results as files (GUI feature, no LLM).

S22: the paper's Results Export category, kept as a plain GUI feature.
Nothing here is an LLM tool - the AI never calls these functions; the
dock's File > Export actions do. Qt-free by the repo invariant: these
functions describe the text, the GUI writes it to the path the user
picked. Every value is HTML-escaped on the HTML path so a report that
quotes an element name can never grow a tag.
"""
from __future__ import annotations

import csv
import html
import io
import json
from dataclasses import asdict
from typing import Any

# One JSON normalization for every export in the app (core/export.py
# has written feeder JSON since before the AI track; the report export
# reuses it rather than growing a second copy of the same rules).
from core.export import _json_value
from core.qsts_store import QstsResultStore
from core.skills.base import SkillReport


def _report_dict(report: SkillReport | dict[str, Any]) -> dict[str, Any]:
    """The report as a plain dict, whichever shape the caller holds.

    The dock keeps the envelope's ``data``, which is already a dict
    (``asdict`` of the SkillReport, or the study summary the
    daily_voltage_study gateway exposes); a caller that holds the
    SkillReport object itself converts it here.
    """
    if isinstance(report, SkillReport):
        return asdict(report)
    return dict(report)


def skill_report_to_json(report: SkillReport | dict[str, Any]) -> str:
    """A skill report as indented UTF-8 JSON (File > Export, JSON)."""
    payload = _json_value(_report_dict(report))
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def _html_text(value: Any) -> str:
    """One escaped, self-contained HTML fragment for any report value."""
    if isinstance(value, dict):
        rows = "".join(
            "<dt>{key}</dt><dd>{item}</dd>".format(
                key=html.escape(str(item_key), quote=True),
                item=_html_text(item_value),
            )
            for item_key, item_value in value.items()
        )
        return f"<dl>{rows}</dl>"
    if isinstance(value, (list, tuple)):
        items = "".join(f"<li>{_html_text(item)}</li>" for item in value)
        return f"<ol>{items}</ol>"
    return (
        "<span>"
        + html.escape("" if value is None else str(value), quote=True)
        + "</span>"
    )


#: Inline stylesheet, embedded in every export so the file opens the
#: same on any machine with no assets beside it (S22: self-contained).
_HTML_CSS = """\
body { font-family: sans-serif; margin: 2em; color: #222; }
h1 { font-size: 1.4em; }
h2 { font-size: 1.1em; margin-top: 1.4em;
     border-bottom: 1px solid #ccc; }
dl { display: grid; grid-template-columns: max-content auto;
     gap: 2px 1em; }
dt { font-weight: bold; }
dd { margin: 0; }
ol { padding-left: 1.6em; }
"""


def skill_report_to_html(report: SkillReport | dict[str, Any]) -> str:
    """A skill report as one self-contained HTML file (File > Export, HTML).

    Inline CSS, no external assets, and every value HTML-escaped: the
    report may quote element names and recommendations that contain
    ``<``, ``&`` or quotes, and none of them may become markup.
    """
    data = _report_dict(report)
    body = ["<h1>AI skill report</h1>"]
    for key, value in data.items():
        body.append(f"<h2>{html.escape(str(key), quote=True)}</h2>")
        body.append(_html_text(value))
    return "\n".join(
        (
            "<!DOCTYPE html>",
            "<html>",
            "<head>",
            '<meta charset="utf-8">',
            "<title>AI skill report</title>",
            "<style>",
            _HTML_CSS,
            "</style>",
            "</head>",
            "<body>",
            *body,
            "</body>",
            "</html>",
            "",
        )
    )


def _series_cell(series: Any, index: int) -> Any:
    """The index-th value of a step series, or "" when the series is short."""
    if isinstance(series, (list, tuple)) and index < len(series):
        return series[index]
    return ""


def qsts_to_csv(store: QstsResultStore) -> str:
    """The stored time-series result as CSV (File > Export, QSTS CSV).

    One row per step: hour, whole-circuit kW and losses, then one
    column per bus holding its worst phase voltage at that step (the
    same per-bus series ``solve_timeseries`` records). Bus columns are
    sorted by name so two exports of the same run are byte-identical.

    Raises ValueError with a plain-words message when the store holds
    no result - the export action is disabled in that state, but a
    caller that reaches in anyway is told what to do instead of getting
    an empty file.
    """
    if store is None or not store.has_result:
        raise ValueError(
            "No QSTS result is stored. Run the daily voltage study first.")
    result = store.result or {}
    data = result.get("data") if isinstance(result, dict) else None
    if not isinstance(data, dict):
        raise ValueError(
            "The stored QSTS result has no data. Run the daily voltage "
            "study again.")
    times = data.get("time") or []
    totals = data.get("totals") or {}
    bus_voltages = data.get("bus_voltages") or {}
    bus_names = sorted(bus_voltages)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["hour", "total_kw", "loss_kw", *bus_names])
    for index, hour in enumerate(times):
        writer.writerow(
            [
                hour,
                _series_cell(totals.get("kw"), index),
                _series_cell(totals.get("lossKw"), index),
                *(_series_cell(bus_voltages[bus], index) for bus in bus_names),
            ]
        )
    return output.getvalue()
