"""MCP server creation and tool registration."""
from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field
from mcp.server.mcpserver import MCPServer

from core.session import CircuitSession
from mcp_server import tools

# Tool profiles (AI redesign S09): which tools a surface is SHOWN. This is
# about the LLM-facing surface only - every tool stays callable through the
# shared dispatcher either way. in_app is the AI dock inside the GUI: the
# editor loads and solves the circuit on screen, so the dock is never shown
# the load/solve tools. standalone is the stdio MCP server: external clients
# have no GUI to load or solve for them, so they keep all of them.
PROFILE_IN_APP = "in_app"
PROFILE_STANDALONE = "standalone"

# Tool tiers (S19): core tools are offered to Ollama; extended tools are
# Groq-only. Core: inspect_bus, inspect_element, find_buses, trace_network,
# run_skill. These answer the most common questions in one round.
CORE_TOOLS = frozenset({
    "inspect_bus",
    "inspect_element",
    "find_buses",
    "trace_network",
    "run_skill",
})

#: Tools only the standalone profile registers. The load/solve quartet is
#: S09; ``mitigate_overvoltage`` joins them at S14 — the in-app LLM now
#: reaches that logic through the ``run_skill`` gateway (``overvoltage_miti-
#: gation`` skill). One definition here so the profiles, the dump and the
#: guards cannot drift.
STANDALONE_ONLY_TOOLS = frozenset({
    "load_circuit",
    "solve_powerflow",
    "get_all_bus_voltages",
    "load_solve_getvoltages",
    "mitigate_overvoltage",
})


