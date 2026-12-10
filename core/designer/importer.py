"""Import .dss files into a Circuit by round-tripping through the engine.

OpenDSS's own parser handles continuations, abbreviations, `like=`, redirects
and case, so we compile the file(s) and read the model back through the API
instead of hand-parsing. Multiple files may be supplied so `Redirect`ed
companions (line codes, bus coordinates) resolve; they are all written into
one temp directory and the file that defines the circuit is compiled.

Layout: if the model carries bus coordinates (BusCoords), busbars get real
positions (normalized to a drawing-sized canvas); otherwise positions are
left unset and the frontend auto-layouts.
"""
from __future__ import annotations

import re
import shutil
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import opendssdirect as dss

from core.designer import engine, passthrough
from core.designer.connectivity import sanitize_name
from core.designer.dss_property_names import (
    CONNECTIVITY_PROPS,
    NEVER_EXTRA,
    PER_WINDING_PROPS,
    resolve_name,
)
from core.designer.model import Circuit, CircuitEdge, CircuitNode, LineCodeSpec, LoadShapeSpec, Position
from core.designer.grounding import imported_ground_terminals
from core.designer.normalize import normalize_element_params
from core.designer.phasing import phasing_from_suffix
from core.loader import drain_engine_error

_UNIT_CODES = {0: "none", 1: "mi", 2: "kft", 3: "km", 4: "m", 5: "ft", 6: "in", 7: "cm"}

SUPPORTED_PREFIXES = ("vsource.", "transformer.", "line.", "load.",
                      "capacitor.", "reactor.", "generator.", "pvsystem.", "storage.",
                      "regcontrol.", "fuse.", "recloser.", "relay.",
                      "tcc_curve.")

# Drawing-canvas size that geographic bus coordinates are normalized into.
_LAYOUT_W, _LAYOUT_H = 1800.0, 1200.0

_NODE_SUFFIX_RE = re.compile(r"^(\.\d+)+$")


class ImportFailure(Exception):
    """Import could not proceed; message is safe to show the user."""


def _base_bus(name: str) -> str:
    """Strip node suffixes: 'bus1.1.2.3' -> 'bus1'."""
    return name.split(".", 1)[0].lower()


def _node_suffix(name: str) -> str | None:
    """Extract '.1.2' from 'bus.1.2' (None when no explicit nodes given)."""
    base, dot, rest = name.partition(".")
    suffix = dot + rest if dot else ""
    return suffix if suffix and _NODE_SUFFIX_RE.match(suffix) else None


def _record_phasing(params: dict[str, Any], suffixes: Sequence[str | None],
                    raw_keys: Sequence[str], *, carry: bool = True) -> None:
    """Record how an imported element connects to its phases.

    Node suffixes become a `phasing` pin -- letters, the thing the editor's
    phase picker edits -- whenever the letters can say exactly what the text
    said. A pin has to survive the round trip unchanged, so this is stricter
    than it looks: a series element carries one phasing through every
    terminal, so every terminal must agree (`carry`); a transformer's pin
    applies to its primary only, so the other winding must be bare.

    Everything else -- a neutral, a centre tap, a transposition between two
    terminals -- keeps the raw text it arrived with, which the compiler still
    honours and the picker leaves alone rather than silently dropping a node.
    """
    head = suffixes[0]
    rest = suffixes[1:]
    pin = phasing_from_suffix(head)
    agrees = all(s == head for s in rest) if carry else not any(rest)
    if pin and agrees:
        params["phasing"] = pin
        return
    # Deliberately not strict: a switch offers one raw key for its two
    # terminals, since it takes a single node list for both ends.
    for key, suffix in zip(raw_keys, suffixes, strict=False):
        if suffix:
            params[key] = suffix


def _find_main(files: list[dict[str, str]]) -> dict[str, str]:
    circuit_re = re.compile(r"new\s+(object\s*=\s*)?circuit", re.IGNORECASE)
    for f in files:
        if circuit_re.search(f.get("text", "")):
            return f
    raise ImportFailure(
        "None of the selected files defines a circuit (no 'New Circuit.' statement). "
        "Select the feeder's main .dss file (plus any files it references).")


# Commands that write files, spawn processes, or repoint the engine. An import
# describes a circuit; it is data, not a program, so none of these are needed.
_FORBIDDEN = {
    "save", "export", "dump", "show", "plot", "visualize", "fileedit",
    "docmd", "dosimplecmd", "doscmd", "cd",
}

# Leading commands that name a companion file. buscoords/latloncoords are
# cosmetic (bus positions), so a missing one is a warning, not a failure.
_COSMETIC_REFS = {"buscoords", "latloncoords"}
# The file name may be bare, quoted, or wrapped in () or [] -- EPRI's own
# IEEE 123-bus run file writes `Compile (IEEE123Master.dss)`.
_REF_LINE_RE = re.compile(
    r'^(\s*)(redirect|compile|buscoords|latloncoords)(\s+)["(\[]?([^"()\[\]\s]+)["\])]?(.*)$',
    re.IGNORECASE)

# Property forms that name a data file: `mult=(file=shape.csv)`, `(file=x)`,
# `csvfile=x`, `sngfile=`, `dblfile=`. `\bfile` does not match inside
# "csvfile" (the preceding 'v' is a word character), so both are needed.
_FILE_PARAM_RE = re.compile(r'\bfile\s*=\s*"?([^"\s,\)\]]+)', re.IGNORECASE)
_CSVFILE_PARAM_RE = re.compile(
    r'\b(?:csvfile|sngfile|dblfile)\s*=\s*"?([^"\s,\)\]]+)', re.IGNORECASE)

_LEADING_RE = re.compile(r'^\s*([A-Za-z_]+)')
_SET_BAD_RE = re.compile(r'^\s*set\b.*\b(datapath|editor)\s*=', re.IGNORECASE)
_DLL_RE = re.compile(r'\bdll\s*=', re.IGNORECASE)

# Uploaded filenames land in a temp dir; keep them boring.
_SAFE_NAME_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}')


def _is_comment(line: str) -> bool:
    t = line.lstrip()
    return not t or t.startswith("!") or t.startswith("//")


def _basename(ref: str) -> str:
    return Path(ref.replace("\\", "/")).name


