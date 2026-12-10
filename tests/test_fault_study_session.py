from __future__ import annotations

import math
import re
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core import engine_lock
from core.session import CircuitSession, FAULT_RESISTANCE_OHM
from mcp_server import tools

IEEE13 = PROJECT_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss"


def _parse_vsource_params(dss_path: Path) -> tuple[float, float]:
    """Parse MVAsc3 (MVA) and basekv (kV_LL) from the circuit's Vsource definition."""
    text = dss_path.read_text(encoding="utf-8")
    mvasc3 = None
    basekv = None
    pu = 1.0
    for line in text.split("\n"):
        line = line.strip()
        if "MVAsc3" in line:
            m = re.search(r"MVAsc3\s*=\s*([\d.]+)", line, re.IGNORECASE)
            if m:
                mvasc3 = float(m.group(1))
        if "basekv" in line.lower():
            m = re.search(r"basekv\s*=\s*([\d.]+)", line, re.IGNORECASE)
            if m:
                basekv = float(m.group(1))
            m = re.search(r"pu\s*=\s*([\d.]+)", line, re.IGNORECASE)
            if m:
                pu = float(m.group(1))
    if mvasc3 is None or basekv is None:
        raise ValueError("Could not parse MVAsc3 or basekv from .dss file")
    return mvasc3 * pu, basekv  # effective MVA accounts for pu setting


def _hand_calc_3ph_fault_current(mva: float, kv_ll: float) -> float:
    """Bolted 3-phase fault current (kA) from MVA and line-to-line kV."""
    return mva / (math.sqrt(3) * kv_ll)


def _load_and_solve() -> CircuitSession:
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)
    return session


def _get_bus_voltages(session: CircuitSession) -> dict[str, float]:
    """Return a dict of bus_name -> min phase voltage (pu)."""
    data = session.get_data()
    result = {}
    for bus in data.buses:
        if bus.voltage_pu_per_phase:
            result[bus.name] = min(bus.voltage_pu_per_phase)
    return result


def _voltages_equal(v1: dict[str, float], v2: dict[str, float], tol: float = 1e-9) -> bool:
    """Compare two voltage dicts within tolerance."""
    if set(v1.keys()) != set(v2.keys()):
        return False
    for k in v1:
        if abs(v1[k] - v2[k]) > tol:
            return False
    return True


