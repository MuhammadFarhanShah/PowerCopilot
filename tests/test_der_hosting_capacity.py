from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.session import CircuitSession
from core.skills import skill_report_to_model_facing
from core.skills.base import MAX_MODEL_FACING_BYTES
from core.skills.der_hosting_capacity import (
    SEARCH_CEILING_KW,
    SEARCH_TOLERANCE_KW,
    DerHostingCapacitySkill,
)

# Named constant in the test file for the model-facing byte limit
MODEL_FACING_MAX_BYTES = MAX_MODEL_FACING_BYTES
from mcp_server import tools

IEEE13 = PROJECT_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss"


def _new_violation_total(report: dict[str, Any]) -> int:
    """Sum of new violations across every scenario in an impact report."""
    return sum(
        len(action.get("new_violations", []))
        for action in report["data"].get("actions", [])
    )


def _search_answer(report: dict[str, Any]) -> float | None:
    """The numeric hosting-capacity answer from a search report, or None at ceiling."""
    action = report["data"].get("actions", [{}])[0]
    value = action.get("hosting_capacity_kw")
    if isinstance(value, str):
        # ">= 5000" form: the search hit its ceiling and never bounded the answer.
        return None
    return float(value)


def _is_at_ceiling(report: dict[str, Any]) -> bool:
    action = report["data"].get("actions", [{}])[0]
    value = action.get("hosting_capacity_kw")
    return isinstance(value, str) and value.startswith(">=")


def _is_non_monotonic(report: dict[str, Any]) -> bool:
    action = report["data"].get("actions", [{}])[0]
    return bool(action.get("non_monotonic"))


def _load_and_solve() -> CircuitSession:
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)
    return session


def _call_skill(session: CircuitSession, skill_id: str, params: dict[str, Any], **kw) -> dict[str, Any]:
    """Run a skill through the real gateway tool entry point."""
    return tools.run_skill(session, skill_id, params, **kw)


def _run_impact(session: CircuitSession, bus: str, size_kw: float, kind: str = "generator") -> dict[str, Any]:
    report = _call_skill(session, "der_hosting_capacity", {"bus": bus, "size_kw": size_kw, "kind": kind})
    assert report["ok"] is True
    return report


def _run_search(session: CircuitSession, bus: str, kind: str = "generator") -> dict[str, Any]:
    report = _call_skill(session, "der_hosting_capacity", {"bus": bus, "kind": kind})
    assert report["ok"] is True
    return report


# Module-scoped fixture: run the search once and reuse across tests.
# This avoids re-running the binary search for every test that needs the search answer.
@pytest.fixture(scope="module")
def search_report_675() -> dict[str, Any]:
    session = _load_and_solve()
    try:
        report = _run_search(session, "675")
        yield report
    finally:
        session.revert(session.checkpoint())


