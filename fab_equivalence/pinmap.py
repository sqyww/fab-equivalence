"""Derive absolute pin coordinates from the EDA project and align them to Gerber.

An ``.eprj3`` folder project stores ``COMPONENT`` placements and ``PAD``
footprint templates separately. A ``PAD_NET`` record joins them:
``["PAD_NET", component_uuid, pin, pad_id] -> {"padNet": ...}``.

Measured on the 555 board, the project coordinate system and the exported
Gerber coordinate system are the **same** system:

    absolute_mm = component_mm + pad_relative_mm

with both source values converted from mil (x 0.0254). No mirroring, rotation
or offset is required. Some ``pad_id`` values are reused by several footprints,
so the correct template is selected by geometric alignment against the Gerber
pad flashes. Alignment is an *input preparation* step: it decides which pin
identity belongs to which coordinate. The equivalence verdict is still made
independently by rasterising copper and rebuilding connected components.

The residual of every alignment is reported so the calibration itself is
inspectable rather than assumed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
from pathlib import Path
import zipfile

from .assembly import parse_cpl
from .gerber import _is_copper_layer, parse_gerber_bytes
from .project import _iter_epcb_records, map_designators, parse_eprj3
from .rebuild import PinSite, dumps_report, layer_role

MIL_TO_MM = 0.0254


@dataclass(frozen=True)
class PadTemplate:
    pad_id: str
    num: str
    rel_x: float
    rel_y: float
    layer_id: int
    plated: bool
    pad_angle: float
    relative_angle: float


@dataclass(frozen=True)
class PadNetRecord:
    component_uuid: str
    pin: str
    pad_id: str
    net: str


@dataclass(frozen=True)
class FlashSite:
    x: float
    y: float
    layer: str  # "top" | "bottom" | "inner"
    source: str


@dataclass
class PinMap:
    project_path: str
    pcb_path: str
    sites: list[PinSite] = field(default_factory=list)
    netlist: dict[str, str] = field(default_factory=dict)
    calibration: dict = field(default_factory=dict)
    residuals: dict[str, float] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "project_path": self.project_path,
            "pcb_path": self.pcb_path,
            "pin_count": len(self.sites),
            "connected_pin_count": sum(1 for net in self.netlist.values() if net),
            "net_count": len({net for net in self.netlist.values() if net}),
            "calibration": self.calibration,
            "residuals_mm": {k: round(v, 6) for k, v in sorted(self.residuals.items())},
            "warnings": list(self.warnings),
        }


def parse_pad_templates(path: str | Path) -> dict[str, list[PadTemplate]]:
    """Read ``PAD`` footprint templates (coordinates relative to a component)."""
    templates: dict[str, list[PadTemplate]] = {}
    for _, header, payload in _iter_epcb_records(Path(path)):
        if header.get("type") != "PAD":
            continue
        pad_id = str(header.get("id"))
        templates.setdefault(pad_id, []).append(
            PadTemplate(
                pad_id=pad_id,
                num=str(payload.get("num", "")),
                rel_x=float(payload.get("centerX", 0.0)) * MIL_TO_MM,
                rel_y=float(payload.get("centerY", 0.0)) * MIL_TO_MM,
                layer_id=int(payload.get("layerId", 0)),
                plated=bool(payload.get("plated", True)),
                pad_angle=float(payload.get("padAngle", 0.0)),
                relative_angle=float(payload.get("relativeAngle", 0.0)),
            )
        )
    return templates


def parse_pad_net_records(path: str | Path) -> list[PadNetRecord]:
    """Read authoritative ``pin -> net`` records with their pad identity."""
    records: list[PadNetRecord] = []
    for line_no, header, payload in _iter_epcb_records(Path(path)):
        if header.get("type") != "PAD_NET":
            continue
        raw = header.get("id")
        try:
            parts = json.loads(raw) if isinstance(raw, str) else raw
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(parts, list) or len(parts) < 4:
            continue
        records.append(
            PadNetRecord(
                component_uuid=str(parts[1]),
                pin=str(parts[2]),
                pad_id=str(parts[3]),
                net=str(payload.get("padNet") or ""),
            )
        )
    return records


def component_positions(path: str | Path) -> dict[str, tuple[float, float]]:
    """Absolute component origins in mm."""
    positions: dict[str, tuple[float, float]] = {}
    for _, header, payload in _iter_epcb_records(Path(path)):
        if header.get("type") != "COMPONENT":
            continue
        uuid = header.get("id")
        if isinstance(uuid, list):
            uuid = uuid[0] if uuid else ""
        x, y = payload.get("x"), payload.get("y")
        if uuid and isinstance(x, (int, float)) and isinstance(y, (int, float)):
            positions[str(uuid)] = (float(x) * MIL_TO_MM, float(y) * MIL_TO_MM)
    return positions


def gerber_flash_sites(path: str | Path) -> list[FlashSite]:
    """Pad flashes from every copper layer of a Gerber ZIP."""
    file_path = Path(path)
    sites: list[FlashSite] = []
    with zipfile.ZipFile(file_path) as archive:
        for name in sorted(archive.namelist()):
            if not _is_copper_layer(name):
                continue
            layer = parse_gerber_bytes(archive.read(name), source=name)
            role = layer_role(name)
            for flash in layer.flashes:
                sites.append(FlashSite(flash.x, flash.y, role, name))
    return sites


def _nearest_flash(sites: list[FlashSite], x: float, y: float) -> tuple[float, FlashSite | None]:
    best: tuple[float, FlashSite | None] = (float("inf"), None)
    for site in sites:
        distance = math.hypot(site.x - x, site.y - y)
        if distance < best[0]:
            best = (distance, site)
    return best


def build_pin_map(
    project: str | Path,
    cpl: str | Path,
    gerber_zip: str | Path,
    tolerance_mm: float = 0.15,
) -> PinMap:
    """Derive pin sites and the native netlist from an ``.eprj3`` project.

    Returns a ``PinMap`` whose ``sites`` can be fed directly to
    ``rebuild_partitions``, and whose ``netlist`` can be fed to
    ``compare_to_truth``.
    """
    project_path = Path(project)
    cpl_path = Path(cpl)
    zip_path = Path(gerber_zip)

    truth = parse_eprj3(project_path)
    if not truth.pcb_path:
        raise ValueError(f"no pcb/*.epcb2 document found for {project_path}")
    pcb_path = Path(truth.pcb_path)
    cpl_rows = parse_cpl(cpl_path)
    truth = map_designators(truth, cpl_rows)

    positions = component_positions(pcb_path)
    templates = parse_pad_templates(pcb_path)
    records = parse_pad_net_records(pcb_path)
    flashes = gerber_flash_sites(zip_path)

    result = PinMap(project_path=str(project_path), pcb_path=str(pcb_path))
    result.warnings.extend(truth.warnings)

    ambiguous = sum(1 for group in templates.values() if len(group) > 1)
    residual_values: list[float] = []

    for record in records:
        origin = positions.get(record.component_uuid)
        designator = truth.component_map.get(record.component_uuid, "")
        key = f"{designator}.{record.pin}" if designator else f"{record.component_uuid}.{record.pin}"
        if origin is None:
            result.warnings.append(f"{key}: component origin not found")
            continue
        group = templates.get(record.pad_id)
        if not group:
            result.warnings.append(f"{key}: pad template {record.pad_id} not found")
            continue

        best: tuple[float, int, float, float, FlashSite | None] | None = None
        for index, template in enumerate(group):
            x = origin[0] + template.rel_x
            y = origin[1] + template.rel_y
            distance, flash = _nearest_flash(flashes, x, y)
            candidate = (distance, index, x, y, flash)
            if best is None or candidate[:2] < best[:2]:
                best = candidate

        assert best is not None
        distance, index, x, y, flash = best
        result.residuals[key] = distance
        residual_values.append(distance)
        if distance > tolerance_mm:
            result.warnings.append(
                f"{key}: alignment residual {distance:.4f} mm exceeds {tolerance_mm} mm "
                f"(template #{index} of {record.pad_id})"
            )
        role = flash.layer if flash else "top"
        result.sites.append(
            PinSite(designator=designator, pin=record.pin, x=x, y=y, layer=role)
        )
        result.netlist[key] = record.net

    result.sites.sort(key=lambda site: (site.designator, site.pin))
    result.netlist = dict(sorted(result.netlist.items()))
    result.calibration = {
        "transform": "identity",
        "formula": "absolute_mm = component_mm + pad_relative_mm",
        "source_unit": "mil",
        "unit_scale": MIL_TO_MM,
        "mirror": False,
        "rotation_deg": 0.0,
        "offset_mm": [0.0, 0.0],
        "component_count": len(positions),
        "cpl_row_count": len(cpl_rows),
        "pad_template_ids": len(templates),
        "pad_template_records": sum(len(group) for group in templates.values()),
        "ambiguous_template_ids": ambiguous,
        "gerber_flash_count": len(flashes),
        "pad_net_records": len(records),
        "matched_pins": len(result.sites),
        "tolerance_mm": tolerance_mm,
        "max_residual_mm": round(max(residual_values), 6) if residual_values else None,
        "mean_residual_mm": round(sum(residual_values) / len(residual_values), 6)
        if residual_values
        else None,
        "residual_over_tolerance": sum(1 for value in residual_values if value > tolerance_mm),
    }
    return result


def write_pin_table(pin_map: PinMap, pins_path: str | Path, netlist_path: str | Path) -> None:
    """Materialise the derived pin table and netlist as reviewable JSON files."""
    pins_file = Path(pins_path)
    netlist_file = Path(netlist_path)
    pins_file.parent.mkdir(parents=True, exist_ok=True)
    netlist_file.parent.mkdir(parents=True, exist_ok=True)
    pins_payload = {
        "source": "eprj3",
        "unit": "mm",
        "calibration": pin_map.calibration,
        "pins": [
            {
                "designator": site.designator,
                "pin": site.pin,
                "x": round(site.x, 6),
                "y": round(site.y, 6),
                "layer": site.layer,
            }
            for site in pin_map.sites
        ],
    }
    netlist_payload = {
        "source": "eprj3",
        "pin_net": pin_map.netlist,
    }
    pins_file.write_text(dumps_report(pins_payload), encoding="utf-8")
    netlist_file.write_text(dumps_report(netlist_payload), encoding="utf-8")


def calibration_report(pin_map: PinMap, cpl_path: str | Path) -> dict:
    """A standalone, hash-stamped calibration report."""
    return {
        "inputs": {
            "project": {
                "path": Path(pin_map.project_path).name,
                "sha256": hashlib.sha256(Path(pin_map.project_path).read_bytes()).hexdigest(),
            },
            "pcb": {
                "path": Path(pin_map.pcb_path).name,
                "sha256": hashlib.sha256(Path(pin_map.pcb_path).read_bytes()).hexdigest(),
            },
            "cpl": {
                "path": Path(cpl_path).name,
                "sha256": hashlib.sha256(Path(cpl_path).read_bytes()).hexdigest(),
            },
        },
        **pin_map.to_dict(),
    }