def create_server(
    session: CircuitSession | None = None,
    profile: str = PROFILE_STANDALONE,
) -> MCPServer:
    """Create and configure an MCPServer instance."""
    if profile not in (PROFILE_IN_APP, PROFILE_STANDALONE):
        raise ValueError(
            f"Unknown tool profile '{profile}'. "
            f"Use PROFILE_IN_APP or PROFILE_STANDALONE."
        )
    if session is None:
        session = CircuitSession()

    server = MCPServer(
        name="powercopilot",
        instructions=(
            "PowerCopilot MCP Server. The user draws a circuit on screen; "
            "PowerCopilot saves a snapshot of that drawing to "
            "'_canvas/current.dss' when they press Compile, so use that path for "
            "questions about their own circuit."
        ),
    )

    if profile == PROFILE_STANDALONE:
        @server.tool(description="Load an OpenDSS circuit file from the allowed circuits directory.")
        def load_circuit(
            circuit_name: Annotated[
                str,
                Field(description="Path to the .dss circuit file relative to the allowed circuits directory.")
            ],
        ) -> dict[str, Any]:
            """Load an OpenDSS circuit file from the allowed circuits directory."""
            return tools.load_circuit(session, circuit_name)

        @server.tool(description="Execute power flow solution on the currently loaded circuit.")
        def solve_powerflow() -> dict[str, Any]:
            """Execute power flow solution on the currently loaded circuit."""
            return tools.solve_powerflow(session)

        @server.tool(
            description=(
                "Read per-unit voltage summary and all bus voltages with violation checks. "
                "For a highest/lowest voltage question read summary.max_pu with summary.max_bus, "
                "and summary.min_pu with summary.min_bus: those are the extremes of the circuit. "
                "The 'buses' map holds ONE value per bus and labels it neither low nor high, so "
                "never answer a highest/lowest question by ranking it."
            )
        )
        def get_all_bus_voltages(
            max_buses: Annotated[
                int,
                Field(
                    default=50,
                    ge=1,
                    le=500,
                    description="Maximum number of bus voltages to return in detail (default: 50).",
                ),
            ] = 50,
        ) -> dict[str, Any]:
            """Read per-unit voltage summary and all bus voltages with violation checks."""
            return tools.get_all_bus_voltages(session, max_buses=max_buses)

        @server.tool(
            description=(
                "Load a circuit, solve power flow, and return compact bus voltages in one call. "
                "Omit circuit_name to reuse the circuit that is already loaded."
            )
        )
        def load_solve_getvoltages(
            circuit_name: Annotated[
                str,
                Field(
                    default="",
                    description=(
                        "Path to the .dss circuit file relative to the allowed circuits "
                        "directory. Omit to reuse the currently loaded circuit."
                    ),
                ),
            ] = "",
            max_buses: Annotated[
                int,
                Field(
                    default=50,
                    ge=1,
                    le=500,
                    description="Maximum number of bus voltages to return in detail (default: 50).",
                ),
            ] = 50,
        ) -> dict[str, Any]:
            """Load a circuit, solve power flow, and return compact bus voltages in one call."""
            return tools.load_solve_getvoltages(session, circuit_name, max_buses=max_buses)

        @server.tool(
            description=(
                "Fix an overvoltage bus with the smallest safe change: lower regulator taps first, "
                "then add a shunt reactor at that bus, then reduce a capacitor bank. Every candidate "
                "is checked against the whole circuit before it is kept. It takes its own full-circuit "
                "baseline first, so call it directly - no prior voltage read is needed. Set apply=false "
                "to evaluate and report without changing anything. When a change IS kept it applies to "
                "the live session only: the .dss file on disk is not written to, and reloading the "
                "circuit restores the original. Never tell the user the change was saved to a file."
            )
        )
        def mitigate_overvoltage(
            target_bus: Annotated[
                str,
                Field(
                    default="",
                    description=(
                        "Bus to fix (for example 'rg60'). Omit to use the bus with the worst "
                        "overvoltage violation."
                    ),
                ),
            ] = "",
            apply: Annotated[
                bool,
                Field(
                    default=True,
                    description=(
                        "False = dry run: evaluate and report the fix without keeping it."
                    ),
                ),
            ] = True,
        ) -> dict[str, Any]:
            """Fix an overvoltage bus with the smallest safe change."""
            return tools.mitigate_overvoltage(session, target_bus=target_bus, apply=apply)

    @server.tool(
        description=(
            "Return detailed live state for one bus: per-phase voltage in pu and kV, "
            "base kV, all connected elements, and any voltage violation severity. "
            "Read-only; does not re-solve."
        )
    )
    def inspect_bus(
        bus: Annotated[
            str,
            Field(
                description="Bus name to inspect (for example '634', 'sourcebus')."
            ),
        ],
    ) -> dict[str, Any]:
        """Return detailed live state for one bus."""
        return tools.inspect_bus(session, bus)

    @server.tool(
        description=(
            "Return detailed live state for one element: class, terminal buses, enabled state, "
            "key property descriptions, P/Q/I, loading percentage, tap for regulators, "
            "kvar and state for capacitors and reactors. Read-only; does not re-solve."
        )
    )
    def inspect_element(
        name: Annotated[
            str,
            Field(
                description=(
                    "Element full name (for example 'Transformer.sub', 'Capacitor.cap1', "
                    "'Load.634'). Use an exact or close match; unknown names return hints."
                )
            ),
        ],
    ) -> dict[str, Any]:
        """Return detailed live state for one element."""
        return tools.inspect_element(session, name)

    @server.tool(
        description=(
            "Find buses that match voltage, base kV, or name filters. "
            "Results are sorted by voltage deviation from nominal and capped. "
            "Read-only; does not re-solve."
        )
    )
    def find_buses(
        min_pu: Annotated[
            float,
            Field(
                default=None,
                description="Minimum per-phase voltage in pu (inclusive).",
            ),
        ] = None,
        max_pu: Annotated[
            float,
            Field(
                default=None,
                description="Maximum per-phase voltage in pu (inclusive).",
            ),
        ] = None,
        base_kv: Annotated[
            float,
            Field(
                default=None,
                description="Filter by base kV (within 0.001 kV tolerance).",
            ),
        ] = None,
        name_contains: Annotated[
            str,
            Field(
                default="",
                description="Substring to match against bus names (case-insensitive).",
            ),
        ] = "",
        limit: Annotated[
            int,
            Field(
                default=20,
                ge=1,
                le=50,
                description="Maximum number of results to return (default: 20, max: 50).",
            ),
        ] = 20,
    ) -> dict[str, Any]:
        """Find buses matching voltage, base kV, or name filters."""
        return tools.find_buses(
            session,
            min_pu=min_pu if min_pu is not None else None,
            max_pu=max_pu if max_pu is not None else None,
            base_kv=base_kv if base_kv is not None else None,
            name_contains=name_contains or None,
            limit=limit,
        )

    @server.tool(
        description=(
            "Find elements that match class, bus, name, or loading filters. "
            "Results are sorted by loading when a loading filter is used, "
            "and capped. Read-only; does not re-solve."
        )
    )
    def find_elements(
        element_class: Annotated[
            str,
            Field(
                default="",
                description=(
                    "Element class to filter by (for example 'Line', 'Transformer', "
                    "'Capacitor', 'Load', 'RegControl'). Case-insensitive."
                ),
            ),
        ] = "",
        bus: Annotated[
            str,
            Field(
                default="",
                description="Filter by bus name or bus number (case-insensitive substring).",
            ),
        ] = "",
        name_contains: Annotated[
            str,
            Field(
                default="",
                description="Substring to match against element full names (case-insensitive).",
            ),
        ] = "",
        min_loading_pct: Annotated[
            float,
            Field(
                default=None,
                description="Minimum loading percentage (inclusive).",
            ),
        ] = None,
        limit: Annotated[
            int,
            Field(
                default=20,
                ge=1,
                le=50,
                description="Maximum number of results to return (default: 20, max: 50).",
            ),
        ] = 20,
    ) -> dict[str, Any]:
        """Find elements matching class, bus, name, or loading filters."""
        return tools.find_elements(
            session,
            element_class=element_class or None,
            bus=bus or None,
            name_contains=name_contains or None,
            min_loading_pct=min_loading_pct,
            limit=limit,
        )

    @server.tool(
        description=(
            "Trace network connectivity from a bus: upstream, downstream, path_to_source, "
            "or neighbors. Returns buses, elements along the path, and total downstream kW/kvar. "
            "Warns if the network is meshed or has islands. Read-only; does not re-solve."
        )
    )
    def trace_network(
        bus: Annotated[
            str,
            Field(
                description="Bus name to trace from (for example '671', 'sourcebus')."
            ),
        ],
        mode: Annotated[
            str,
            Field(
                description="Trace direction: upstream, downstream, path_to_source, or neighbors."
            ),
        ],
        max_depth: Annotated[
            int,
            Field(
                default=None,
                description="Maximum hops for neighbors mode (default: 1).",
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Trace network connectivity from a bus."""
        return tools.trace_network(
            session,
            bus=bus,
            mode=mode,
            max_depth=max_depth,
        )

    @server.tool(
        description=(
            "Set an absolute tap position on one voltage regulator. "
            "The tap range is validated against the regulator's own limits. "
            "The circuit is re-solved automatically and a before/after delta is returned."
        )
    )
    def set_regulator_tap(
        regulator: Annotated[
            str,
            Field(
                description=(
                    "Regulator name (for example 'reg1'). Use an exact or close match."
                )
            ),
        ],
        tap: Annotated[
            int,
            Field(
                description="Absolute tap number to apply (integer within the regulator's min/max)."
            ),
        ],
    ) -> dict[str, Any]:
        """Set an absolute tap number on one regulator."""
        return tools.set_regulator_tap(session, regulator=regulator, tap=tap)

    @server.tool(
        description=(
            "Add a shunt capacitor at a bus. kvar and bus are the only required inputs; "
            "kV, phases and connection are derived from the bus. A unique ai_-prefixed name "
            "is chosen automatically. The circuit is re-solved and a delta returned."
        )
    )
    def add_capacitor(
        bus: Annotated[
            str,
            Field(description="Bus name to place the capacitor on (for example '675', '611')."),
        ],
        kvar: Annotated[
            float,
            Field(description="Capacitor rating in kilovars."),
        ],
    ) -> dict[str, Any]:
        """Add a shunt capacitor at a bus."""
        return tools.add_capacitor(session, bus=bus, kvar=kvar)

    @server.tool(
        description=(
            "Add a shunt reactor at a bus. kvar and bus are the only required inputs; "
            "kV is derived from the bus base kV. A unique ai_-prefixed name is chosen "
            "automatically. The circuit is re-solved and a delta returned."
        )
    )
    def add_reactor(
        bus: Annotated[
            str,
            Field(description="Bus name to place the reactor on (for example 'rg60', '671')."),
        ],
        kvar: Annotated[
            float,
            Field(description="Reactor rating in kilovars."),
        ],
    ) -> dict[str, Any]:
        """Add a shunt reactor at a bus."""
        return tools.add_reactor(session, bus=bus, kvar=kvar)

    @server.tool(
        description=(
            "Add a DER generator at a bus (T10). kW and bus are the only required "
            "inputs; an optional power factor defaults to 1.0. kV, phases, connection "
            "and a unique ai_-prefixed name are derived. Uses a constant-kW model "
            "(steady-state snapshot), not PVSystem. The circuit is re-solved and a "
            "delta plus the full element name are returned."
        )
    )
    def add_der(
        bus: Annotated[
            str,
            Field(description="Bus name to place the DER on (for example '675', '611')."),
        ],
        kw: Annotated[
            float,
            Field(description="DER active power rating in kilowatts."),
        ],
        pf: Annotated[
            float,
            Field(default=1.0, description="Power factor; 1.0 means real power only."),
        ] = 1.0,
    ) -> dict[str, Any]:
        """Add a DER generator at a bus."""
        return tools.add_der(session, bus=bus, kw=kw, pf=pf)

    @server.tool(
        description=(
            "Remove a shunt element (capacitor or reactor) by disabling it. "
            "Elements created by AI are disabled; drawn elements are disabled but kept. "
            "OpenDSS cannot delete elements, so disable is the only available operation."
        )
    )
    def remove_shunt(
        name: Annotated[
            str,
            Field(
                description=(
                    "Element full name (for example 'Capacitor.cap1', 'Reactor.ovm_rg60')."
                )
            ),
        ],
    ) -> dict[str, Any]:
        """Remove a shunt element by disabling it."""
        return tools.remove_shunt(session, name=name)

    @server.tool(
        description=(
            "Run a registered skill — the single gateway the LLM uses to reach any "
            "multi-step analysis or fix (for example overvoltage mitigation, capacitor "
            "placement, or voltage-violation analysis). The skill parameter must be a "
            "skill ID from the catalog; params are intent-level (target bus, objective, "
            "limits). The circuit on screen is already loaded and solved. Skills are "
            "never registered individually as tools."
        )
    )
    def run_skill(
        skill: Annotated[
            str,
            Field(
                description="Skill ID from the skill catalog (e.g. 'capacitor_placement_optimization')."
            ),
        ],
        params: Annotated[
            dict[str, Any] | None,
            Field(
                default=None,
                description=(
                    "Intent-level parameters for the skill (e.g. {'target_bus': '671', "
                    "'objective': 'both'}). Omit to use default parameters."
                ),
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Execute a registered skill through the single run_skill gateway."""
        return tools.run_skill(
            session,
            skill_id=skill,
            params=params or {},
            progress=None,
            cancelled=None,
        )

    @server.tool(
        description=(
            "Run a short-circuit fault study at one bus on the loaded circuit. "
            "Returns the per-phase fault current (kA), the fault type, the faulted "
            "bus, and the bus voltage during the fault. Read-only; the circuit is "
            "restored to its pre-fault state afterwards."
        )
    )
    def run_fault_study(
        bus: Annotated[
            str,
            Field(
                description="Bus to apply the fault at (for example '632', 'sourcebus')."
            ),
        ],
        fault_type: Annotated[
            Literal["3ph", "slg", "ll", "llg"],
            Field(
                description=(
                    "Fault kind: '3ph' three-phase, 'slg' single line-to-ground, "
                    "'ll' line-to-line, 'llg' double line-to-ground."
                )
            ),
        ],
    ) -> dict[str, Any]:
        """Run a short-circuit fault study at one bus."""
        return tools.run_fault_study(session, bus=bus, fault_type=fault_type)

    @server.tool(
        description=(
            "Read one summary value from the stored time-series (QSTS) result of "
            "the last daily_voltage_study run: 'min' or 'max' voltage (pu), "
            "'losses' (kWh), 'violations', or 'at_hour' (needs hour). Optional "
            "bus narrows the answer to one bus. Read-only; the full per-step "
            "series stays in core and is never returned. Does not modify the "
            "circuit."
        )
    )
    def query_qsts_result(
        metric: Annotated[
            str,
            Field(
                description=(
                    "Which summary value to read: 'min', 'max', 'losses', "
                    "'violations' or 'at_hour'."
                )
            ),
        ],
        bus: Annotated[
            str | None,
            Field(
                default=None,
                description="Optional bus name to narrow the answer to one bus.",
            ),
        ] = None,
        hour: Annotated[
            int | None,
            Field(
                default=None,
                description=(
                    "Hour of the study (0-23); required for metric 'at_hour'."
                ),
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Read a summary value from the stored time-series result."""
        return tools.query_qsts_result(session, metric=metric, bus=bus, hour=hour)

    return server

