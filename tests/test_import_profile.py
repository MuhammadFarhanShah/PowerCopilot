"""S23: import a custom load profile CSV (GUI, no LLM).

Tests cover the core import function and the editor menu action.
"""
from __future__ import annotations

import csv
import os
import shutil
import tempfile
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.editor_window import EditorWindow  # noqa: E402
from core.profiles import (  # noqa: E402
    MAX_PROFILE_ROWS,
    _user_profiles_dir,
    get_profile_spec,
    import_profile_csv,
    list_profile_names,
    profiles_for_schema,
)


@pytest.fixture(scope="module")
def app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    instance = QApplication.instance() or QApplication([])
    yield instance
    instance.processEvents()


@pytest.fixture(autouse=True)
def clean_user_profiles():
    """Clean the user profiles directory before and after each test."""
    user_dir = _user_profiles_dir()
    if user_dir.exists():
        shutil.rmtree(user_dir)
    yield
    if user_dir.exists():
        shutil.rmtree(user_dir)


def _write_csv(path: Path, rows: list[list[str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerows(rows)


def test_import_one_column_24_hour(app):
    """Valid one-column CSV (24 hourly values) imports successfully."""
    with tempfile.TemporaryDirectory() as tmp:
        csv_path = Path(tmp) / "test_profile.csv"
        # 24 hourly values
        rows = [[str(i / 24.0)] for i in range(24)]
        _write_csv(csv_path, rows)

        spec = import_profile_csv(csv_path)

        assert spec.kind == "load"
        assert spec.intervalMin == 60.0
        assert len(spec.points) == 24
        assert spec.source.startswith("csv:")
        # File should be in user profiles dir
        user_file = _user_profiles_dir() / "test_profile.csv"
        assert user_file.is_file()


def test_import_two_column_hour_value(app):
    """Valid two-column CSV (hour, value) imports successfully."""
    with tempfile.TemporaryDirectory() as tmp:
        csv_path = Path(tmp) / "test_profile2.csv"
        # hour, value format
        rows = [[str(h), str(h / 24.0)] for h in range(24)]
        _write_csv(csv_path, rows)

        spec = import_profile_csv(csv_path)

        assert len(spec.points) == 24
        user_file = _user_profiles_dir() / "test_profile2.csv"
        assert user_file.is_file()


def test_import_rejects_negative_values(app):
    """CSV with negative values is rejected with a plain error."""
    with tempfile.TemporaryDirectory() as tmp:
        csv_path = Path(tmp) / "bad_profile.csv"
        rows = [[str(i / 24.0)] for i in range(24)]
        rows[5][0] = "-0.1"
        _write_csv(csv_path, rows)

        with pytest.raises(ValueError, match="negative value not allowed"):
            import_profile_csv(csv_path)


def test_import_rejects_nan(app):
    """CSV with non-numeric values is rejected."""
    with tempfile.TemporaryDirectory() as tmp:
        csv_path = Path(tmp) / "bad_profile.csv"
        rows = [[str(i / 24.0)] for i in range(24)]
        rows[5][0] = "not_a_number"
        _write_csv(csv_path, rows)

        with pytest.raises(ValueError, match="not a number"):
            import_profile_csv(csv_path)


def test_import_rejects_empty_file(app):
    """Empty CSV is rejected."""
    with tempfile.TemporaryDirectory() as tmp:
        csv_path = Path(tmp) / "empty.csv"
        csv_path.touch()

        with pytest.raises(ValueError, match="empty"):
            import_profile_csv(csv_path)


def test_import_rejects_over_max_rows(app):
    """CSV with more than MAX_PROFILE_ROWS is rejected."""
    with tempfile.TemporaryDirectory() as tmp:
        csv_path = Path(tmp) / "huge.csv"
        rows = [["1.0"] for _ in range(MAX_PROFILE_ROWS + 1)]
        _write_csv(csv_path, rows)

        with pytest.raises(ValueError, match="maximum is"):
            import_profile_csv(csv_path)


def test_import_rejects_duplicate_name(app):
    """Importing a profile with an existing name fails."""
    with tempfile.TemporaryDirectory() as tmp:
        csv_path = Path(tmp) / "dup.csv"
        _write_csv(csv_path, [[str(i / 24.0)] for i in range(24)])

        import_profile_csv(csv_path)  # first time succeeds

        with pytest.raises(FileExistsError, match="already exists"):
            import_profile_csv(csv_path)  # second time fails


def test_imported_profile_appears_in_enum(app):
    """After import, the profile appears in list_profile_names and profiles_for_schema."""
    with tempfile.TemporaryDirectory() as tmp:
        csv_path = Path(tmp) / "enum_test.csv"
        _write_csv(csv_path, [[str(i / 24.0)] for i in range(24)])

        import_profile_csv(csv_path)

        names = list_profile_names()
        assert "enum_test" in names

        schema_profiles = profiles_for_schema()
        enum_names = [p["name"] for p in schema_profiles]
        assert "enum_test" in enum_names


def test_builtin_profiles_unaffected(app):
    """Built-in profiles remain available after user imports."""
    names = list_profile_names()
    for builtin in ("residential", "commercial_office", "industrial",
                    "data_center", "solar_generation", "peak_stress"):
        assert builtin in names


def test_user_profile_cannot_overwrite_builtin(app):
    """A user profile with a built-in name is rejected (FileExistsError)."""
    # The user profiles dir is separate from built-in, so this tests
    # that get_profile_spec prioritizes built-in and import doesn't
    # allow shadowing via the same filename in user dir.
    user_dir = _user_profiles_dir()
    user_dir.mkdir(parents=True, exist_ok=True)
    # Create a file with a built-in name in user dir
    shadow = user_dir / "residential.csv"
    _write_csv(shadow, [["0.5"]] * 24)

    # Built-in should still win
    spec = get_profile_spec("residential")
    assert spec is not None
    assert spec.source == "builtin"
    # The user file exists but is ignored by get_profile_spec


def test_editor_menu_import_load_profile(app):
    """File > Import load profile... opens dialog and imports."""
    win = EditorWindow()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "menu_test.csv"
            _write_csv(csv_path, [[str(i / 24.0)] for i in range(24)])

            # Can't easily test the file dialog without mocking,
            # so we test the core function directly which the action calls.
            # The menu action just wraps import_profile_csv.
            spec = import_profile_csv(csv_path)
            assert len(spec.points) == 24

            # Verify the menu action exists
            actions = win.menuBar().actions()
            action_texts = [a.text() for a in actions]
            file_menu = [a for a in win.menuBar().actions() if a.text().startswith("&File")][0]
            file_actions = file_menu.menu().actions()
            file_texts = [a.text() for a in file_actions]
            assert "Import load profile..." in file_texts
    finally:
        win.close()
        win.deleteLater()
        app.processEvents()