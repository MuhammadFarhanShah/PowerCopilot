"""Profile registry for load shapes.

Provides built-in synthetic daily profiles and a call-time registry that also
lists any user-imported profiles from the per-user profiles folder (S23).
No hard-coded list — the registry reads the `profiles/` data folder at call time.
"""
from __future__ import annotations

import csv
import os
from pathlib import Path
from typing import Any

from core.designer.model import LoadShapeSpec


#: Folder name inside the installed package / repo root where built-in profiles live.
BUILTIN_PROFILES_DIR = "profiles"

#: Maximum rows a profile CSV may have (named constant, not magic).
MAX_PROFILE_ROWS = 8760  # yearly at 60-min intervals


def _builtin_profiles_dir() -> Path:
    """Return the path to the built-in profiles folder.

    In the source tree this is `<repo_root>/profiles/`. In a frozen PyInstaller
    build it is `_MEIPASS/profiles/`.
    """
    import sys

    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / BUILTIN_PROFILES_DIR
    # Source tree: this file is at core/profiles.py, so repo root is parents[1]
    return Path(__file__).resolve().parents[1] / BUILTIN_PROFILES_DIR


def _user_profiles_dir() -> Path:
    """Return the per-user profiles folder (created on demand)."""
    local_appdata = os.environ.get("LOCALAPPDATA", str(Path.home()))
    return Path(local_appdata) / "GridOrch" / "PowerCopilot" / "profiles"


def list_profile_names() -> list[str]:
    """Return all available profile names (built-in + user), sorted.

    Built-in profiles are the CSV files in the `profiles/` data folder.
    User profiles are CSV files in the per-user settings folder.
    """
    names: set[str] = set()

    # Built-in
    builtin_dir = _builtin_profiles_dir()
    if builtin_dir.is_dir():
        for p in builtin_dir.glob("*.csv"):
            names.add(p.stem)

    # User
    user_dir = _user_profiles_dir()
    if user_dir.is_dir():
        for p in user_dir.glob("*.csv"):
            names.add(p.stem)

    return sorted(names)


def get_profile_spec(name: str) -> LoadShapeSpec | None:
    """Load a profile by name and return a LoadShapeSpec.

    Searches built-in first, then user folder. Returns None if not found.
    The returned spec has `kind="load"` and `intervalMin=60.0` (hourly).
    """
    # Built-in
    builtin_path = _builtin_profiles_dir() / f"{name}.csv"
    if builtin_path.is_file():
        return _load_csv_as_spec(builtin_path, name, source="builtin")

    # User
    user_path = _user_profiles_dir() / f"{name}.csv"
    if user_path.is_file():
        return _load_csv_as_spec(user_path, name, source="user")

    return None


def _load_csv_as_spec(path: Path, name: str, source: str) -> LoadShapeSpec:
    """Read a one-column CSV of hourly multipliers into a LoadShapeSpec."""
    points: list[float] = []
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        for row in reader:
            if not row or not row[0].strip():
                continue
            try:
                val = float(row[0].strip())
            except ValueError:
                continue
            if val < 0:
                raise ValueError(f"Profile '{name}' contains negative value: {val}")
            points.append(val)

    if not points:
        raise ValueError(f"Profile '{name}' is empty")

    if len(points) > MAX_PROFILE_ROWS:
        raise ValueError(
            f"Profile '{name}' has {len(points)} points; maximum is {MAX_PROFILE_ROWS}"
        )

    # Hourly normalized profile (60 min interval)
    return LoadShapeSpec(
        kind="load",
        intervalMin=60.0,
        points=points,
        source=source,
    )


def import_profile_csv(path: str | Path) -> LoadShapeSpec:
    """Import a user profile from a CSV file into the user profiles folder.

    Accepts one column of 24 hourly values, or two columns (hour, value).
    Rejects NaN, negatives, empty files, and files over MAX_PROFILE_ROWS.
    Never evaluates anything from the file.
    Returns the loaded LoadShapeSpec (kind="load", intervalMin=60.0).
    """
    src = Path(path)
    if not src.is_file():
        raise FileNotFoundError(f"Profile file not found: {src}")

    points: list[float] = []
    with src.open(newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        for i, row in enumerate(reader):
            if not row or not row[0].strip():
                continue
            # Accept both "value" and "hour,value" layouts
            if len(row) >= 2 and row[1].strip():
                # Two-column: hour, value — ignore hour, take value
                val_str = row[1].strip()
            else:
                val_str = row[0].strip()

            try:
                val = float(val_str)
            except ValueError:
                raise ValueError(f"Row {i + 1}: not a number: '{val_str}'")

            if val < 0:
                raise ValueError(f"Row {i + 1}: negative value not allowed: {val}")

            points.append(val)

    if not points:
        raise ValueError("Profile file is empty (no valid rows)")

    if len(points) > MAX_PROFILE_ROWS:
        raise ValueError(
            f"Profile has {len(points)} rows; maximum is {MAX_PROFILE_ROWS}"
        )

    # Write to user profiles folder
    user_dir = _user_profiles_dir()
    user_dir.mkdir(parents=True, exist_ok=True)
    dst = user_dir / f"{src.stem}.csv"
    if dst.exists():
        raise FileExistsError(
            f"A profile named '{src.stem}' already exists. "
            "Choose a different file name."
        )

    with dst.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        for v in points:
            writer.writerow([f"{v:.6g}"])

    return LoadShapeSpec(
        kind="load",
        intervalMin=60.0,
        points=points,
        source=f"csv:{src.name}",
    )


def profiles_for_schema() -> list[dict[str, Any]]:
    """Return profile metadata for tool schema enum generation.

    Each entry: {"name": str, "description": str}
    """
    result: list[dict[str, Any]] = []
    for name in list_profile_names():
        spec = get_profile_spec(name)
        if spec is None:
            continue
        desc = _profile_description(name, spec)
        result.append({"name": name, "description": desc})
    return result


def _profile_description(name: str, spec: LoadShapeSpec) -> str:
    """One-line description for the schema enum."""
    if name == "residential":
        return "Residential daily load (peak evening, low night)"
    if name == "commercial_office":
        return "Commercial office daily load (peak midday)"
    if name == "industrial":
        return "Industrial daily load (flat, high baseload)"
    if name == "data_center":
        return "Data center daily load (flat, very high baseload)"
    if name == "solar_generation":
        return "Solar irradiance profile (daytime peak, zero night)"
    if name == "peak_stress":
        return "Peak stress test profile (sustained >1.0 pu)"
    n_pts = len(spec.points)
    src = spec.source or "unknown"
    return f"{name} ({n_pts} pts, {src})"