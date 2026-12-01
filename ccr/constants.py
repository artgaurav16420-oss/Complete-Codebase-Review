"""Shared value sets with no package imports.

The manifest loader validates the enum lists in ``pipeline.json``, and the
finding engine, the renderer and the result providers enforce them. Holding
the values here lets ``manifest`` load a manifest without importing the
engine, the renderer or the providers. Each owner re-exports its constant, so
the module that enforces a value stays the natural place to read it from.
"""

SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO")

VERDICTS = (
    "CONFIRMED", "PLAUSIBLE", "QUESTIONABLE", "REJECTED", "DA-ESCALATION",
)

HEALTH_VALUES = ("GREEN", "YELLOW", "RED")

# Calibration key -> (exclusive lower bound, inclusive upper bound or None).
# The manifest schema enforces the same ranges; the engine repeats them so a
# direct caller of set_calibration cannot install a value that merges every
# pair, detects no cluster, or caps every quick win.
CALIBRATION_RANGES = {
    "overlap_threshold": (0.0, 1.0),
    "large_fix_hours": (0.0, None),
    "quick_win_cap_hours": (0.0, None),
}

# Result and prompt file names carry this prefix; an agent id may not.
PHASE_PREFIX = "phase_"
