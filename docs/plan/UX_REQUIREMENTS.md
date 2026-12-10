OWNER'S UX REQUIREMENTS for the PowerCopilot editor (the owner's own wishes; every item must become a measurable test)

R1  Layout top to bottom by default: source at the top, loads below. Never edit the .dss file for this. The file's map coordinates
    (IEEE13Node_BusXY.csv) become an OPTION, not the default.
R2  Legible after "Fit": the 13-bus must be readable (bus names, symbols, details) without zooming in. Today it is squeezed thin.
R3  One fixed normal (light) theme, no option to change it. Not bland and not mixed up: the grid is faint dots, much weaker than the
    circuit lines; circuit lines are dark, thick and cosmetic (they do not thin out when zooming out); selection uses a bright
    accent colour. Grid and circuit must never be confused.
R4  Future city-scale grids: the drawing must stay fast and clear when zoomed far out (simplified symbols, no tiny text,
    cosmetic pens). Map coordinates as a later option.
R5  PALETTE like ETAP: a SLIM column on the right edge, 2 columns of tiny icons. Each icon is about as wide as a mouse cursor
    (about 18-22 px), flat, NO box or frame around each icon, NO text label. Hovering shows ONLY the element's name as a tooltip.
    Highlight only on hover and for the armed tool. All icons visible without scrolling at 1920x1080 and 1366x768. Drag and
    click-to-arm still work, Esc disarms.
R6  The Message Log and the OpenDSS Script are TWO separate panels. Closing or hiding one never closes the other.
R7  The View menu has its own tick mark for every panel: Palette, Properties, AI Assistant, OpenDSS Script, Message Log, Toolbar,
    Status Bar; plus "Reset window layout". The layout is remembered between runs.
R8  ETAP-like proportions (approximate, measured from the owner's ETAP screenshot at 1920x1080): the canvas dominates; the right
    slim palette is about 5-6% of the width; the Message Log about 17% of the height; the side panel (Properties/AI) about
    16-22% of the width; ONE slim toolbar row (ETAP wastes about three rows; do not copy that). Today the palette tiles are about
    260x60 px and the right dock about 15% of the width.
R9  Dock tab texts are never cut off ("Symb...", "Properti...", "AI Assista..." must not happen) at 1366x768 and 1920x1080.
R10 Navigation under control: wheel zoom around the cursor, proportional (touchpad-friendly); dragging moves the drawing 1:1;
    the circuit can never be completely lost off-screen; commands and keys for Zoom to Fit, Center on Circuit, Zoom to Selection,
    Zoom 100%. (An earlier fix reduced drift; verify it, do not assume it.)
R11 Opening a circuit fits it to the window automatically.
R12 Information is not shown as a warning (for example "29 line codes no line uses were left out" is information).
R13 "Looks good" is judged by the owner. Save screenshots (13-bus, in the one fixed theme) so he can judge them; mark UNVERIFIED
     until he agrees.
R14 There is exactly one colour set (in one module, app/colors.py). No theme switch, no dark palette, no theme setting. If ANY
     prompt, plan or report mentions Dark/Light themes, 'dark by default', a View > Theme menu or a saved theme, IGNORE that part
     and follow R14.
