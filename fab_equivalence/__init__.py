"""FabGate: fabrication-package equivalence checking."""

from .assembly import compare_designators, parse_bom, parse_cpl
from .equivalence import compare_partitions, pairs_from_net_map
from .excellon import parse_drill_archive
from .fixtures import fixture_sources, make_gerber_zip, mutate, write_fixture
from .geometry import build_connectivity, label_components, rasterize_package
from .gerber import GerberLayer, parse_gerber, parse_gerber_bytes, probe_gerber
from .project import parse_eprj3
from .rebuild import check_equivalence, rebuild_partitions
from .report import probe_package

__all__ = [
    "GerberLayer",
    "build_connectivity",
    "check_equivalence",
    "compare_designators",
    "compare_partitions",
    "fixture_sources",
    "label_components",
    "make_gerber_zip",
    "mutate",
    "pairs_from_net_map",
    "parse_bom",
    "parse_cpl",
    "parse_drill_archive",
    "parse_eprj3",
    "parse_gerber",
    "parse_gerber_bytes",
    "probe_gerber",
    "probe_package",
    "rasterize_package",
    "rebuild_partitions",
    "write_fixture",
]

__version__ = "0.3.0"
