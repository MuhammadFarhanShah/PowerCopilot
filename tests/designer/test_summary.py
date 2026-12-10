"""Piece 7 - the summary banner text and the class-name table (Qt-free).

One test per element kind against the exact strings from the task, plus the
sparse-params case (nothing stored -> OpenDSS defaults) and the class names
the dialog window titles are built from.
"""
from __future__ import annotations

from core.designer.summary import class_name, summary_text


def test_transformer_summary_shows_what_will_compile():
    params = {
        "windings": [
            {"kva": 5000.0, "kv": 115.0, "conn": "delta"},
            {"kva": 5000.0, "kv": 4.16, "conn": "wye"},
        ],
        "pctloadloss": 3.0,  # %R
        "xhl": 4.0,          # %X -> %Z = sqrt(3^2 + 4^2) = 5
    }
    assert summary_text("transformer", params) == (
        "5 MVA | 115/4.16 kV | delta-wye | %Z 5")
    # A third winding joins both lists.
    params["windings"].append({"kva": 5000.0, "kv": 0.48, "conn": "wye"})
    assert summary_text("transformer", params) == (
        "5 MVA | 115/4.16/0.48 kV | delta-wye-wye | %Z 5")


def test_load_summary():
    params = {"kw": 1155.0, "pf": 0.87, "kv": 4.16, "conn": "delta"}
    assert summary_text("load", params) == "1155 kW | 0.87 pf | 4.16 kV | delta"


def test_capacitor_summary():
    params = {"kvar": 600.0, "kv": 4.16, "conn": "wye", "numsteps": 1}
    assert summary_text("capacitor", params) == "600 kvar | 4.16 kV | wye | 1 step"
    params["numsteps"] = 3
    assert summary_text("capacitor", params).endswith("| 3 steps")


def test_generator_summary():
    params = {"kw": 500.0, "pf": 0.95, "kv": 4.16}
    assert summary_text("generator", params) == "500 kW | 0.95 pf | 4.16 kV"


def test_vsource_summary():
    params = {"basekv": 115.0, "pu": 1.0, "phases": 3}
    assert summary_text("vsource", params) == "115 kV | 1.0 pu | 3 phase"


def test_line_summary_with_and_without_a_linecode():
    assert summary_text("line", {"length": 2000.0, "units": "ft",
                                 "linecode": "mtx601"}) == (
        "2000 ft | linecode mtx601")
    assert summary_text("line", {"length": 1000.0, "units": "ft",
                                 "r1": 0.2, "x1": 0.4}) == (
        "1000 ft | r1 0.2 | x1 0.4")


def test_any_other_kind_falls_back_to_id_and_phases():
    assert summary_text("breaker", {"name": "BRK1", "phases": 1}) == (
        "BRK1 | 1 phase")


def test_sparse_params_show_the_open_dss_defaults():
    # Nothing stored at all: every value is the default the compiler uses.
    assert summary_text("load", {}) == "100 kW | 0.88 pf | 12.47 kV | wye"
    assert summary_text("vsource", None) == "115 kV | 1.0 pu | 3 phase"


def test_class_name_table_drives_the_window_titles():
    assert class_name("load", {}) == "Load"
    assert class_name("vsource", {}) == "Vsource"
    two = {"windings": [{"kv": 115.0}, {"kv": 12.47}]}
    assert class_name("transformer", two) == "2-Winding Transformer"
    three = {"windings": [{"kv": 115.0}, {"kv": 12.47}, {"kv": 4.16}]}
    assert class_name("transformer", three) == "3-Winding Transformer"
    assert class_name("breaker", {}) == "Breaker"
