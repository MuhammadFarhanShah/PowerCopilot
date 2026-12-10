# Ported-and-extended: engine.py, importer.py and cache.py are the designer's own
# modules, copied as-is; this one is new and supplies the tunables they reference.
"""The three numbers `engine.py` reads from a settings object.

The designer gets these from `opendss_designer.settings`, a pydantic settings
class that exists to serve a hosted deployment behind a gateway: it is overlaid
per request, and it carries limits about how big a hosted tenant's circuit may be.
None of that has any meaning in a desktop program that runs on the user's own
machine, and the per-request overlay is threaded through `contextvars` in a way that
would be actively confusing here.

What is left is the part that is genuinely just configuration, kept as a real
module rather than scattered constants, so the values are named, discoverable and
changeable in one place. `engine.py` imports this as `settings` exactly as it did
upstream, so the ported engine is otherwise untouched.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

#: Scratch directory for the working copies OpenDSS compiles and reads. The
#: importer writes each file it parses here, asks the engine to compile it, and
#: reads the result back out, so it has to be somewhere writable and disposable.
workdir: Path = Path(os.environ.get(
    "CIRCUITVIEWER_WORKDIR", Path(tempfile.gettempdir()) / "circuitviewer-engine"))

#: How many engine calls may sit in the serialising queue before new ones are
#: refused. `None` means no limit. The designer defaulted this from its hosted
#: settings; here it is a plain knob, because a desktop program has no concurrent
#: tenants to protect and a queue that grows without bound only hides a deadlock.
max_queued_engine_calls: int | None = 10_000

#: Cap on the disk the element-property cache may occupy, in bytes. `None` means
#: no cap. Zero would disable the cache entirely.
shape_cache_bytes: int | None = 64 * 1024 * 1024

#: Structural ceilings on one drawing, checked by `validate.limit_issues()` before a
#: solve and reported as ordinary issues so the Problems list shows them.
#:
#: These are NOT the designer's hosted plan tiers, which existed to stop one tenant
#: of a shared service monopolising it. These are per-drawing sanity bounds: they
#: mirror the pydantic `max_length` guards already in `model.py` and catch a
#: circuit that has lost its way before it costs an engine solve. Raise them
#: freely; they are here to fail informatively, not to ration.
max_nodes: int | None = 100_000
max_edges: int | None = 200_000
max_shapes: int | None = 1_000
max_shape_points: int | None = 1_000_000
max_total_shape_points: int | None = 10_000_000

#: How long a caller waits for the engine thread before giving up, in seconds.
#: `None` waits forever. A desktop solve of a normal feeder takes well under a
#: second, so this is a backstop against a wedged engine thread, not a budget.
engine_result_timeout_s: float | None = 300.0

#: Name used in size messages. Upstream this was the tenant's plan ("Free",
#: "Pro"), because the caps were per-plan. There is no plan here, so it is just
#: a label, and the messages read as a statement about the drawing rather than
#: about somebody's subscription.
plan_label: str = "this circuit"


def ensure_workdir() -> Path:
    """Create the working directory if needed and return it."""
    workdir.mkdir(parents=True, exist_ok=True)
    return workdir