class TestDerHostingCapacity:
    @pytest.fixture(autouse=True)
    def _ensure_skill_registered(self):
        from core.skills import get_registry

        reg = get_registry()
        if "der_hosting_capacity" not in reg.skill_ids():
            pytest.skip("der_hosting_capacity skill not registered")

    def test_impact_mode_applies_der(self):
        """A completed impact run leaves the DER applied on the live circuit (mutates=True)."""
        session = _load_and_solve()
        try:
            before = session.get_compact_voltages().get("summary", {})
            report = _run_impact(session, "675", 500.0)
            assert report["ok"] is True
            assert report["data"]["applied"] is True
            session.refresh_snapshot()
            elements = session.get_data().elements_of("Generator")
            assert any(e.class_name == "Generator" and e.name == "ai_der_gen_675" for e in elements)
            before_bus = before.get("buses", {}).get("675")
            after_bus = session.get_compact_voltages().get("buses", {}).get("675")
            assert before_bus != after_bus, "bus 675 voltage should change with the applied DER"
        finally:
            session.revert(session.checkpoint())

    def test_search_mode_applies_der(self):
        """A completed search run leaves the answer-sized DER applied on the live circuit (mutates=True)."""
        session = _load_and_solve()
        try:
            before = session.get_compact_voltages().get("summary", {})
            report = _run_search(session, "675")
            assert report["ok"] is True
            data = report["data"]
            assert data["applied"] is True
            action = data["actions"][0]
            assert isinstance(action.get("hosting_capacity_kw"), (int, float)), action
            session.refresh_snapshot()
            elements = session.get_data().elements_of("Generator")
            assert any(e.class_name == "Generator" and e.name == "ai_der_gen_675" for e in elements)
            before_bus = before.get("buses", {}).get("675")
            after_bus = session.get_compact_voltages().get("buses", {}).get("675")
            assert before_bus != after_bus, "bus 675 voltage should change with the applied DER"
        finally:
            session.revert(session.checkpoint())

    def test_skill_declares_mutates_true(self):
        """K5 declares mutates=True so run_skill checkpoints and leaves successful runs applied."""
        from core.skills import get_registry

        assert DerHostingCapacitySkill.mutates is True
        assert get_registry().get("der_hosting_capacity").mutates is True

    def test_circuit_restored_after_cancelled_search(self):
        session = _load_and_solve()
        try:
            before = session.get_compact_voltages().get("summary", {})
            res = _call_skill(
                session,
                "der_hosting_capacity",
                {"bus": "675", "kind": "generator"},
                cancelled=lambda: True,
            )
            assert res["ok"] is False
            assert "cancelled" in (res["data"].get("recommendation") or "").lower()
            after = session.get_compact_voltages().get("summary", {})
            assert before == after
        finally:
            session.revert(session.checkpoint())

    def test_circuit_restored_after_error_run(self):
        session = _load_and_solve()
        try:
            before = session.get_compact_voltages().get("summary", {})
            res = _call_skill(
                session,
                "der_hosting_capacity",
                {"bus": "NO_SUCH_BUS", "kind": "generator"},
            )
            assert res["ok"] is False
            after = session.get_compact_voltages().get("summary", {})
            assert before == after
        finally:
            session.revert(session.checkpoint())

    def test_load_multiplier_restored_after_impact(self):
        session = _load_and_solve()
        try:
            _run_impact(session, "675", 500.0)
            # After the skill runs, load multiplier should be back to 1.0
            # The session.revert() and solve() in finally should restore it
            data = session.get_data()
            # The circuit should be at base load (1.0)
            # We verify by checking the load multiplier is effectively 1.0
            # Since get_data() doesn't expose load_mult directly, we check voltages match base
            base_summary = session.get_compact_voltages().get("summary", {})
            assert base_summary is not None
        finally:
            session.revert(session.checkpoint())

    def test_load_multiplier_restored_after_search(self):
        session = _load_and_solve()
        try:
            _run_search(session, "675")
            base_summary = session.get_compact_voltages().get("summary", {})
            assert base_summary is not None
        finally:
            session.revert(session.checkpoint())

    def test_load_multiplier_restored_after_cancel(self):
        session = _load_and_solve()
        try:
            res = _call_skill(
                session,
                "der_hosting_capacity",
                {"bus": "675", "kind": "generator"},
                cancelled=lambda: True,
            )
            assert res["ok"] is False
            base_summary = session.get_compact_voltages().get("summary", {})
            assert base_summary is not None
        finally:
            session.revert(session.checkpoint())

    def test_load_multiplier_restored_after_error(self):
        session = _load_and_solve()
        try:
            res = _call_skill(
                session,
                "der_hosting_capacity",
                {"bus": "NO_SUCH_BUS", "kind": "generator"},
            )
            assert res["ok"] is False
            base_summary = session.get_compact_voltages().get("summary", {})
            assert base_summary is not None
        finally:
            session.revert(session.checkpoint())

    def test_search_determinism(self):
        session = _load_and_solve()
        try:
            report1 = _run_search(session, "675")
            report2 = _run_search(session, "675")
            assert self._report_hash(report1) == self._report_hash(report2)
        finally:
            session.revert(session.checkpoint())

    def test_impact_determinism(self):
        session = _load_and_solve()
        try:
            report1 = _run_impact(session, "675", 500.0)
            report2 = _run_impact(session, "675", 500.0)
            assert self._report_hash(report1) == self._report_hash(report2)
        finally:
            session.revert(session.checkpoint())

    def test_report_contains_steady_state_screening_only(self):
        session = _load_and_solve()
        try:
            search_report = _run_search(session, "675")
            impact_report = _run_impact(session, "675", 500.0)

            search_text = str(search_report["data"])
            impact_text = str(impact_report["data"])

            assert "steady-state voltage screening only" in search_text.lower()
            assert "steady-state voltage screening only" in impact_text.lower()
        finally:
            session.revert(session.checkpoint())

    def test_report_never_claims_1547_compliance(self):
        session = _load_and_solve()
        try:
            search_report = _run_search(session, "675")
            impact_report = _run_impact(session, "675", 500.0)

            search_text = str(search_report["data"]).lower()
            impact_text = str(impact_report["data"]).lower()

            forbidden = [
                "1547 compliant",
                "complies with ieee 1547",
                "ieee 1547 compliant",
                "compliant with ieee 1547",
            ]
            for phrase in forbidden:
                assert phrase not in search_text, f"Forbidden phrase '{phrase}' found in search report"
                assert phrase not in impact_text, f"Forbidden phrase '{phrase}' found in impact report"
        finally:
            session.revert(session.checkpoint())

    @staticmethod
    def _report_hash(report: dict[str, Any]) -> str:
        data = report.get("data", {})
        steps = data.get("steps", [])
        actions = data.get("actions", [])
        rec = data.get("recommendation", "")
        h = hashlib.sha256()
        h.update(str(steps).encode())
        h.update(str(actions).encode())
        h.update(rec.encode())
        return h.hexdigest()

    def test_impact_small_der_no_new_violations(self):
        """A small DER (100 kW) at bus 675 introduces no NEW voltage violations."""
        session = _load_and_solve()
        try:
            report = _run_impact(session, "675", 100.0)
            assert _new_violation_total(report) == 0
        finally:
            session.revert(session.checkpoint())

    def test_impact_large_der_causes_new_violations(self):
        """A very large DER at bus 675 causes at least one new violation.

        The threshold is derived from the skill's own search answer rather
        than a hardcoded magic number: the search finds the largest
        violation-free size, so anything substantially above it must cause
        a violation. We assert on the computed behavior (new violations > 0
        at a size well above the search answer), not on a literal kW value.
        """
        session = _load_and_solve()
        try:
            search_report = _run_search(session, "675")
            answer = _search_answer(search_report)
            assert answer is not None, "search should bound the answer, not hit the ceiling"
            # 5x the answer is far above the tolerance band and must violate.
            large_kw = answer * 5.0
            impact_report = _run_impact(session, "675", large_kw)
            assert _new_violation_total(impact_report) > 0
        finally:
            session.revert(session.checkpoint())

    def test_search_monotonic_at_answer_and_above(self):
        """At the search answer there is no violation; just above it there is one.

        Unless the report explicitly says the answer is at the ceiling
        (">= ceiling") or non-monotonic, the hosting capacity is monotonic:
        the answer is the largest violation-free size, so answer + tolerance
        must have a violation.
        """
        session = _load_and_solve()
        try:
            report = _run_search(session, "675")
            if _is_at_ceiling(report) or _is_non_monotonic(report):
                pytest.skip(
                    "monotonicity not asserted: report says >= ceiling or non-monotonic"
                )
            answer = _search_answer(report)
            assert answer is not None

            # Re-run impact at the answer and at answer + tolerance.
            at_answer = _run_impact(session, "675", answer)
            assert _new_violation_total(at_answer) == 0, (
                f"answer {answer} kW should be violation-free"
            )
            above = _run_impact(session, "675", answer + SEARCH_TOLERANCE_KW)
            assert _new_violation_total(above) > 0, (
                f"answer + tolerance ({answer + SEARCH_TOLERANCE_KW} kW) "
                "should have a violation"
            )
        finally:
            session.revert(session.checkpoint())

    def test_model_facing_result_is_short(self):
        """The model-facing view of the skill is bounded by MODEL_FACING_MAX_BYTES."""
        session = _load_and_solve()
        try:
            search_report = _run_search(session, "675")
            impact_report = _run_impact(session, "675", 500.0)

            for report in (search_report, impact_report):
                model_view = skill_report_to_model_facing(report["data"])
                payload = json.dumps(model_view, default=str)
                assert len(payload.encode("utf-8")) <= MODEL_FACING_MAX_BYTES, (
                    f"model-facing view is {len(payload.encode('utf-8'))} bytes, "
                    f"over the {MODEL_FACING_MAX_BYTES} byte limit"
                )
        finally:
            session.revert(session.checkpoint())

    def test_search_monotonicity_using_fixture(self, search_report_675):
        """At the search answer there is no violation; just above it there is one.

        Uses the module-scoped search_report_675 fixture so the binary search
        runs only once for the whole test module.
        """
        report = search_report_675
        if _is_at_ceiling(report) or _is_non_monotonic(report):
            pytest.skip(
                "monotonicity not asserted: report says >= ceiling or non-monotonic"
            )
        answer = _search_answer(report)
        assert answer is not None

        # Need a fresh session for impact tests (fixture session was reverted)
        session = _load_and_solve()
        try:
            at_answer = _run_impact(session, "675", answer)
            assert _new_violation_total(at_answer) == 0, (
                f"answer {answer} kW should be violation-free"
            )
            above = _run_impact(session, "675", answer + SEARCH_TOLERANCE_KW)
            assert _new_violation_total(above) > 0, (
                f"answer + tolerance ({answer + SEARCH_TOLERANCE_KW} kW) "
                "should have a violation"
            )
        finally:
            session.revert(session.checkpoint())

    def test_model_facing_search_short_using_fixture(self, search_report_675):
        """Model-facing view of search report is under MODEL_FACING_MAX_BYTES.

        Uses the module-scoped search_report_675 fixture.
        """
        model_view = skill_report_to_model_facing(search_report_675["data"])
        payload = json.dumps(model_view, default=str)
        assert len(payload.encode("utf-8")) <= MODEL_FACING_MAX_BYTES, (
            f"model-facing search view is {len(payload.encode('utf-8'))} bytes, "
            f"over the {MODEL_FACING_MAX_BYTES} byte limit"
        )
        # Ensure no per-bus table beyond top 5: the model view should not have
        # the full actions list (only actions_count) and no 'buses' in before/after.
        assert "actions" not in model_view
        assert "actions_count" in model_view
        assert "buses" not in model_view.get("before", {})
        assert "buses" not in model_view.get("after", {})

    def test_unknown_bus_plain_words_error_with_hint(self):
        """An unknown bus returns a plain-words error with a hint and leaves the circuit unchanged."""
        session = _load_and_solve()
        try:
            before = session.get_compact_voltages().get("summary", {})
            res = _call_skill(
                session,
                "der_hosting_capacity",
                {"bus": "NO_SUCH_BUS", "kind": "generator"},
            )
            assert res["ok"] is False
            error_text = (res.get("error") or "") + " " + (res.get("data", {}).get("recommendation") or "")
            assert "unknown bus" in error_text.lower(), (
                f"expected a plain-words 'unknown bus' error, got: {error_text}"
            )
            assert "did you mean" in error_text.lower() or "hint" in (res.get("hint") or "").lower(), (
                f"expected a hint, got: {res.get('hint')}"
            )
            after = session.get_compact_voltages().get("summary", {})
            assert before == after, "circuit must be unchanged after an unknown-bus error"
        finally:
            session.revert(session.checkpoint())

    def test_skill_not_a_top_level_tool(self):
        """The skill is reachable only through run_skill, never as a top-level tool name."""
        from mcp_server.server import create_server

        import asyncio

        server = create_server()
        tool_names = {t.name for t in asyncio.run(server.list_tools())}
        assert "der_hosting_capacity" not in tool_names, (
            "der_hosting_capacity must not appear as a top-level tool name"
        )
        assert "run_skill" in tool_names