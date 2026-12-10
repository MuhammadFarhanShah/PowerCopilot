"""core/designer/ - the Qt-free, engine-free, HTTP-free drawing model ported from
opendss-designer (github.com/rsparks3/opendss-designer, v0.6.0).

Six modules, ported from that project's ``src/opendss_designer/core/``:

| module          | what it does                                              |
|-----------------|-----------------------------------------------------------|
| ``model.py``    | the pydantic circuit schema (nodes, edges, shapes, codes)  |
| ``phasing.py``   | A/B/C phase letters <-> OpenDSS ``.1.2.3`` node suffixes  |
| ``connectivity.py`` | union-find of the drawn graph into OpenDSS bus names   |
| ``compiler.py``  | circuit JSON -> ordered OpenDSS Text commands             |
| ``validate.py``  | structural validation rules                              |
| ``passthrough.py`` | verbatim elements the drawing does not model           |

Boundaries this package holds to, deliberately:

* **No engine.** Nothing here imports the OpenDSS engine bindings.
  ``core/designer/compiler.py`` produces
  OpenDSS *text* and nothing else; compiling and solving that text is ``CircuitSession``'s job
  (``core/session.py``: ``compile_script`` / ``compile_project``). There is exactly one solver in
  this repository.
* **No Qt.** ``core/designer/`` must stay importable headlessly, so it can be unit-tested without
  a display and reused by the GUI, the MCP layer and the command-line tools alike.
* **No HTTP.** The designer's web-API layer, its settings module and its hosted-service size caps
  are not ported. See the PORT NOTE in ``validate.py``.

This coexists with the older by-name model in ``core/builder/`` for exactly one step; Step 2
switches over and retires ``core/builder``.
"""
