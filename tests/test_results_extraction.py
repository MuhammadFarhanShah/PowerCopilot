"""ROADMAP step 2 - solved per-element results and the power balance.

The pre-registered numbers live in docs/ROADMAP.md step 2 and the headline one is
the balance: source = loads + losses, on TERMINAL powers, to within 0.5 kW.

The independent check in docs/verify/step-02-results-extraction.md is
`main.py --selfcheck`, which reaches 3466.0 kW / 3567.2 kW / 112.4 kW through
core/loader.py and never touches anything in this file.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from core.session import BALANCE_TOLERANCE_KW, CircuitSession

REPO_ROOT = Path(__file__).resolve().parent.parent
IEEE13 = REPO_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss"


@pytest.fixture(scope="module")
def solved() -> CircuitSession:
    """The 13-bus, loaded and solved once for the whole module.

    opendssdirect is process-global, so this leaves the engine holding the 13-bus;
    that is the same state the rest of the suite expects after any 13-bus test.
    """
    session = CircuitSession()
    session.load_path(IEEE13, solve=True)
    return session


@pytest.fixture(scope="module")
def rows(solved: CircuitSession) -> list[dict]:
    return solved.get_element_results()["data"]


def by_name(rows: list[dict], full_name: str) -> dict:
    return next(r for r in rows if r["full_name"] == full_name)


# --- the pre-registered balance ---------------------------------------------

def test_the_balance_closes_on_terminal_powers(solved):
    """The headline pre-registered outcome: |source - (loads + losses)| <= 0.5 kW."""
    data = solved.get_power_balance()["data"]
    assert data["residual_kw"] == pytest.approx(0.0, abs=BALANCE_TOLERANCE_KW)
    assert data["balanced"] is True
    assert data["source_kw"] == pytest.approx(3567.05, abs=0.05)
    assert data["losses_kw"] == pytest.approx(112.39, abs=0.05)


def test_the_balance_would_fail_on_nameplate(solved):
    """Why the step insists on terminal powers.

    The 13-bus's 11 constant-power loads draw their nameplate exactly, but two are
    constant-impedance and two use load model 5, and those draw LESS at 0.96 pu.
    Terminal load power (3454.66) is therefore 11.34 kW below the nameplate sum
    (3466.0), and a balance checked on nameplate misses by that much -- twenty-three
    times the tolerance -- while still looking like a plausible number.
    """
    data = solved.get_power_balance()["data"]
    nameplate = solved.get_data().solution["total_load_kw"]
    assert nameplate == pytest.approx(3466.0, abs=0.5)
    assert data["load_kw"] == pytest.approx(3454.66, abs=0.05)
    assert nameplate - data["load_kw"] == pytest.approx(11.34, abs=0.05)
    assert abs(data["source_kw"] - (nameplate + data["losses_kw"])) > BALANCE_TOLERANCE_KW


def test_the_balance_is_expressed_on_terminal_powers_not_nameplate(solved, rows):
    """The two numbers must not be interchangeable, or the check above is theatre."""
    load_sum = sum(r["net_kw"] for r in rows if r["class_name"] == "Load")
    assert load_sum == pytest.approx(solved.get_power_balance()["data"]["load_kw"], abs=1e-6)


# --- net power, and the losses identity --------------------------------------

def test_every_element_of_the_13_bus_is_reported(rows):
    assert len(rows) == 38
    assert {r["class_name"] for r in rows} == {
        "Vsource", "Transformer", "RegControl", "Load", "Capacitor", "Line"}


def test_a_source_delivers_and_reports_negative_power(rows):
    assert by_name(rows, "Vsource.source")["net_kw"] == pytest.approx(-3567.05, abs=0.05)


def test_a_series_element_nets_exactly_to_its_own_losses(rows):
    """The internal consistency check that makes these numbers trustworthy.

    A two-terminal element takes power in on one side and gives almost all of it
    back on the other, so what it RETAINS is its heating. Summed terminal power
    must therefore equal Losses() for every line and every transformer.
    """

    checked = 0
    for row in rows:
        if row["losses_w"] is None:
            continue
        assert row["net_kw"] * 1000.0 == pytest.approx(row["losses_w"], rel=1e-3), row["full_name"]
        checked += 1
    assert checked == 17, "12 lines + 5 transformers must all satisfy the identity"


def test_losses_are_not_reported_for_elements_that_do_not_dissipate(rows):
    """`CktElement.Losses()` returns the POWER for a load or a source, not a loss.

    Read blindly, Load.671 would be reported as a 1_155_000 W loss. None is the
    only honest answer for a class with no series resistance.
    """
    for row in rows:
        if row["class_name"] in ("Load", "Vsource", "Capacitor", "RegControl"):
            assert row["losses_w"] is None, row["full_name"]


# --- loading ----------------------------------------------------------------

def test_a_line_reports_a_defensible_loading_percentage(rows):
    line = by_name(rows, "Line.650632")
    assert line["normal_amps"] == pytest.approx(400.0, abs=0.1)
    assert line["loading_pct"] == pytest.approx(
        100.0 * line["max_current_amps"] / line["normal_amps"], rel=1e-9)
    assert 100.0 < line["loading_pct"] < 200.0


def test_an_unenergised_line_reports_zero_not_none(rows):
    """Line.671680 sits beyond an open switch. 0% and "unknown" are different
    answers and the table must not confuse them."""
    line = by_name(rows, "Line.671680")
    assert line["max_current_amps"] == pytest.approx(0.0, abs=0.01)
    assert line["loading_pct"] == pytest.approx(0.0, abs=0.01)


def test_transformers_and_loads_report_no_loading_rather_than_a_wrong_one(rows):
    """A known gap, pinned so nobody fills it with a number that is not defensible.

    `NormalAmps` on a transformer is the first winding's rating while `Currents`
    spans both sides of the ratio, which gave Transformer.sub 2264%. And this
    opendssdirect build's `WdgCurrents()` returns the same current for every
    winding (625.03 A on both the 115 kV and the 4.16 kV side of `sub`), so the
    correct per-winding figure cannot be read from it. ROADMAP step 11.
    """
    for row in rows:
        if row["class_name"] in ("Transformer", "Load", "Vsource", "Capacitor"):
            assert row["loading_pct"] is None, row["full_name"]


# --- shape of the answer ----------------------------------------------------

def test_the_envelope_matches_the_way_the_gui_already_reads_things(solved):
    reply = solved.get_element_results()
    assert reply["ok"] is True
    assert reply["hint"] is None
    assert set(reply["units"]) >= {"net_kw", "currents_amps", "losses_w", "loading_pct"}


def test_results_can_be_filtered_to_one_class(solved):
    lines = solved.get_element_results("line")["data"]
    assert len(lines) == 12
    assert {r["class_name"] for r in lines} == {"Line"}
    first_xfmr = solved.get_element_results("TRANSFORMER")["data"][0]
    assert first_xfmr["class_name"] == "Transformer"


def test_a_drawing_id_is_joined_when_one_is_supplied():
    """The compiler's element_map, passed in rather than looked up, so this module
    needs no knowledge of the drawing model. A circuit opened from a .dss has no
    drawing and simply gets no id."""
    session = CircuitSession()
    session.load_path(IEEE13, solve=True)
    joined = session.get_element_results(
        drawing_ids={"line.650632": "drawing-node-7"})["data"]
    assert by_name(joined, "Line.650632")["drawing_id"] == "drawing-node-7"
    assert by_name(joined, "Line.632670")["drawing_id"] is None
    # And the key is absent entirely when no map is supplied at all.
    assert "drawing_id" not in session.get_element_results()["data"][0]


def test_reading_results_with_nothing_loaded_raises():
    """Same contract as every other reader on this session."""
    with pytest.raises(RuntimeError):
        CircuitSession().get_element_results()
    with pytest.raises(RuntimeError):
        CircuitSession().get_power_balance()
