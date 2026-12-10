"""Unit tests for the hardware-aware Ollama settings in tools/ollama_utils.py.

Pins detect_hardware()'s degradation contract, default_model_options()'s pure tier
behaviour, and the guarantee that build_chat_payload() stays byte-identical when the
new options are omitted. See
docs/investigations/2026-09-26_ollama_hardware_settings.md (sections 2b and 4d).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import tools.ollama_utils as ollama_utils
from tools.ollama_utils import (
    DEFAULT_NUM_PREDICT,
    DEFAULT_SEED,
    DEFAULT_TEMPERATURE,
    MIN_RAM_FOR_RAISED_NUM_CTX,
    NUM_CTX_RAISED,
    build_chat_payload,
    default_model_options,
    detect_hardware,
)

GIB = 1024**3

# Fabricated hardware dicts, matching section 4d of the investigation.
HW_THIS_MACHINE = {
    "logical_cpus": 16,
    "physical_cpus": 12,
    "total_ram_bytes": 16802754560,
    "notes": [],
}
HW_SMALL_4CORE_8GB = {
    "logical_cpus": 8,
    "physical_cpus": 4,
    "total_ram_bytes": 8 * GIB,
    "notes": [],
}
HW_ALL_PROBES_FAILED = {
    "logical_cpus": None,
    "physical_cpus": None,
    "total_ram_bytes": None,
    "notes": [],
}


# ---------------------------------------------------------------------------
# detect_hardware()
# ---------------------------------------------------------------------------

def test_detect_hardware_returns_the_documented_keys():
    hardware = detect_hardware()
    assert set(hardware) == {"logical_cpus", "physical_cpus", "total_ram_bytes", "notes"}
    assert isinstance(hardware["notes"], list)


def test_detect_hardware_matches_platform_invariants():
    """Real probes: values are usable ints on Windows, and 1 <= physical <= logical."""
    hardware = detect_hardware()
    logical = hardware["logical_cpus"]
    assert isinstance(logical, int) and logical >= 1
    if os.name == "nt":
        physical = hardware["physical_cpus"]
        assert isinstance(physical, int)
        assert 1 <= physical <= logical
        ram = hardware["total_ram_bytes"]
        assert isinstance(ram, int) and ram > 0
        # Numbers are physical-core/RAM facts, not the logical CPU count: the whole
        # point of the Stage 1 probe is that it is not os.cpu_count().
        assert physical <= logical


def test_detect_hardware_probes_only_once(monkeypatch):
    """Memoized: the probes must not re-run per request."""
    monkeypatch.setattr(ollama_utils, "_HARDWARE_CACHE", None)
    calls = {"n": 0}
    real_probe = ollama_utils._probe_logical_cpus

    def counting_probe():
        calls["n"] += 1
        return real_probe()

    monkeypatch.setattr(ollama_utils, "_probe_logical_cpus", counting_probe)
    first = detect_hardware()
    second = detect_hardware()
    assert calls["n"] == 1
    assert first == second

    # Callers get a copy, so mutating the result cannot corrupt the cache.
    first["logical_cpus"] = "mutated"
    assert detect_hardware()["logical_cpus"] == second["logical_cpus"]


def test_detect_hardware_never_raises_when_probes_fail(monkeypatch):
    """A failing probe -> that field is None + a note; no exception escapes."""
    monkeypatch.setattr(ollama_utils, "_HARDWARE_CACHE", None)

    def exploding_probe():
        raise RuntimeError("probe exploded")

    monkeypatch.setattr(ollama_utils, "_count_physical_cores_windows", exploding_probe)
    monkeypatch.setattr(ollama_utils, "_total_ram_bytes_windows", exploding_probe)

    hardware = detect_hardware()
    assert hardware["physical_cpus"] is None
    assert hardware["total_ram_bytes"] is None
    assert hardware["logical_cpus"] == os.cpu_count()
    assert any("physical core count unavailable" in note for note in hardware["notes"])
    assert any("total RAM unavailable" in note for note in hardware["notes"])


# ---------------------------------------------------------------------------
# default_model_options()
# ---------------------------------------------------------------------------

def test_default_model_options_this_machine():
    """16 logical / 12 physical / 15.6 GiB -> raise num_ctx, cap num_predict."""
    options = default_model_options(HW_THIS_MACHINE)
    assert options["num_ctx"] == NUM_CTX_RAISED
    assert options["num_predict"] == DEFAULT_NUM_PREDICT
    assert "num_thread" not in options


def test_default_model_options_small_machine_4core_8gb():
    """4 cores / 8 GiB: never raise num_ctx above Ollama's default."""
    options = default_model_options(HW_SMALL_4CORE_8GB)
    assert "num_ctx" not in options
    assert options["num_predict"] == DEFAULT_NUM_PREDICT
    assert "num_thread" not in options