def _sanitize_dss_text(text: str, provided: set[str]) -> tuple[str, list[str]]:
    """Make one uploaded .dss file safe to hand to the OpenDSS compiler.

    Every file reference is rewritten to its *basename*, so a path trying to
    leave the import temp directory ("../../etc/passwd") simply resolves to a
    name inside it. That is a normalization, not a blocklist, which is why it
    holds: there is no traversal spelling that survives it. A basename that was
    not uploaded is then reported as a missing companion file.

    Applied to every uploaded file, not just the one defining the circuit --
    otherwise a second file can redirect wherever it likes.
    """
    warnings: list[str] = []
    missing: list[str] = []
    out_lines: list[str] = []

    def rewrite(match: re.Match[str]) -> str:
        ref = match.group(1)
        base = _basename(ref)
        if base.lower() not in provided:
            missing.append(ref)
            return match.group(0)
        return match.group(0).replace(ref, base)

    for line in text.splitlines():
        if _is_comment(line):
            out_lines.append(line)
            continue

        lead = _LEADING_RE.match(line)
        verb = lead.group(1).lower() if lead else ""
        if verb in _FORBIDDEN:
            # Commented out rather than refused: real feeders routinely end
            # with `solve`/`export`/`show`, and none of it contributes to the
            # diagram. Skipping keeps those files importable; the line never
            # reaches the engine either way.
            warnings.append(
                f"Ignored '{verb}' — an import reads the circuit "
                "definition only, it does not run scripts.")
            out_lines.append("! " + line)
            continue
        if _SET_BAD_RE.match(line) or _DLL_RE.search(line):
            warnings.append(f"Ignored an unsupported directive: {line.strip()[:80]}")
            out_lines.append("! " + line)
            continue

        # Leading `redirect foo/bar.dss` -> `redirect bar.dss`
        m = _REF_LINE_RE.match(line)
        if m:
            indent, kind, gap, ref, rest = m.groups()
            base = _basename(ref)
            if base.lower() in provided:
                out_lines.append(f"{indent}{kind}{gap}{base}{rest}")
            elif kind.lower() in _COSMETIC_REFS:
                label = "BusCoords" if kind.lower() == "buscoords" else kind
                warnings.append(
                    f"Skipped '{label} {ref}' — file not provided, "
                    "so no geographic layout.")
                out_lines.append("! " + line)
            else:
                missing.append(ref)
                out_lines.append(line)
            continue

        line = _FILE_PARAM_RE.sub(rewrite, line)
        line = _CSVFILE_PARAM_RE.sub(rewrite, line)
        out_lines.append(line)

    if missing:
        raise ImportFailure(
            "This file references other files that were not selected: "
            + ", ".join(sorted(set(missing)))
            + ". Select the main .dss file AND those files together "
            "(Ctrl+click in the file dialog).")
    return "\n".join(out_lines), warnings


def import_dss(text: str) -> dict[str, Any]:
    """Single-file convenience wrapper (kept for API back-compat and tests)."""
    return import_dss_files([{"name": "main.dss", "text": text}])


@engine.on_engine_thread
def import_dss_files(files: list[dict[str, Any]]) -> dict[str, Any]:
    cleaned: list[dict[str, str]] = []
    for f in files:
        raw = str(f.get("name") or "file.dss")
        name = _basename(raw)
        # ".." survives basename stripping and "." collapses to "", both of
        # which name a directory -- writing to one crashes the import.
        if not _SAFE_NAME_RE.fullmatch(name):
            raise ImportFailure(
                f"'{raw}' is not a usable file name. Rename the file to plain "
                "letters, digits, dots, dashes or underscores and try again.")
        cleaned.append({"name": name, "text": str(f.get("text", ""))})
    files = cleaned
    if not files:
        raise ImportFailure("No files were provided.")
    main = _find_main(files)
    provided = {f["name"].lower() for f in files}

    # Sanitize *every* file: a companion file gets compiled too, via the main
    # file's redirect, so checking only the main one leaves the door open.
    warnings: list[str] = []
    for f in files:
        f["text"], warns = _sanitize_dss_text(f["text"], provided)
        warnings.extend(warns)

    with engine.dss_guard():
        engine._ensure_init()
        tmpdir = Path(tempfile.mkdtemp(prefix="opendss_import_"))
        try:
            for f in files:
                (tmpdir / f["name"]).write_text(f["text"], encoding="utf-8")
            # An error an earlier call left unread belongs to that call; consume
            # it so what follows reports only THIS file's compile.
            drain_engine_error()
            dss.Text.Command("clear")
            try:
                dss.Text.Command(f'compile "{tmpdir / main["name"]}"')
            except Exception as exc:
                raise ImportFailure(f"OpenDSS could not compile the file: {exc}") from exc
            # With exceptions off - the state every earlier compile in the process
            # leaves the engine in - a file OpenDSS stopped reading raises nothing:
            # the message just sits in the engine, the model behind it is only
            # PARTIAL, and the unread error then fails the next Compile of a
            # drawing that never mentioned the file. Read it here, in both modes,
            # and refuse with the engine's own words instead.
            compile_error = drain_engine_error()
            if compile_error:
                raise ImportFailure(
                    "OpenDSS could not compile the file: "
                    + " ".join(compile_error.split()))
            file_props = _extract_file_props(files, main["name"])
            result = _read_model_back(warnings, file_props=file_props)
            _keep_passthrough(result, files, main["name"])
        finally:
            # Compiling moved OpenDSS's working dir into tmpdir; move it back
            # so the directory can be removed (best-effort — it's in temp).
            try:
                dss.Basic.DataPath(str(engine.WORKDIR))
            except Exception:
                pass
            shutil.rmtree(tmpdir, ignore_errors=True)
    return result


def _referenced_files(text: str) -> list[str]:
    """Every companion file one .dss names, in file order, de-duplicated.

    The same lines `_sanitize_dss_text` rewrites: `redirect`/`compile` and the
    cosmetic `buscoords`/`latloncoords`. Used to gather a file's companions from
    the directory it sits in; nothing here decides whether they are needed.
    """
    found: list[str] = []
    for line in text.splitlines():
        if _is_comment(line):
            continue
        match = _REF_LINE_RE.match(line)
        if not match:
            continue
        ref = _basename(match.group(4))
        if ref and ref.lower() not in [f.lower() for f in found]:
            found.append(ref)
    return found


def import_dss_path(path: str | Path) -> dict[str, Any]:
    """Import the `.dss` at `path`, with the companion files it names.

    A feeder is rarely one file: the 13-bus redirects to `IEEELineCodes.DSS` and
    takes its bus positions from `IEEE13Node_BusXY.csv`. `File > Open` lets the
    user pick the one file they recognise, so every file it names is read from the
    same directory when it is there, and named refs are followed to the end (a
    master that redirects to another master, up to a repeat).

    A named file that is NOT there is deliberately left out of the list rather
    than refused here: `import_dss_files` already refuses a missing redirect and
    warns about a missing BusCoords, by name, which is the message the user needs.
    """
    main = Path(path)
    try:
        text = main.read_text(encoding="utf-8")
    except OSError as exc:
        raise ImportFailure(f"cannot read {main.name}: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise ImportFailure(
            f"{main.name} is not UTF-8 text ({exc}). Save it as UTF-8 or ASCII "
            "and open it again.") from exc

    files = [{"name": main.name, "text": text}]
    seen = {main.name.lower()}
    queue = _referenced_files(text)
    while queue:
        ref = queue.pop(0)
        if ref.lower() in seen:
            continue
        seen.add(ref.lower())
        beside = main.parent / ref
        if not beside.is_file():
            continue
        try:
            files.append({"name": ref, "text": beside.read_text(encoding="utf-8")})
        except UnicodeDecodeError as exc:
            raise ImportFailure(
                f"{ref}, referenced by {main.name}, is not UTF-8 text ({exc}). "
                "Save it as UTF-8 or ASCII and open the feeder again.") from exc
        queue.extend(_referenced_files(files[-1]["text"]))
    return import_dss_files(files)


