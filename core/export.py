"""Serialization of feeder data currently loaded by the application."""
from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from core.models import CircuitData


def _json_value(value: Any) -> Any:
    if is_dataclass(value):
        return {key: _json_value(item) for key, item in asdict(value).items()}
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def circuit_to_export(data: CircuitData, source_path: str = "",
                      coordinates: dict[str, tuple[float, float]] | None = None) -> dict[str, Any]:
    """Return every value currently held by the viewer for a loaded feeder."""
    payload = _json_value(data)
    payload["export_metadata"] = {
        "format": "Circuit Viewer loaded feeder export",
        "source_path": source_path,
        "source_file": Path(source_path).name if source_path else "",
        "data_origin": "Application CircuitData after loading and solving",
        "note": "This export contains data held by the viewer; it is not a reread of the circuits folder.",
    }
    payload["resolved_coordinates"] = {
        name: {"x": float(point[0]), "y": float(point[1])}
        for name, point in (coordinates or {}).items()
    }
    payload["counts"] = {
        "buses": len(data.buses),
        "elements": len(data.elements),
        "definitions": sum(len(items) for items in data.definitions.values()),
        "classes": {class_name: len(data.elements_of(class_name))
                    for class_name in sorted(set(element.class_name for element in data.elements))},
    }
    return payload


def write_circuit_export(data: CircuitData, output_path: str | Path,
                         source_path: str = "",
                         coordinates: dict[str, tuple[float, float]] | None = None) -> None:
    """Write the loaded feeder as UTF-8, indented JSON for external analysis."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(circuit_to_export(data, source_path, coordinates),
                               indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")