def test_default_model_options_all_probes_failed():
    """Unknown hardware must not raise anything - behave exactly like before."""
    options = default_model_options(HW_ALL_PROBES_FAILED)
    assert "num_ctx" not in options
    assert "num_thread" not in options
    assert options == {"num_predict": DEFAULT_NUM_PREDICT}


def test_default_model_options_only_ever_raises_num_ctx():
    """num_ctx is omitted (so Ollama's 4096 default applies) when RAM is low/unknown."""
    for ram in [None, 0, 4 * GIB, 8 * GIB, MIN_RAM_FOR_RAISED_NUM_CTX - 1]:
        hardware = {"logical_cpus": 8, "physical_cpus": 4, "total_ram_bytes": ram, "notes": []}
        assert "num_ctx" not in default_model_options(hardware)


def test_default_model_options_raises_num_ctx_at_ram_threshold():
    hardware = dict(HW_SMALL_4CORE_8GB, total_ram_bytes=MIN_RAM_FOR_RAISED_NUM_CTX)
    assert default_model_options(hardware)["num_ctx"] == NUM_CTX_RAISED


def test_default_model_options_is_pure_and_never_mutates_input():
    hardware = dict(HW_THIS_MACHINE)
    before = dict(hardware)
    assert default_model_options(hardware) == default_model_options(hardware)
    assert hardware == before


def test_default_model_options_includes_num_thread_only_when_override_set(monkeypatch):
    assert "num_thread" not in default_model_options(HW_THIS_MACHINE)
    monkeypatch.setattr(ollama_utils, "NUM_THREAD_OVERRIDE", 12)
    assert default_model_options(HW_THIS_MACHINE)["num_thread"] == 12


# ---------------------------------------------------------------------------
# build_chat_payload() regression guard
# ---------------------------------------------------------------------------

def test_build_chat_payload_options_unchanged_without_new_arguments():
    """Existing callers see byte-identical options; no keep_alive leaks in.

    This is the guard flagged at tests/test_ollama_utils.py:104-123 - it must keep
    passing as the new (default-None) parameters are added.
    """
    payload = build_chat_payload(messages=[{"role": "user", "content": "hi"}], tools=[])
    assert payload["options"] == {"temperature": DEFAULT_TEMPERATURE, "seed": DEFAULT_SEED}
    assert "keep_alive" not in payload


def test_build_chat_payload_omits_new_options_when_explicitly_none():
    payload = build_chat_payload(
        messages=[],
        tools=[],
        num_ctx=None,
        num_predict=None,
        num_thread=None,
        keep_alive=None,
    )
    assert payload["options"] == {"temperature": DEFAULT_TEMPERATURE, "seed": DEFAULT_SEED}
    assert "keep_alive" not in payload


def test_build_chat_payload_emits_options_and_top_level_keep_alive():
    """keep_alive must be top-level: inside "options" Ollama rejects it."""
    payload = build_chat_payload(
        messages=[],
        tools=[],
        num_ctx=8192,
        num_predict=512,
        num_thread=12,
        keep_alive="30m",
    )
    assert payload["options"] == {
        "temperature": DEFAULT_TEMPERATURE,
        "seed": DEFAULT_SEED,
        "num_ctx": 8192,
        "num_predict": 512,
        "num_thread": 12,
    }
    assert payload["keep_alive"] == "30m"
    assert "keep_alive" not in payload["options"]