def _keep_passthrough(result: dict[str, Any], files: list[dict[str, str]], main: str) -> None:
    """Keep what the diagram cannot show -- unmodelled elements and the
    file's comments -- on the imported circuit (see core/passthrough.py)."""
    unsupported = {u.split(" ")[0].lower() for u in result["unsupported"]}
    entries, comments = passthrough.collect(files, main, unsupported)
    result["circuit"]["passthrough"] = [e.model_dump() for e in entries]
    result["circuit"]["comments"] = comments
    kept = {e.name.lower() for e in entries}
    result["passthrough"] = [e.name for e in entries]
    # Whatever could not be found in the text (defined by some construct the
    # scan does not follow) is still reported as dropped.
    result["unsupported"] = [
        u for u in result["unsupported"] if u.split(" ")[0].lower() not in kept]


def _prop(full_name: str, prop: str) -> str:
    """Read one property off an element by name, for the ones the typed API
    does not expose (recloser curves, everything on a relay)."""
    dss.Text.Command(f"? {full_name}.{prop}")
    return dss.Text.Result().strip()


def _active_float(prop: str, default: float) -> float:
    """Numeric property of the ACTIVE element; `default` when blank/junk."""
    raw = dss.Properties.Value(prop) or ""
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def _read_tcc_curves() -> dict[str, dict[str, Any]]:
    """Time-current curves the file defined, which is every curve the engine
    now holds minus the ten it ships with."""
    from core.designer.compiler import ALL_BUILTIN_CURVES

    out: dict[str, dict[str, Any]] = {}
    try:
        dss.Text.Command("select tcc_curve.tlink")
        names = [str(n).lower() for n in dss.ActiveClass.AllNames()]
    except Exception:
        return out
    for name in names:
        if name in ALL_BUILTIN_CURVES:
            continue
        mult = _num_array(f"tcc_curve.{name}.c_array")
        secs = _num_array(f"tcc_curve.{name}.t_array")
        n = min(len(mult), len(secs))
        if n >= 2:
            out[name] = {"multiples": mult[:n], "seconds": secs[:n],
                         "source": "imported"}
    return out


def _num_array(query: str) -> list[float]:
    dss.Text.Command(f"? {query}")
    raw = dss.Text.Result().strip().strip("[]")
    out: list[float] = []
    for tok in raw.split():
        try:
            out.append(float(tok))
        except ValueError:
            continue
    return out


def _all_of_class(cls: str) -> list[str]:
    """Every object of a class, disabled ones included.

    The typed iterators (`Fuses.First()/Next()`) walk only enabled objects, so
    a blown fuse -- which is modelled as a disabled control over an open switch
    -- was invisible to them, and came back as a plain breaker. AllNames does
    list it, and property queries work on it.
    """
    try:
        names = {
            "fuse": dss.Fuses.AllNames,
            "recloser": dss.Reclosers.AllNames,
            "relay": dss.Relays.AllNames,
        }[cls]()
    except Exception:
        return []
    return [str(n) for n in names if n]


def _read_protection(warnings: list[str]) -> dict[str, tuple[str, dict[str, Any]]]:
    """Protective devices, keyed by the switch they operate.

    Each is modelled in the diagram as one element -- the switch plus its
    control -- so the caller turns the switch it names into that element type
    rather than into a plain breaker. Everything is read by property query
    rather than through the typed API, because those skip disabled controls.
    """
    devices: dict[str, tuple[str, dict[str, Any]]] = {}

    for name in _all_of_class("fuse"):
        full = f"fuse.{name}"
        line = _switched_line(_prop(full, "switchedobj"))
        if line:
            devices[line] = ("fuse", {
                "fusecurve": _prop(full, "fusecurve").lower(),
                "ratedcurrent": _to_float(_prop(full, "ratedcurrent"), 65.0),
                "delay": _to_float(_prop(full, "delay")),
            })

    for name in _all_of_class("recloser"):
        full = f"recloser.{name}"
        line = _switched_line(_prop(full, "switchedobj"))
        if line:
            devices[line] = ("recloser", {
                "phasefast": _prop(full, "phasefast").lower(),
                "phasedelayed": _prop(full, "phasedelayed").lower(),
                # No curve means no ground unit, as on a relay.
                "groundfast": _prop(full, "groundfast").lower() or "none",
                "grounddelayed": _prop(full, "grounddelayed").lower() or "none",
                "phasetrip": _to_float(_prop(full, "phasetrip"), 100.0),
                "groundtrip": _to_float(_prop(full, "groundtrip"), 50.0),
                "numfast": int(_to_float(_prop(full, "numfast"), 1.0)),
                "shots": int(_to_float(_prop(full, "shots"), 4.0)),
                "delay": _to_float(_prop(full, "delay")),
            })

    for name in _all_of_class("relay"):
        full = f"relay.{name}"
        line = _switched_line(_prop(full, "switchedobj"))
        kind = _prop(full, "type").lower()
        if line and kind.startswith("current"):
            devices[line] = ("relay", {
                "phasecurve": _prop(full, "phasecurve").lower(),
                "phasetrip": _to_float(_prop(full, "phasetrip"), 200.0),
                "groundcurve": _prop(full, "groundcurve").lower() or "none",
                "groundtrip": _to_float(_prop(full, "groundtrip"), 50.0),
                "delay": _to_float(_prop(full, "delay")),
            })
        elif line:
            warnings.append(
                f"Relay.{name} is a '{kind}' relay; only overcurrent relays are "
                "modelled, so it was imported as a plain switch.")

    return devices


def _switched_line(raw: str) -> str | None:
    name = str(raw)
    return name.split(".", 1)[1].lower() if name.lower().startswith("line.") else None


def _to_float(raw: str, default: float = 0.0) -> float:
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def _carry_if_file_set(params: dict[str, Any], raw_pairs: list[tuple[str, str]],
                       kind: str, wanted: dict[str, str]) -> None:
    """Copy a property into params only when the .dss file actually set it.

    `wanted` maps a params key to the DSS property name to read from the engine.
    A property whose OpenDSS default is derived (e.g. capacitor normamps from
    kvar/kV) has a real computed value even when the file never stated it, so it
    must NOT be carried - only a name the raw file spelled out is, and the
    engine's canonical value for it is read back (Step 5).
    """
    present = set()
    for raw_key, _raw_val in raw_pairs:
        canonical = resolve_name(kind, raw_key)
        present.add((canonical or raw_key).lower())
    for param_key, dss_name in wanted.items():
        if dss_name.lower() in present:
            value = _to_float(dss.Properties.Value(dss_name), 0.0)
            if value:
                params[param_key] = value


#: OpenDSS per-winding tap defaults: a winding at these is "untapped", so the
#: importer must not record a tap the file never moved (VERIFIED_6A, mintap/maxtap
#: are scalars applied to every winding, so they ride on winding 0 only).
_TAP_DEFAULTS = {"tap": 1.0, "mintap": 0.9, "maxtap": 1.1, "numtaps": 32}


