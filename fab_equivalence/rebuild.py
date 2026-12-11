"""Rebuild pin-level net partitions from fabrication files and compare them.

The reconstructed side never reads net names: it only knows which copper island
each pin centre lands on. The truth side is the EDA native netlist. Both are
reduced to a set of same-net pin pairs so the comparison is name-independent.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import zipfile

from .equivalence import compare_partitions, pairs_from_net_map
from .excellon import parse_drill_archive
from .geometry import (
    LabeledLayer,
    UnionFind,
    build_connectivity,
    label_components,
    rasterize_package,
)
from .gerber import GerberLayer, _is_copper_layer, parse_gerber_bytes


@dataclass(frozen=True)
class PinSite:
    designator: str
    pin: str
    x: float
    y: float
    layer: str = "top"

    @property
    def key(self) -> str:
        return f"{self.designator}.{self.pin}"

    def to_dict(self) -> dict:
        return {
            "designator": self.designator,
            "pin": self.pin,
            "x": self.x,
            "y": self.y,
            "layer": self.layer,
        }


@dataclass
class RebuildResult:
    pin_sites: list[PinSite]
    partitions: dict[str, str] = field(default_factory=dict)
    floating_pins: list[str] = field(default_factory=list)
    same_net_pairs: set[tuple[str, str]] = field(default_factory=set)
    partition_count: int = 0
    island_count: int = 0
    copper_pixels: list[int] = field(default_factory=list)
    component_counts: list[int] = field(default_factory=list)
    plated_holes: int = 0
    non_plated_holes: int = 0
    grid: dict = field(default_factory=dict)
    layer_roles: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def load_pin_sites(path: str | Path) -> list[PinSite]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = payload["pins"] if isinstance(payload, dict) else payload
    return [
        PinSite(
            designator=str(row["designator"]),
            pin=str(row["pin"]),
            x=float(row["x"]),
            y=float(row["y"]),
            layer=str(row.get("layer", "top")).lower(),
        )
        for row in rows
    ]


def load_netlist(path: str | Path) -> dict[str, str]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    table = payload["pin_net"] if isinstance(payload, dict) and "pin_net" in payload else payload
    return {str(k): str(v or "") for k, v in table.items()}


def layer_role(name: str) -> str:
    lower = name.lower()
    if lower.endswith((".gtl", ".cmp", ".gtp")):
        return "top"
    if lower.endswith((".gbl", ".sol", ".gbp")):
        return "bottom"
    return "inner"


def _read_copper_layers(path: Path) -> list[GerberLayer]:
    layers: list[GerberLayer] = []
    with zipfile.ZipFile(path) as archive:
        for name in sorted(archive.namelist()):
            if _is_copper_layer(name):
                layers.append(parse_gerber_bytes(archive.read(name), source=name))
    return layers


def rebuild_partitions(
    gerber_zip: str | Path,
    pin_sites: list[PinSite],
    pitch: float = 0.05,
) -> RebuildResult:
    """Reverse-engineer the pin connectivity partition from Gerber + drills."""
    path = Path(gerber_zip)
    layers = _read_copper_layers(path)
    drill_files = parse_drill_archive(path)
    holes = [hole for drill in drill_files for hole in drill.holes]

    result = RebuildResult(pin_sites=list(pin_sites))
    result.warnings = [f"{d.source}: {w}" for d in drill_files for w in d.warnings]
    result.warnings.extend(f"{l.source}: {w}" for l in layers for w in l.warnings)
    result.layer_roles = [layer_role(l.source) for l in layers]
    result.plated_holes = sum(1 for h in holes if h.plated)
    result.non_plated_holes = sum(1 for h in holes if not h.plated)

    rasters, raster_warnings = rasterize_package(layers, holes, pitch=pitch)
    result.warnings.extend(raster_warnings)
    labeled: list[LabeledLayer] = [label_components(raster) for raster in rasters]
    result.copper_pixels = [raster.copper_pixels for raster in rasters]
    result.component_counts = [layer.component_count for layer in labeled]
    if rasters:
        result.grid = {
            "pitch_mm": pitch,
            "width": rasters[0].width,
            "height": rasters[0].height,
        }

    uf, _ = build_connectivity(labeled, holes)
    all_roots = {
        uf.find((index, label))
        for index, layer in enumerate(labeled)
        for label in range(1, layer.component_count + 1)
    }

    roles = result.layer_roles
    for site in pin_sites:
        role = site.layer
        indices = [i for i, value in enumerate(roles) if value == role]
        if not indices:
            result.warnings.append(f"{site.key}: no {role} copper layer in the package")
            result.floating_pins.append(site.key)
            result.partitions[site.key] = ""
            continue
        index = indices[0]
        label = labeled[index].label_near(site.x, site.y)
        if label == 0:
            result.floating_pins.append(site.key)
            result.partitions[site.key] = ""
            continue
        root = uf.find((index, label))
        result.partitions[site.key] = f"L{root[0]}:{root[1]}"

    groups: dict[str, list[str]] = {}
    for key, partition in result.partitions.items():
        if partition:
            groups.setdefault(partition, []).append(key)
    for keys in groups.values():
        keys.sort()
        for i, left in enumerate(keys):
            for right in keys[i + 1 :]:
                result.same_net_pairs.add((left, right))

    pinned_roots = {
        tuple(int(part) for part in partition[1:].split(":"))
        for partition in groups
    }
    result.partition_count = len(groups)
    result.island_count = len(all_roots - pinned_roots)
    return result


def compare_to_truth(result: RebuildResult, truth: dict[str, str]) -> dict:
    """Produce the machine-readable difference list and partition metrics."""
    expected = pairs_from_net_map(truth)
    observed = result.same_net_pairs
    comparison = compare_partitions(expected, observed)
    sites = {site.key: site for site in result.pin_sites}

    differences: list[dict] = []

    def describe(pair: tuple[str, str], kind: str) -> dict:
        pins = []
        for key in pair:
            site = sites.get(key)
            pins.append(
                {
                    "pin": key,
                    "x": site.x if site else None,
                    "y": site.y if site else None,
                    "layer": site.layer if site else None,
                }
            )
        return {"type": kind, "pins": pins}

    for pair in sorted(expected - observed):
        differences.append(describe(pair, "open_circuit"))
    for pair in sorted(observed - expected):
        differences.append(describe(pair, "short_circuit"))
    for key, net in sorted(truth.items()):
        if net and key in result.floating_pins:
            site = sites.get(key)
            differences.append(
                {
                    "type": "floating_pin",
                    "pins": [
                        {
                            "pin": key,
                            "x": site.x if site else None,
                            "y": site.y if site else None,
                            "layer": site.layer if site else None,
                        }
                    ],
                    "detail": "pin centre has no copper in the fabrication package",
                }
            )

    unpaired_truth = sorted(set(truth) - set(result.partitions))
    unpaired_package = sorted(set(result.partitions) - set(truth))
    for key in unpaired_truth:
        differences.append({"type": "pin_missing_from_package", "pins": [{"pin": key}]})
    for key in unpaired_package:
        differences.append({"type": "pin_missing_from_netlist", "pins": [{"pin": key}]})

    return {
        "expected_pair_count": len(expected),
        "observed_pair_count": len(observed),
        "metrics": comparison.to_dict(),
        "differences": differences,
        "difference_count": len(differences),
        "equivalent": not differences and comparison.precision == 1.0 and comparison.recall == 1.0,
    }


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_equivalence(
    gerber_zip: str | Path,
    pins_file: str | Path,
    netlist_file: str | Path,
    pitch: float = 0.05,
) -> dict:
    """Full check: parse, rasterise, rebuild, compare, report."""
    zip_path = Path(gerber_zip)
    pins_path = Path(pins_file)
    netlist_path = Path(netlist_file)
    sites = load_pin_sites(pins_path)
    truth = load_netlist(netlist_path)
    result = rebuild_partitions(zip_path, sites, pitch=pitch)
    verdict = compare_to_truth(result, truth)

    return {
        "inputs": {
            "gerber": {"path": zip_path.name, "sha256": _sha256(zip_path)},
            "pins": {"path": pins_path.name, "sha256": _sha256(pins_path)},
            "netlist": {"path": netlist_path.name, "sha256": _sha256(netlist_path)},
        },
        "geometry": {
            "grid": result.grid,
            "layers": result.layer_roles,
            "copper_pixels": result.copper_pixels,
            "connected_components": result.component_counts,
            "plated_holes": result.plated_holes,
            "non_plated_holes": result.non_plated_holes,
            "unsupported_construct_warnings": result.warnings,
        },
        "truth": {
            "pin_count": len(truth),
            "connected_pin_count": sum(1 for net in truth.values() if net),
            "net_count": len({net for net in truth.values() if net}),
            "same_net_pair_count": verdict["expected_pair_count"],
        },
        "rebuild": {
            "pin_count": len(result.pin_sites),
            "mapped_pin_count": sum(1 for p in result.partitions.values() if p),
            "floating_pins": sorted(result.floating_pins),
            "partition_count": result.partition_count,
            "copper_islands_without_pins": result.island_count,
            "same_net_pair_count": verdict["observed_pair_count"],
            "partitions": dict(sorted(result.partitions.items())),
        },
        "comparison": verdict["metrics"],
        "summary": {
            "equivalent": verdict["equivalent"],
            "difference_count": verdict["difference_count"],
            "precision": verdict["metrics"]["precision"],
            "recall": verdict["metrics"]["recall"],
        },
        "differences": verdict["differences"],
    }


def dumps_report(report: dict) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
