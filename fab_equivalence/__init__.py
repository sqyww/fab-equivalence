"""FabGate: fabrication-package equivalence checking."""

from .assembly import compare_designators, parse_bom, parse_cpl
from .equivalence import compare_partitions, pairs_from_net_map
from .excellon import parse_drill_archive
from .gerber import GerberLayer, parse_gerber, parse_gerber_bytes, probe_gerber
from .project import parse_eprj3
from .report import probe_package

__all__ = [
    "GerberLayer",
    "compare_designators",
    "compare_partitions",
    "pairs_from_net_map",
    "parse_bom",
    "parse_cpl",
    "parse_drill_archive",
    "parse_eprj3",
    "parse_gerber",
    "parse_gerber_bytes",
    "probe_gerber",
    "probe_package",
]

__version__ = "0.2.0"
