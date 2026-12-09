"""FabGate: fabrication-package equivalence checking."""

from .gerber import GerberLayer, parse_gerber, parse_gerber_bytes, probe_gerber

__all__ = [
    "GerberLayer",
    "parse_gerber",
    "parse_gerber_bytes",
    "probe_gerber",
]

__version__ = "0.1.0"
