"""Executable core for the Complete Codebase Review pipeline.

Importing the package reads nothing from disk. Loading the manifest pushes its
calibration into the findings engine, so doing it here reconfigured the engine
for every leaf import and contradicted the engine's own contract that direct
callers keep the defaults. The version is the generated literal the CLI prints,
not a second answer derived from the manifest file.
"""

from ._version import __version__

__all__ = ["__version__"]