def _read_winding_taps(params: dict[str, Any], windings: list[dict], nwdg: int) -> None:
    """Carry per-winding tap/mintap/maxtap/numtaps when the file set them.

    Only for a transformer WITHOUT an absorbed regulator: a regulator's winding-2
    tap is driven by the RegControl's `tapnum` (VERIFIED_6A: tap = 1 + tapnum*0.00625),
    never stored as an independent pu tap. Callers pass the transformer branch only.
    """
    taps = []
    for w in range(1, nwdg + 1):
        dss.Transformers.Wdg(w)
        taps.append(dss.Transformers.Tap())
    if all(t == _TAP_DEFAULTS["tap"] for t in taps):
        return
    for winding, tap in zip(windings, taps):
        winding["tap"] = tap
    # mintap/maxtap/numtaps are scalars in OpenDSS (one value for all windings),
    # so they are recorded once, on winding 0, and only when non-default.
    dss.Transformers.Wdg(1)
    for key, api in (("mintap", dss.Transformers.MinTap),
                     ("maxtap", dss.Transformers.MaxTap),
                     ("numtaps", dss.Transformers.NumTaps)):
        value = api()
        if value != _TAP_DEFAULTS[key]:
            windings[0][key] = value


def _read_winding_pctr(params: dict[str, Any], windings: list[dict], nwdg: int) -> None:
    """Carry per-winding %r when `%loadloss` cannot restore them.

    OpenDSS `%loadloss` splits equally across windings 1 and 2 only, so an
    equal 2-winding split is already lossless as `pctloadloss`. An unequal
    split, or any 3-winding unit (winding 3 would stay at the engine default
    0.2), is stored per winding so the compiler can emit `%Rs` instead.
    """
    pctrs = []
    for w in range(1, nwdg + 1):
        dss.Transformers.Wdg(w)
        pctrs.append(round(_to_float(dss.Properties.Value("%r"), 0.0), 9))
    if nwdg < 3 and len(set(pctrs)) <= 1:
        return
    for winding, pctr in zip(windings, pctrs):
        winding["pctr"] = pctr


def _read_tier3_props(params: dict[str, Any], nwdg: int) -> None:
    """Carry Tier-3 transformer props the file set off their defaults.

    `%noloadloss` / `%imag` default to 0 and `normhkva` / `emerghkva` default to
    1.1x / 1.5x the winding kVA, so a value equal to the default is left out -
    the compiler emits these only when present (Step 4, Step 6). Winding 1 is
    read for the kVA-derived defaults.
    """
    dss.Transformers.Wdg(1)
    base_kva = dss.Transformers.kVA()
    noload = _to_float(dss.Properties.Value("%noloadloss"), 0.0)
    if noload:
        params["pctnoloadloss"] = noload
    imag = _to_float(dss.Properties.Value("%imag"), 0.0)
    if imag:
        params["pctimag"] = imag
    normhkva = _to_float(dss.Properties.Value("normhkva"), 0.0)
    if normhkva and abs(normhkva - 1.1 * base_kva) > 1e-6:
        params["normhkva"] = normhkva
    emerghkva = _to_float(dss.Properties.Value("emerghkva"), 0.0)
    if emerghkva and abs(emerghkva - 1.5 * base_kva) > 1e-6:
        params["emerghkva"] = emerghkva



def _unflatten(values: list[float], n: int) -> list[list[float]] | None:
    """An n*n row-major list from the API into rows; None if it is not one."""
    vals = [float(v) for v in values]
    if n < 1 or len(vals) != n * n:
        return None
    return [[round(v, 9) for v in vals[i * n:(i + 1) * n]] for i in range(n)]


def _read_line_codes() -> dict[str, LineCodeSpec]:
    """Every LineCode the file defined, as the matrices the engine built from
    it. A code written as r1/x1/r0/x0 comes back as the balanced matrix those
    expand to, which is the same conductor; a code written as a matrix comes
    back exactly. Capacitance is included because the engine used it."""
    out: dict[str, LineCodeSpec] = {}
    i = dss.LineCodes.First()
    while i:
        name = dss.LineCodes.Name()
        n = int(dss.LineCodes.Phases())
        r = _unflatten(dss.LineCodes.Rmatrix(), n)
        x = _unflatten(dss.LineCodes.Xmatrix(), n)
        if r is not None and x is not None:
            amps = dss.LineCodes.NormAmps()
            out[name] = LineCodeSpec(
                nphases=n, units=_UNIT_CODES.get(dss.LineCodes.Units(), "none"),
                rmatrix=r, xmatrix=x, cmatrix=_unflatten(dss.LineCodes.Cmatrix(), n),
                normamps=float(amps) if amps else None, source="imported")
        i = dss.LineCodes.Next()
    return out


def _sequence_matches(matrix: list[list[float]] | None, z1: float, z0: float) -> bool:
    """True when `matrix` is what the engine builds from sequence values z1/z0:
    Zs = (2 z1 + z0) / 3 on the diagonal and Zm = (z0 - z1) / 3 off it. A
    line whose matrix says otherwise was defined by the matrix itself."""
    if matrix is None:
        return True
    zs = (2 * z1 + z0) / 3
    zm = (z0 - z1) / 3
    for i, row in enumerate(matrix):
        for j, v in enumerate(row):
            want = zs if i == j else zm
            if abs(v - want) > 1e-6 * max(abs(want), 1e-9) + 1e-12:
                return False
    return True


def _extract_file_props(files: list[dict[str, str]], main: str) -> dict[str, list[tuple[str, str]]]:
    """Extract raw property pairs from uploaded files in compile order."""
    texts = {f["name"].lower(): f["text"] for f in files}
    try:
        stmts, _ = passthrough._statements(texts, main)
    except Exception:
        return {}
    raw_props: dict[str, list[tuple[str, str]]] = {}
    for st in stmts:
        m = passthrough._NEW_RE.match(st.text) or passthrough._EDIT_RE.match(st.text)
        if not m:
            continue
        cls, name = m.group(1).lower(), m.group(2).lower()
        key = f"{cls}.{name}"
        body = st.text[m.end():]
        pairs = passthrough._PROP_RE.findall(body)
        if key not in raw_props:
            raw_props[key] = []
        raw_props[key].extend(pairs)
        if cls == "circuit":
            raw_props.setdefault("vsource.source", []).extend(pairs)
            raw_props.setdefault(f"vsource.{name}", []).extend(pairs)
    return raw_props


def _build_element_extras(
    kind: str,
    full_name: str,
    raw_pairs: list[tuple[str, str]],
    modelled_props: set[str],
    warnings: list[str],
) -> dict[str, str]:
    """Capture unmodelled properties into an extras dict, preserving original order."""
    extras: dict[str, str] = {}
    for raw_key, raw_val in raw_pairs:
        canonical = resolve_name(kind, raw_key)
        lookup = canonical.lower() if canonical else raw_key.lower()

        if lookup in modelled_props:
            continue

        if lookup in CONNECTIVITY_PROPS or raw_key.lower() in CONNECTIVITY_PROPS:
            warnings.append(f"{full_name}: excluded connectivity property '{raw_key}'")
            continue

        if lookup in NEVER_EXTRA or raw_key.lower() in NEVER_EXTRA:
            warnings.append(f"{full_name}: excluded directive '{raw_key}'")
            continue

        if kind in ("transformer", "regulator") and lookup in PER_WINDING_PROPS:
            warnings.append(f"{full_name}: excluded order-dependent winding property '{raw_key}'")
            continue

        extra_name = canonical if canonical else raw_key
        extras[extra_name] = raw_val

    return extras