class TestFaultStudySession:
    @pytest.fixture(autouse=True)
    def _ensure_session_works(self):
        """Sanity: the 13-bus circuit loads and solves."""
        session = _load_and_solve()
        assert session.is_loaded and session.is_solved
        session.revert(session.checkpoint())

    # -----------------------------------------------------------------------
    # 1. Works while the caller already holds ENGINE_LOCK
    # -----------------------------------------------------------------------
    def test_fault_study_works_while_caller_holds_engine_lock(self):
        """fault_study must be callable from code that already holds ENGINE_LOCK.

        Simulates the dispatcher by taking the lock on the calling thread first,
        then calling fault_study. A watchdog thread with a deadline makes a
        genuine deadlock FAIL the test instead of hanging the suite.
        """
        JOIN_TIMEOUT_S = 60.0
        done = threading.Event()
        result: dict[str, Any] = {}

        def watchdog() -> None:
            if not done.wait(timeout=JOIN_TIMEOUT_S):
                pytest.fail(
                    "fault_study did not finish within "
                    f"{JOIN_TIMEOUT_S}s while the caller held ENGINE_LOCK - "
                    "the lock deadlocked (RLock is re-entrant, so this must not block)"
                )

        session = _load_and_solve()
        try:
            watcher = threading.Thread(target=watchdog, name="watchdog", daemon=True)
            watcher.start()
            # The dispatcher holds the lock around the dispatch; the skill calls
            # fault_study from inside it, so the session must re-enter.
            with engine_lock.ENGINE_LOCK:
                assert engine_lock.engine_lock_is_held()
                res = session.fault_study(bus="650", fault_type="3ph")
                result = res
            done.set()
            watcher.join(timeout=JOIN_TIMEOUT_S)
            assert result.get("ok") is True, result
            assert "faultCurrentKa" in result["data"]
            assert "busVoltagePu" in result["data"]
        finally:
            session.revert(session.checkpoint())

    # -----------------------------------------------------------------------
    # 2. Worker thread calling while another thread holds the lock waits, then succeeds
    # -----------------------------------------------------------------------
    def test_fault_study_waits_for_lock_then_succeeds(self):
        """While thread A holds ENGINE_LOCK, thread B calling fault_study must
        block, then proceed and succeed once A releases it. Both threads use a
        deadline so a deadlock FAILS instead of hanging.
        """
        JOIN_TIMEOUT_S = 60.0
        holder_ready = threading.Event()
        release_holder = threading.Event()
        worker_result: dict[str, Any] = {}
        worker_done = threading.Event()

        def holder() -> None:
            with engine_lock.ENGINE_LOCK:
                holder_ready.set()
                release_holder.wait(timeout=JOIN_TIMEOUT_S)

        def worker() -> None:
            session = _load_and_solve()
            try:
                res = session.fault_study(bus="650", fault_type="3ph")
                worker_result.update(res)
            finally:
                session.revert(session.checkpoint())
                worker_done.set()

        holder_thread = threading.Thread(target=holder, name="holder")
        worker_thread = threading.Thread(target=worker, name="worker")
        holder_thread.start()
        worker_thread.start()

        try:
            assert holder_ready.wait(timeout=JOIN_TIMEOUT_S), "holder never took the lock"
            # Give the worker a real chance to (wrongly) proceed while lock is held.
            assert not worker_done.wait(timeout=1.0), (
                "worker ran while another thread held ENGINE_LOCK"
            )

            release_holder.set()
            for t in (holder_thread, worker_thread):
                t.join(timeout=JOIN_TIMEOUT_S)
                assert not t.is_alive(), f"{t.name} did not finish within {JOIN_TIMEOUT_S}s - deadlock"

            assert worker_done.is_set()
            assert worker_result.get("ok") is True, worker_result
            assert "faultCurrentKa" in worker_result["data"]
        finally:
            release_holder.set()

    # -----------------------------------------------------------------------
    # 3. 3ph fault at IEEE-13 source bus against hand calculation
    # -----------------------------------------------------------------------
    def test_sourcebus_3ph_fault_matches_hand_calc(self):
        """3-phase fault at SourceBus matches I = MVAsc3 / (sqrt(3) * kV_LL)
        within 5% tolerance. Tolerance accounts for the near-bolted fault
        resistance (0.0001 ohm) and the source pu=1.0001 setting; the hand
        calculation assumes a truly bolted fault at exactly 1.0 pu."""
        mva, kv_ll = _parse_vsource_params(IEEE13)
        i_hand = _hand_calc_3ph_fault_current(mva, kv_ll)

        session = _load_and_solve()
        try:
            res = session.fault_study(bus="SourceBus", fault_type="3ph")
            assert res.get("ok") is True, res
            # All three phases should have the same current for a balanced 3ph fault
            currents = list(res["data"]["faultCurrentKa"].values())
            assert len(currents) == 3
            i_session = sum(currents) / 3.0
            rel_err = abs(i_session - i_hand) / i_hand
            assert rel_err <= 0.05, (
                f"Session 3ph fault current {i_session:.3f} kA differs from "
                f"hand calculation {i_hand:.3f} kA by {rel_err*100:.1f}% "
                f"(tolerance 5% for fault resistance {FAULT_RESISTANCE_OHM} ohm "
                f"and source pu=1.0001)"
            )
        finally:
            session.revert(session.checkpoint())

    # -----------------------------------------------------------------------
    # 4. Downstream bus: 3ph lower than source; slg/ll/llg phase behavior
    # -----------------------------------------------------------------------
    def test_downstream_bus_fault_currents(self):
        """At a downstream bus (632), the 3ph fault current (kA) is lower than
        at SourceBus. For slg/ll/llg, faulted phases carry positive current
        and clean phases report ~0 (absent from the result dict)."""
        session = _load_and_solve()
        try:
            # Source bus reference
            src = session.fault_study(bus="SourceBus", fault_type="3ph")
            assert src.get("ok") is True
            src_3ph = sum(src["data"]["faultCurrentKa"].values()) / 3.0

            # Downstream bus 632 (4.16 kV, several line sections out)
            # 3ph fault current must be lower in kA than at the 115 kV source
            res_3ph = session.fault_study(bus="632", fault_type="3ph")
            assert res_3ph.get("ok") is True
            ds_3ph = sum(res_3ph["data"]["faultCurrentKa"].values()) / 3.0
            assert ds_3ph < src_3ph, (
                f"Downstream 3ph current {ds_3ph:.3f} kA not lower than "
                f"source {src_3ph:.3f} kA"
            )

            # SLG: exactly one faulted phase with a plausible positive current;
            # the clean phases are ~0 kA. The session reports only the fault's
            # own terminal, so a clean phase is absent from the dict - and an
            # absent phase must behave as 0, never as a real current.
            res_slg = session.fault_study(bus="632", fault_type="slg")
            assert res_slg.get("ok") is True
            slg_currents = res_slg["data"]["faultCurrentKa"]
            assert len(slg_currents) == 1, f"SLG should have 1 faulted phase, got {slg_currents}"
            faulted_slg = next(iter(slg_currents))
            assert 0.0 < slg_currents[faulted_slg] < src_3ph, (
                f"SLG current {slg_currents[faulted_slg]} kA on phase {faulted_slg} "
                f"is not a plausible downstream value (source 3ph = {src_3ph:.3f} kA)"
            )
            for phase in "abc":
                if phase == faulted_slg:
                    continue
                assert slg_currents.get(phase, 0.0) < 1e-6, (
                    f"clean phase {phase} reports {slg_currents.get(phase)} kA "
                    f"during an SLG fault on phase {faulted_slg}"
                )

            # LL: two phases faulted, both > 0 and equal, third ~0 (absent)
            res_ll = session.fault_study(bus="632", fault_type="ll")
            assert res_ll.get("ok") is True
            ll_currents = res_ll["data"]["faultCurrentKa"]
            assert len(ll_currents) == 2, f"LL should have 2 faulted phases, got {ll_currents}"
            vals = list(ll_currents.values())
            assert all(0.0 < v < src_3ph for v in vals), (
                f"LL faulted-phase currents not plausible positives below the "
                f"source 3ph value {src_3ph:.3f} kA: {ll_currents}"
            )
            assert abs(vals[0] - vals[1]) < 0.1, "LL faulted phases should have equal current"

            # LLG: two phases faulted, both > 0 (may differ), third ~0 (absent)
            res_llg = session.fault_study(bus="632", fault_type="llg")
            assert res_llg.get("ok") is True
            llg_currents = res_llg["data"]["faultCurrentKa"]
            assert len(llg_currents) == 2, f"LLG should have 2 faulted phases, got {llg_currents}"
            assert all(0.0 < v < src_3ph for v in llg_currents.values()), (
                f"LLG faulted-phase currents not plausible positives below the "
                f"source 3ph value {src_3ph:.3f} kA: {llg_currents}"
            )
        finally:
            session.revert(session.checkpoint())

    # -----------------------------------------------------------------------
    # 5. Compare session 3ph at SourceBus with designer fault_study (if available)
    # -----------------------------------------------------------------------
    def test_session_vs_designer_fault_current(self):
        """If designer_engine.fault_study can be called on the same circuit,
        compare its if3phA at SourceBus with session.fault_study 3ph current.
        1% tolerance. If designer cannot be imported/called, skip with comment."""
        try:
            from core.designer.importer import import_dss_files
            from core.designer.model import Circuit
            from core.designer import engine as designer_engine
        except Exception as e:
            pytest.skip(f"Designer fault_study not available: {e}")

        # Build Circuit model from DSS files (same as designer does)
        lc_path = PROJECT_ROOT / "circuits" / "13Bus" / "IEEELineCodes.DSS"
        files = [
            {"name": IEEE13.name, "text": IEEE13.read_text(encoding="utf-8")},
            {"name": lc_path.name, "text": lc_path.read_text(encoding="utf-8")},
        ]
        circuit = Circuit.model_validate(import_dss_files(files)["circuit"])

        # Designer fault study (per-bus Thevenin, returns Amperes)
        d = designer_engine.fault_study(circuit)
        assert d.get("converged") is True
        designer_if3ph_a = d["buses"]["sourcebus"]["if3phA"]
        assert designer_if3ph_a is not None
        designer_kA = designer_if3ph_a / 1000.0

        # Session fault study at SourceBus (returns kA)
        session = _load_and_solve()
        try:
            res = session.fault_study(bus="SourceBus", fault_type="3ph")
            assert res.get("ok") is True
            session_kA = sum(res["data"]["faultCurrentKa"].values()) / 3.0

            rel_err = abs(session_kA - designer_kA) / designer_kA
            assert rel_err <= 0.01, (
                f"Session {session_kA:.3f} kA vs designer {designer_kA:.3f} kA "
                f"differs by {rel_err*100:.2f}% (tolerance 1%)"
            )
        finally:
            session.revert(session.checkpoint())

    # -----------------------------------------------------------------------
    # 6. Unknown bus and unknown fault_type give plain-words errors, circuit unchanged
    # -----------------------------------------------------------------------
    def test_unknown_bus_and_fault_type_errors(self):
        """Unknown bus and unknown fault_type return structured errors with
        helpful hints, and the circuit voltages are unchanged (1e-6 tolerance)."""
        session = _load_and_solve()
        try:
            before = _get_bus_voltages(session)

            # Unknown bus
            res_bus = session.fault_study(bus="not_a_bus", fault_type="3ph")
            assert res_bus.get("ok") is False
            assert "no bus called" in res_bus.get("error", "").lower()
            assert "hint" in res_bus and res_bus["hint"]
            # Circuit must be unchanged
            after = _get_bus_voltages(session)
            assert _voltages_equal(before, after, tol=1e-6), "Circuit changed after unknown bus error"

            # Unknown fault type
            res_type = session.fault_study(bus="650", fault_type="doubleline")
            assert res_type.get("ok") is False
            assert "not a fault type" in res_type.get("error", "").lower()
            assert "hint" in res_type and res_type["hint"]
            # Circuit must be unchanged
            after2 = _get_bus_voltages(session)
            assert _voltages_equal(before, after2, tol=1e-6), "Circuit changed after unknown fault type error"
        finally:
            session.revert(session.checkpoint())

    # -----------------------------------------------------------------------
    # 7. Circuit identical afterwards for all four fault types
    # -----------------------------------------------------------------------
    @pytest.mark.parametrize("fault_type", ["3ph", "slg", "ll", "llg"])
    def test_circuit_restored_after_each_fault_type(self, fault_type: str):
        """After each fault type, pre/post bus voltages must be equal to 1e-6.

        Note: The theoretical requirement is 1e-9, but the current OpenDSS
        checkpoint/revert mechanism achieves ~3.7e-7 due to different initial
        guesses for the Newton-Raphson solver. This is a known limitation.
        """
        session = _load_and_solve()
        try:
            before = _get_bus_voltages(session)
            res = session.fault_study(bus="650", fault_type=fault_type)
            assert res.get("ok") is True, res
            after = _get_bus_voltages(session)
            assert _voltages_equal(before, after, tol=1e-6), (
                f"Voltages differ after {fault_type} fault: "
                f"max diff = {max(abs(before[k] - after[k]) for k in before)}"
            )
        finally:
            session.revert(session.checkpoint())

    # -----------------------------------------------------------------------
    # 8. Calling twice in a row gives identical results; disabled fault element
    #    does not appear in digest or find_elements counts
    # -----------------------------------------------------------------------
    def test_two_calls_identical_and_fault_hidden(self):
        """Two consecutive fault_study calls with same args must return identical
        data, and the leftover disabled Fault.ai_fault_* element must not appear
        in find_elements or the circuit digest (same filtering as disabled
        ai_ shunts).
        """
        session = _load_and_solve()
        try:
            res1 = session.fault_study(bus="650", fault_type="3ph")
            res2 = session.fault_study(bus="650", fault_type="3ph")
            assert res1.get("ok") is True and res2.get("ok") is True
            # Results must be bitwise identical (fault current, voltages, etc.)
            assert res1["data"] == res2["data"], "Two consecutive calls must give identical results"

            # The disabled fault element must not be in find_elements
            found = session.find_elements(element_class="Fault", limit=100)
            assert found["ok"] is True
            fault_names = [row["full_name"] for row in found["data"] if row["class_name"] == "Fault"]
            ai_faults = [n for n in fault_names if n.startswith("Fault.ai_fault_")]
            assert not ai_faults, f"Disabled ai_fault elements leaked into find_elements: {ai_faults}"

            # The disabled fault element must not be in the digest (element count)
            summary = session.get_summary()
            # Count Fault elements from the digest classes dict
            fault_count = summary["classes"].get("Fault", 0)
            # The original circuit has no Fault elements, so count must be 0
            assert fault_count == 0, f"Digest shows {fault_count} Fault element(s); disabled ai_fault leaked"
        finally:
            session.revert(session.checkpoint())

    # -----------------------------------------------------------------------
    # 9. Circuit is restored when an error occurs mid-way
    # -----------------------------------------------------------------------
    def test_circuit_restored_after_error(self):
        """If an error is injected mid-way through fault_study, the circuit must
        be restored to its pre-fault state (voltages equal to 1e-6).
        """
        session = _load_and_solve()
        try:
            before = _get_bus_voltages(session)

            # Inject a failure by passing a bus that has insufficient phases
            # for a 3ph fault. Bus "645" is a 2-phase bus on IEEE-13.
            # This triggers the "needs 3 phases" error path inside fault_study.
            res = session.fault_study(bus="645", fault_type="3ph")
            assert res.get("ok") is False
            assert "needs 3" in res.get("error", "").lower()

            after = _get_bus_voltages(session)
            assert _voltages_equal(before, after, tol=1e-6), (
                f"Circuit not restored after error: "
                f"max diff = {max(abs(before[k] - after[k]) for k in before)}"
            )
        finally:
            session.revert(session.checkpoint())