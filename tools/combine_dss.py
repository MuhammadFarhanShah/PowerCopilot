#!/usr/bin/env python
"""
tools/combine_dss.py — Merge a multi-file OpenDSS circuit into ONE .dss file.

Why
---
The IEEE 13-bus feeder as distributed needs three files:

    IEEE13Nodeckt.dss        the circuit itself
    IEEELineCodes.DSS        pulled in with  `redirect IEEELineCodes.DSS`
    IEEE13Node_BusXY.csv     pulled in with  `BusCoords IEEE13Node_BusXY.csv`

OpenDSS resolves those two relative to the circuit folder, so opening
``IEEE13Nodeckt.dss`` alone works only while all three sit together. This tool
produces a single, self-contained ``*_combined.dss`` so the application only
ever has to open one file:

  * every ``redirect`` target is inlined at the point where it appears
    (recursively, with a visited-set guard against redirect cycles),
  * ``BusCoords``/``BusCoordsFile`` lines are replaced by an embedded
    coordinate block, each entry prefixed with ``!@BUSXY`` so it stays a comment
    for OpenDSS but is machine-readable by the viewer,
  * ``Clear`` inside a redirected library is dropped so it cannot wipe the
    circuit.

Usage
-----
    python tools/combine_dss.py circuits/13Bus/IEEE13Nodeckt.dss
    python tools/combine_dss.py <input.dss> [-o <output.dss>]

No third-party imports: safe to run anywhere, including from the built .exe.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REDIRECT_RE = re.compile(r'^\s*redirect\s+"?([^"\s]+)"?\s*$', re.IGNORECASE)
BUSCOORDS_RE = re.compile(r'^\s*(?:buscoords|buscoordsfile)\s+"?([^"\s]+)"?\s*$',
                          re.IGNORECASE)
CLEAR_RE = re.compile(r'^\s*clear\s*$', re.IGNORECASE)

#: Marker used for embedded coordinates. Lines beginning with '!' are comments
#: for OpenDSS, so the circuit still compiles, while the viewer can read them.
BUSXY_PREFIX = "!@BUSXY"


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def parse_busxy(path: Path) -> list[tuple[str, float, float]]:
    """Parse a BusXY CSV (``name, x, y`` per line, no header)."""
    entries: list[tuple[str, float, float]] = []
    for raw_line in read_text(path).splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("!", "//", "#")):
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 3:
            parts = line.split()
        if len(parts) < 3:
            continue
        name = parts[0].strip('"')
        try:
            x = float(parts[1])
            y = float(parts[2])
        except ValueError:
            continue
        entries.append((name, x, y))
    return entries
def _busxy_block(entries: list[tuple[str, float, float]], source: str) -> list[str]:
    """Build the embedded-coordinate comment block for an inlined CSV."""
    lines = [f"! Bus coordinates inlined from {source} by tools/combine_dss.py"]
    lines.append("! These lines are comments for OpenDSS; the viewer reads them.")
    for name, x, y in entries:
        lines.append(f"{BUSXY_PREFIX} {name} {x:g} {y:g}")
    return lines





def combine(dss_path: Path, output_path: Path | None = None) -> tuple[Path, list[str]]:
    """Inline redirects and bus coordinates. Returns (output_path, notes)."""
    dss_path = dss_path.resolve()
    if not dss_path.exists():
        raise FileNotFoundError(dss_path)

    notes: list[str] = []
    visited: set[Path] = set()

    def expand(path: Path, top_level: bool) -> list[str]:
        resolved = path.resolve()
        if resolved in visited and not top_level:
            notes.append(f"skipped already-included file: {path.name}")
            return [f"! [combine_dss] '{path.name}' already inlined above"]
        visited.add(resolved)
        if not path.exists():
            notes.append(f"MISSING file left as a redirect: {path.name}")
            return [f"redirect {path.name}"]

        out: list[str] = []
        if not top_level:
            out.append("")
            out.append(f"! >>> begin inlined file: {path.name}")
        for raw_line in read_text(path).splitlines():
            redirect = REDIRECT_RE.match(raw_line)
            if redirect:
                target = (path.parent / redirect.group(1)).resolve()
                if top_level:
                    out.append(f"! [combine_dss] inlined '{redirect.group(1)}'")
                out.extend(expand(target, top_level=False))
                continue

            buscoords = BUSCOORDS_RE.match(raw_line)
            if buscoords:
                csv_path = path.parent / buscoords.group(1)
                if csv_path.exists():
                    entries = parse_busxy(csv_path)
                    out.extend(_busxy_block(entries, buscoords.group(1)))
                    notes.append(
                        f"embedded {len(entries)} coordinates from {csv_path.name}")
                else:
                    notes.append(f"MISSING coordinate file: {csv_path.name}")
                    out.append("! [combine_dss] missing coordinate file "
                               f"{buscoords.group(1)}")
                continue

            if not top_level and CLEAR_RE.match(raw_line):
                out.append("! [combine_dss] 'Clear' removed (was inside an "
                           "inlined library file)")
                continue

            out.append(raw_line)

        if not top_level:
            out.append(f"! <<< end inlined file: {path.name}")
            out.append("")
        return out

    lines = expand(dss_path, top_level=True)

    if output_path is None:
        output_path = dss_path.with_name(f"{dss_path.stem}_combined.dss")
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output_path, notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Combine a multi-file OpenDSS circuit into one .dss file")
    parser.add_argument("dss", help="input .dss file")
    parser.add_argument("-o", "--output", default=None, help="output .dss path")
    args = parser.parse_args(argv)

    try:
        output, notes = combine(Path(args.dss),
                                Path(args.output) if args.output else None)
    except FileNotFoundError as exc:
        print(f"ERROR: file not found: {exc}", file=sys.stderr)
        return 1

    print(f"Combined circuit written to: {output}")
    for note in notes:
        print(f"  - {note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

def _busxy_block(entries: list[tuple[str, float, float]], source: str) -> list[str]:
    lines = [f"! Bus coordinates inlined from {source} by tools/combine_dss.py"]
    lines.append("! The lines below are comments for OpenDSS; the viewer reads them.")
    for name, x, y in entries:
        lines.append(f"{BUSXY_PREFIX} {name} {x:g} {y:g}")
    return lines
