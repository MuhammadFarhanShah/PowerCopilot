"""core/builder/ — the Qt-free side of the one-line editor (model + emitter + validator).

`model.py` holds plain data for Tier 1 components. `emit.py` turns that model
into OpenDSS script text. No Qt, no OpenDSS, no filesystem: the emitter emits what the model
says instead of guessing, and validate.py lists the problems in a model
instead of changing it.
"""