def _read_model_back(warnings: list[str], file_props: dict[str, list[tuple[str, str]]] | None = None) -> dict[str, Any]:
    file_props = file_props or {}
    nodes: list[CircuitNode] = []
    edges: list[CircuitEdge] = []
    bus_node_ids: dict[str, str] = {}
    counter = {"n": 0, "e": 0}

    def node_id() -> str:
        counter["n"] += 1
        return f"imp_n{counter['n']}"

    def edge_id() -> str:
        counter["e"] += 1
        return f"imp_e{counter['e']}"

    def busbar_for(bus: str) -> str:
        bus = _base_bus(bus)
        if bus not in bus_node_ids:
            nid = node_id()
            bus_node_ids[bus] = nid
            nodes.append(CircuitNode(id=nid, type="busbar", width=200,
                                     params={"name": bus}))
        return bus_node_ids[bus]

    def wire(a_id: str, a_handle: str, b_id: str, b_handle: str) -> None:
        edges.append(CircuitEdge(
            id=edge_id(), type="wire",
            source=a_id, sourceHandle=a_handle,
            target=b_id, targetHandle=b_handle))

    unsupported: list[str] = []

    # Loadshapes (general DSS objects, not circuit elements — read first so
    # element `daily=` references can be matched case-insensitively).
    load_shapes: dict[str, LoadShapeSpec] = {}
    i = dss.LoadShape.First()
    while i:
        shape_name = dss.LoadShape.Name()
        if shape_name.lower() != "default":  # built-in shape, always present
            interval = dss.LoadShape.MinInterval() or dss.LoadShape.HrInterval() * 60
            load_shapes[shape_name] = LoadShapeSpec(
                intervalMin=round(interval or 60.0, 4),
                points=[round(v, 6) for v in dss.LoadShape.PMult()])
        i = dss.LoadShape.Next()
    shapes_lower = {k.lower(): k for k in load_shapes}

    def daily_shape() -> str | None:
        """The active element's daily shape, as a loadShapes key (or None)."""
        raw = dss.Properties.Value("daily").strip()
        return shapes_lower.get(raw.lower()) if raw else None

    # Vsources
    i = dss.Vsources.First()
    while i:
        name = dss.Vsources.Name()
        dss.Circuit.SetActiveElement(f"vsource.{name}")
        buses = dss.CktElement.BusNames()
        nid = node_id()
        # Short-circuit strength is what sets the source impedance. A source
        # written as R1/X1/R0/X0 reads back as the MVAsc the engine derived
        # from them, which re-emits to the same impedance (to the X/R ratio
        # the engine assumes, 4, which is negligible next to the value).
        params = {"name": name, "basekv": dss.Vsources.BasekV(),
                  "pu": dss.Vsources.PU(), "phases": dss.Vsources.Phases(),
                  "angle": dss.Vsources.AngleDeg(),
                  "mvasc3": _to_float(dss.Properties.Value("mvasc3"), 2000.0),
                  "mvasc1": _to_float(dss.Properties.Value("mvasc1"), 2100.0)}
        full = f"vsource.{name.lower()}"
        extras = _build_element_extras(
            "vsource", full, file_props.get(full, []),
            {"basekv", "pu", "phases", "angle", "mvasc3", "mvasc1"},
            warnings)
        if extras:
            params["extra"] = extras
        params = normalize_element_params("vsource", params, origin="import")
        nodes.append(CircuitNode(id=nid, type="vsource", params=params))
        if buses:
            wire(nid, "t1", busbar_for(buses[0]), "b0")
        i = dss.Vsources.Next()

    # RegControls, indexed by the transformer they act on: a controlled
    # transformer comes back as a regulator node rather than a transformer.
    reg_controls: dict[str, dict[str, Any]] = {}
    i = dss.RegControls.First()
    while i:
        xfmr = str(dss.RegControls.Transformer()).lower()
        reg_controls[xfmr] = {
            "name": dss.RegControls.Name(),
            "winding": dss.RegControls.Winding(),
            "vreg": dss.RegControls.ForwardVreg(),
            "band": dss.RegControls.ForwardBand(),
            "ptratio": dss.RegControls.PTRatio(),
            "ctprim": dss.RegControls.CTPrimary(),
            "r": dss.RegControls.ForwardR(),
            "x": dss.RegControls.ForwardX(),
            "maxtapchange": dss.RegControls.MaxTapChange(),
        }
        # delay / tapdelay / reversible / tapnum are carried only when the file moved them
        # off the OpenDSS defaults (15 s / 2 s / no / 0); otherwise the compiler would
        # emit numbers nobody typed (Step 3, Step 6 "emit only when present").
        delay = dss.RegControls.Delay()
        if delay != 15.0:
            reg_controls[xfmr]["delay"] = delay
        tapdelay = dss.RegControls.TapDelay()
        if tapdelay != 2.0:
            reg_controls[xfmr]["tapdelay"] = tapdelay
        if dss.RegControls.IsReversible():
            reg_controls[xfmr]["reversible"] = True
        tapnum = dss.RegControls.TapNumber()
        if tapnum != 0:
            reg_controls[xfmr]["tapnum"] = int(tapnum)
        i = dss.RegControls.Next()

    # Transformers (two or three windings; anything else reported)
    i = dss.Transformers.First()
    while i:
        name = dss.Transformers.Name()
        nwdg = dss.Transformers.NumWindings()
        dss.Circuit.SetActiveElement(f"transformer.{name}")
        raw_buses = dss.CktElement.BusNames()
        if nwdg not in (2, 3):
            unsupported.append(f"Transformer.{name} ({nwdg} windings)")
            i = dss.Transformers.Next()
            continue
        windings = []
        for w in range(1, nwdg + 1):
            dss.Transformers.Wdg(w)
            windings.append({"kv": dss.Transformers.kV(),
                             "kva": dss.Transformers.kVA(),
                             "conn": "delta" if dss.Transformers.IsDelta() else "wye"})
        bus_nodes = [_node_suffix(b) for b in raw_buses[:nwdg]]
        nid = node_id()
        # %loadloss reads back as the sum of the winding %r values, which is
        # what the compiler emits (the engine splits it equally again).
        params: dict[str, Any] = {
            "name": name, "phases": dss.CktElement.NumPhases(),
            "windings": windings, "xhl": dss.Transformers.Xhl(),
            "pctloadloss": _to_float(dss.Properties.Value("%loadloss"), 0.5)}
        if nwdg == 3:
            params["xht"] = dss.Transformers.Xht()
            params["xlt"] = dss.Transformers.Xlt()
        reg = reg_controls.get(name.lower())
        if reg is not None and nwdg != 2:
            # The regulator element is a two-winding unit by construction.
            warnings.append(f"RegControl on three-winding Transformer.{name} "
                            "was dropped; it is imported as a plain transformer.")
            reg = None
        # Same rule as _record_phasing, spelled out because the raw fallback
        # here is a per-winding list rather than one string: a regulator
        # carries one phasing through both terminals, so they must agree,
        # while a transformer's pin names its primary only and the secondary
        # must therefore be bare.
        pin = phasing_from_suffix(bus_nodes[0])
        agrees = (bus_nodes[0] == bus_nodes[1] if reg is not None
                  else not any(bus_nodes[1:]))
        if pin and agrees:
            params["phasing"] = pin
        elif any(bus_nodes):
            params["busNodes"] = bus_nodes
        full = f"transformer.{name.lower()}"
        if reg is not None:
            # The regulator's own editor carries one kv/kva pair, not a winding
            # list; the RegControl's name is dropped in favour of the
            # transformer's, which is what the compiler re-emits for both.
            params.pop("windings", None)
            params["kv"] = windings[0]["kv"]
            params["kva"] = windings[0]["kva"]
            params["conn"] = windings[0]["conn"]
            for key, value in reg.items():
                if key != "name":
                    params[key] = value
            extras = _build_element_extras(
                "regulator", full, file_props.get(full, []),
                {"phases", "windings", "xhl", "%loadloss", "kv", "kva", "conn",
                 "vreg", "band", "ptratio", "ctprim", "r", "x", "maxtapchange",
                 "winding", "delay", "tapdelay", "reversible", "tapnum"},
                warnings)
            if extras:
                params["extra"] = extras
            params = normalize_element_params("regulator", params, origin="import")
            nodes.append(CircuitNode(id=nid, type="regulator", params=params))
        else:
            # Per-winding tap / %r, only when the file moved them off the
            # OpenDSS defaults (a plain transformer must not grow tap=1.0 rows
            # it never had). A regulator's tap is the RegControl's tapnum, so
            # this branch - the no-regulator path - is the only one that reads
            # them (VERIFIED_6A).
            _read_winding_taps(params, windings, nwdg)
            _read_winding_pctr(params, windings, nwdg)
            _read_tier3_props(params, nwdg)
            extras = _build_element_extras(
                "transformer", full, file_props.get(full, []),
                {"phases", "windings", "xhl", "xht", "xlt", "%loadloss",
                 "%r", "%rs", "tap", "taps", "mintap", "maxtap", "numtaps",
                 "%noloadloss", "%imag", "normhkva", "emerghkva"},
                warnings)
            if extras:
                params["extra"] = extras
            params = normalize_element_params("transformer", params, origin="import")
            nodes.append(CircuitNode(id=nid, type="transformer", params=params))
        for term, bus in enumerate(raw_buses[:nwdg]):
            wire(nid, f"t{term + 1}", busbar_for(bus), "b0")
        i = dss.Transformers.Next()

    protection = _read_protection(warnings)

    # Lines: switches become breaker nodes (or the protective device that
    # switches them), others become line edges. Line codes travel with the
    # circuit, but only the ones a line uses: a shared code library (the IEEE
    # feeders all redirect to one file of thirty) would otherwise arrive whole
    # in every circuit that touched it.
    all_codes = _read_line_codes()
    all_codes_lower = {k.lower(): k for k in all_codes}
    used_codes: dict[str, LineCodeSpec] = {}
    i = dss.Lines.First()
    while i:
        name = dss.Lines.Name()
        raw1, raw2 = dss.Lines.Bus1(), dss.Lines.Bus2()
        b1, b2 = _base_bus(raw1), _base_bus(raw2)
        is_switch = bool(getattr(dss.Lines, "IsSwitch", lambda: False)())
        if is_switch:
            dss.Circuit.SetActiveElement(f"line.{name}")
            closed = not dss.CktElement.IsOpen(1, 0)
            nid = node_id()
            kind, device = protection.get(name.lower(), ("breaker", {}))
            # A switch's impedance is tiny but a trunk has several in series;
            # the file's values ride along so the export says what the file said.
            params = {"name": name, "closed": closed,
                      "normamps": dss.Lines.NormAmps(),
                      "phases": dss.Lines.Phases(),
                      "r1": dss.Lines.R1(), "x1": dss.Lines.X1(),
                      "r0": dss.Lines.R0(), "x0": dss.Lines.X0(),
                      "c1": dss.Lines.C1(), "c0": dss.Lines.C0(),
                      "length": dss.Lines.Length(),
                      "units": _UNIT_CODES.get(dss.Lines.Units(), "none"),
                      **device}
            # A switch takes one node list for both of its ends -- it sits
            # inside a single lateral -- so only the first raw key is used.
            _record_phasing(params, [_node_suffix(raw1), _node_suffix(raw2)],
                            ["busNodes"])
            full = f"line.{name.lower()}"
            extras = _build_element_extras(
                kind, full, file_props.get(full, []),
                {"closed", "normamps", "phases", "r1", "x1", "r0", "x0",
                 "c1", "c0", "length", "units", "fusecurve", "ratedcurrent",
                 "delay", "phasefast", "phasedelayed", "groundfast",
                 "grounddelayed", "phasetrip", "groundtrip", "numfast",
                 "shots", "phasecurve", "groundcurve", "type"},
                warnings)
            if extras:
                params["extra"] = extras
            params = normalize_element_params(kind, params, origin="import")
            nodes.append(CircuitNode(id=nid, type=kind, params=params))
            wire(nid, "t1", busbar_for(b1), "b0")
            wire(nid, "t2", busbar_for(b2), "b0")
        else:
            units = _UNIT_CODES.get(dss.Lines.Units(), "none")
            nph = int(dss.Lines.Phases())
            params = {"name": name, "length": dss.Lines.Length(),
                       "units": units, "normamps": dss.Lines.NormAmps(),
                       "emergamps": _to_float(dss.Properties.Value("EmergAmps"), 0.0),
                       "phases": nph}
            # Where the impedance lives. A line naming a code takes it from
            # the circuit's copy of that code; one built from a LineGeometry
            # gets a code named after the geometry, shared with every line on
            # it; one that wrote its own matrix gets a code of its own name.
            # Only a line defined by sequence values keeps r1/x1/r0/x0 on the
            # line, because for any other the engine reports its defaults.
            linecode = dss.Lines.LineCode()
            geometry = dss.Lines.Geometry() or dss.Lines.Spacing()
            rm = _unflatten(dss.Lines.RMatrix(), nph)
            xm = _unflatten(dss.Lines.XMatrix(), nph)
            r1, x1, r0, x0 = (dss.Lines.R1(), dss.Lines.X1(),
                              dss.Lines.R0(), dss.Lines.X0())
            if linecode and linecode.lower() in all_codes_lower:
                code_name = all_codes_lower[linecode.lower()]
                params["linecode"] = code_name
                used_codes[code_name] = all_codes[code_name]
            elif rm is not None and xm is not None and (
                    geometry or not (_sequence_matches(rm, r1, r0)
                                     and _sequence_matches(xm, x1, x0))):
                code_name = f"geom_{geometry}" if geometry else name
                if code_name not in used_codes:
                    amps = dss.Lines.NormAmps()
                    used_codes[code_name] = LineCodeSpec(
                        nphases=nph, units=units, rmatrix=rm, xmatrix=xm,
                        cmatrix=_unflatten(dss.Lines.CMatrix(), nph),
                        normamps=float(amps) if amps else None,
                        source=f"geometry:{geometry}" if geometry else "line matrix")
                params["linecode"] = code_name
            else:
                params.update({"r1": r1, "x1": x1, "r0": r0, "x0": x0,
                               "c1": dss.Lines.C1(), "c0": dss.Lines.C0()})
                if linecode:
                    # A code the file named but the engine no longer holds;
                    # keep the tag so the export still says where it came from.
                    params["linecode"] = linecode
            _record_phasing(params, [_node_suffix(raw1), _node_suffix(raw2)],
                            ["nodes1", "nodes2"])
            full = f"line.{name.lower()}"
            extras = _build_element_extras(
                "line", full, file_props.get(full, []),
                {"length", "units", "normamps", "emergamps", "phases", "linecode",
                 "r1", "x1", "r0", "x0", "c1", "c0", "geometry", "spacing"},
                warnings)
            if extras:
                params["extra"] = extras
            params = normalize_element_params("line", params, origin="import")
            edges.append(CircuitEdge(
                id=edge_id(), type="line",
                source=busbar_for(b1), sourceHandle="b0",
                target=busbar_for(b2), targetHandle="b0",
                params=params))
        i = dss.Lines.Next()

    # Loads (exact node connections like '.1.2' preserved via busNodes)
    i = dss.Loads.First()
    while i:
        name = dss.Loads.Name()
        dss.Circuit.SetActiveElement(f"load.{name}")
        buses = dss.CktElement.BusNames()
        nid = node_id()
        params = {"name": name, "kv": dss.Loads.kV(), "kw": dss.Loads.kW(),
                  "pf": dss.Loads.PF(),
                  # kvar is kept alongside pf: the file may have given either,
                  # and kvar round-trips exactly where a re-derived pf (6
                  # significant digits) cannot.
                  "kvar": dss.Loads.kvar(),
                  "conn": "delta" if dss.Loads.IsDelta() else "wye",
                  "phases": dss.CktElement.NumPhases(),
                  "model": dss.Loads.Model(),
                  # Below this the engine swaps the load model for constant
                  # impedance; the file's value decides where that happens.
                  "vminpu": dss.Loads.Vminpu(),
                  "vmaxpu": dss.Loads.Vmaxpu()}
        shape = daily_shape()
        if shape:
            params["loadshape"] = shape
        if buses:
            _record_phasing(params, [_node_suffix(buses[0])], ["busNodes"])
        full = f"load.{name.lower()}"
        extras = _build_element_extras(
            "load", full, file_props.get(full, []),
            {"kv", "kw", "pf", "kvar", "conn", "phases", "model",
             "vminpu", "vmaxpu", "daily", "yearly", "duty"},
            warnings)
        if extras:
            params["extra"] = extras
        params = normalize_element_params("load", params, origin="import")
        nodes.append(CircuitNode(id=nid, type="load", params=params))
        if buses:
            wire(nid, "t1", busbar_for(buses[0]), "b0")
        i = dss.Loads.Next()

    # Capacitors (shunt only; series caps are exotic enough to report)
    i = dss.Capacitors.First()
    while i:
        name = dss.Capacitors.Name()
        dss.Circuit.SetActiveElement(f"capacitor.{name}")
        buses = dss.CktElement.BusNames()
        nid = node_id()
        params = {"name": name, "kv": dss.Capacitors.kV(),
                  "kvar": dss.Capacitors.kvar(),
                  "conn": "delta" if dss.Capacitors.IsDelta() else "wye",
                  "phases": dss.CktElement.NumPhases(),
                  "numsteps": dss.Capacitors.NumSteps()}
        if buses:
            _record_phasing(params, [_node_suffix(buses[0])], ["busNodes"])
        full = f"capacitor.{name.lower()}"
        # normamps / emergamps are carried only when the file set them: their
        # OpenDSS default is derived from kvar/kV, so an untouched bank has a
        # real (computed) rating that the drawing never stated and must not
        # re-emit (Step 5).
        _carry_if_file_set(params, file_props.get(full, []), "capacitor",
                           {"normamps": "normamps", "emergamps": "emergamps"})
        extras = _build_element_extras(
            "capacitor", full, file_props.get(full, []),
            {"kv", "kvar", "conn", "phases", "numsteps", "normamps", "emergamps"},
            warnings)
        if extras:
            params["extra"] = extras
        params = normalize_element_params("capacitor", params, origin="import")
        nodes.append(CircuitNode(id=nid, type="capacitor", params=params))
        if buses:
            wire(nid, "t1", busbar_for(buses[0]), "b0")
        i = dss.Capacitors.Next()

    # Reactors (shunt only). The engine's `ensure_reactor` (used by
    # `mitigate_overvoltage`) creates these, and a drawn reactor must import
    # back as a node rather than vanish into passthrough. `NumSteps` does not
    # exist on `dss.Reactors` (verified), so only kvar/kV/conn/phases are read.
    i = dss.Reactors.First()
    while i:
        name = dss.Reactors.Name()
        dss.Circuit.SetActiveElement(f"reactor.{name}")
        buses = dss.CktElement.BusNames()
        nid = node_id()
        params = {"name": name, "kv": dss.Reactors.kV(),
                  "kvar": dss.Reactors.kvar(),
                  "conn": "delta" if dss.Reactors.IsDelta() else "wye",
                  "phases": dss.CktElement.NumPhases()}
        if buses:
            _record_phasing(params, [_node_suffix(buses[0])], ["busNodes"])
        full = f"reactor.{name.lower()}"
        extras = _build_element_extras(
            "reactor", full, file_props.get(full, []),
            {"kv", "kvar", "conn", "phases"},
            warnings)
        if extras:
            params["extra"] = extras
        params = normalize_element_params("reactor", params, origin="import")
        nodes.append(CircuitNode(id=nid, type="reactor", params=params))
        if buses:
            wire(nid, "t1", busbar_for(buses[0]), "b0")
        i = dss.Reactors.Next()

    # Generators
    i = dss.Generators.First()
    while i:
        name = dss.Generators.Name()
        dss.Circuit.SetActiveElement(f"generator.{name}")
        buses = dss.CktElement.BusNames()
        nid = node_id()
        conn = "delta" if str(dss.Properties.Value("conn") or "").lower().startswith("d") else "wye"
        params = {"name": name, "kv": dss.Generators.kV(),
                  "kw": dss.Generators.kW(), "pf": dss.Generators.PF(),
                  "conn": conn,
                  "phases": dss.CktElement.NumPhases(),
                  "model": dss.Generators.Model(),
                  # The file's own operating window: outside it the engine
                  # changes how the generator behaves, so the round trip has
                  # to carry it (previously it rode along as an unmodelled
                  # extra, which the dialog cannot edit).
                  "vminpu": dss.Generators.Vminpu(),
                  "vmaxpu": dss.Generators.Vmaxpu()}
        if buses:
            _record_phasing(params, [_node_suffix(buses[0])], ["busNodes"])
        full = f"generator.{name.lower()}"
        extras = _build_element_extras(
            "generator", full, file_props.get(full, []),
            {"kv", "kw", "pf", "conn", "phases", "model", "vminpu", "vmaxpu"},
            warnings)
        if extras:
            params["extra"] = extras
        params = normalize_element_params("generator", params, origin="import")
        nodes.append(CircuitNode(id=nid, type="generator", params=params))
        if buses:
            wire(nid, "t1", busbar_for(buses[0]), "b0")
        i = dss.Generators.Next()

    # PV systems (kv/conn have no iterator getters; Properties is the path)
    i = dss.PVsystems.First()
    while i:
        name = dss.PVsystems.Name()
        dss.Circuit.SetActiveElement(f"pvsystem.{name}")
        buses = dss.CktElement.BusNames()
        nid = node_id()
        params: dict[str, Any] = {
            "name": name, "kv": float(dss.Properties.Value("kv") or 12.47),
            "kva": dss.PVsystems.kVARated(), "pmpp": dss.PVsystems.Pmpp(),
            "pf": dss.PVsystems.pf(), "irradiance": dss.PVsystems.Irradiance(),
            "conn": "delta" if dss.Properties.Value("conn").lower().startswith("d") else "wye",
            "phases": dss.CktElement.NumPhases(),
            # What the file actually held - engine state, not file text, so
            # an unset property reads back as OpenDSS's own default. The
            # canned curves a DRAWN pv gets are deliberately NOT applied here:
            # they change the answer, and an imported model must solve the
            # way its file does.
            "temperature": _active_float("temperature", 25.0),
            "pctcutin": _active_float("%cutin", 0.1),
            "pctcutout": _active_float("%cutout", 0.1),
            "effcurve": (dss.Properties.Value("effcurve") or "").strip(),
            "ptcurve": (dss.Properties.Value("p-tcurve") or "").strip()}
        shape = daily_shape()
        if shape:
            params["loadshape"] = shape
            # A shape driving a PV system is its irradiance profile.
            load_shapes[shape].kind = "irradiance"
        if buses:
            _record_phasing(params, [_node_suffix(buses[0])], ["busNodes"])
        full = f"pvsystem.{name.lower()}"
        extras = _build_element_extras(
            "pvsystem", full, file_props.get(full, []),
            {"kv", "kva", "pmpp", "pf", "irradiance", "conn", "phases", "daily",
             "temperature", "%cutin", "%cutout", "effcurve", "p-tcurve"},
            warnings)
        if extras:
            params["extra"] = extras
        params = normalize_element_params("pvsystem", params, origin="import")
        nodes.append(CircuitNode(id=nid, type="pvsystem", params=params))
        if buses:
            wire(nid, "t1", busbar_for(buses[0]), "b0")
        i = dss.PVsystems.Next()

    # Storage (the Storages iterator has no rating getters at all)
    i = dss.Storages.First()
    while i:
        name = dss.Storages.Name()
        dss.Circuit.SetActiveElement(f"storage.{name}")
        buses = dss.CktElement.BusNames()
        nid = node_id()
        dispatch = dss.Properties.Value("dispmode").lower()
        params = {
            "name": name, "kv": float(dss.Properties.Value("kv") or 12.47),
            "kwrated": float(dss.Properties.Value("kwrated") or 0),
            "kwhrated": float(dss.Properties.Value("kwhrated") or 0),
            "effcharge": float(dss.Properties.Value("%effcharge") or 0),
            "effdischarge": float(dss.Properties.Value("%effdischarge") or 0),
            "reserve": float(dss.Properties.Value("%reserve") or 0),
            "soc": float(dss.Properties.Value("%stored") or 0),
            "conn": "delta" if dss.Properties.Value("conn").lower().startswith("d") else "wye",
            "phases": dss.CktElement.NumPhases(),
            "dispatch": "follow" if dispatch == "follow" else "default"}
        if params["dispatch"] == "default":
            params.update({
                "pctdischarge": float(dss.Properties.Value("%discharge") or 100),
                "pctcharge": float(dss.Properties.Value("%charge") or 100),
                "dischargetrigger": float(dss.Properties.Value("dischargetrigger") or 0),
                "chargetrigger": float(dss.Properties.Value("chargetrigger") or 0)})
        shape = daily_shape()
        if shape:
            params["loadshape"] = shape
        if buses:
            _record_phasing(params, [_node_suffix(buses[0])], ["busNodes"])
        full = f"storage.{name.lower()}"
        extras = _build_element_extras(
            "storage", full, file_props.get(full, []),
            {"kv", "kwrated", "kwhrated", "%effcharge", "%effdischarge",
             "%reserve", "%stored", "conn", "phases", "dispmode",
             "%discharge", "%charge", "dischargetrigger", "chargetrigger", "daily"},
            warnings)
        if extras:
            params["extra"] = extras
        params = normalize_element_params("storage", params, origin="import")
        nodes.append(CircuitNode(id=nid, type="storage", params=params))
        if buses:
            wire(nid, "t1", busbar_for(buses[0]), "b0")
        i = dss.Storages.Next()

    # Anything else in the model is out of v1 scope.
    for full in dss.Circuit.AllElementNames():
        if not full.lower().startswith(SUPPORTED_PREFIXES):
            unsupported.append(full)

    for device in list(nodes):
        for handle in imported_ground_terminals(device):
            ground_id = node_id()
            nodes.append(CircuitNode(
                id=ground_id, type="ground",
                params={"name": f"Ground_{device.id}_{handle}"}))
            wire(device.id, handle, ground_id, "t1")

    _apply_bus_coords(nodes, bus_node_ids)

    unused = sorted(set(all_codes) - set(used_codes))
    if unused:
        shown = ", ".join(unused[:8]) + (", ..." if len(unused) > 8 else "")
        plural = "s" if len(unused) != 1 else ""
        warnings.append(
            f"{len(unused)} line code{plural} no line uses were left out ({shown}).")

    circuit_name = sanitize_name(dss.Circuit.Name()) or "imported"
    circuit = Circuit(name=circuit_name, nodes=nodes, edges=edges,
                      loadShapes=load_shapes, tccCurves=_read_tcc_curves(),
                      lineCodes=used_codes)
    return {"circuit": circuit.model_dump(), "unsupported": unsupported,
            "warnings": warnings}


def _apply_bus_coords(nodes: list[CircuitNode], bus_node_ids: dict[str, str]) -> None:
    """Position busbars from BusCoords when the model has them (normalized
    into a drawing-sized canvas, y flipped from map to screen)."""
    coords: dict[str, tuple[float, float]] = {}
    for bus in dss.Circuit.AllBusNames():
        dss.Circuit.SetActiveBus(bus)
        if dss.Bus.Coorddefined():
            coords[bus.lower()] = (dss.Bus.X(), dss.Bus.Y())
    placed = {b: xy for b, xy in coords.items() if b in bus_node_ids}
    if len(placed) < 2:
        return
    xs = [x for x, _ in placed.values()]
    ys = [y for _, y in placed.values()]
    dx = max(xs) - min(xs) or 1.0
    dy = max(ys) - min(ys) or 1.0
    scale = min(_LAYOUT_W / dx, _LAYOUT_H / dy)
    by_id = {n.id: n for n in nodes}
    for bus, (x, y) in placed.items():
        node = by_id[bus_node_ids[bus]]
        node.position = Position(
            x=round((x - min(xs)) * scale / 10) * 10,
            y=round((max(ys) - y) * scale / 10) * 10)
