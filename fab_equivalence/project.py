"""Read-only extraction of the native netlist truth from a ``.eprj3`` project.

An ``.eprj3`` file in folder mode is a JSON manifest pointing at
``pcb/*.epcb2`` documents. Each ``.epcb2`` line is ``{header}||{body}|``.
``PAD_NET`` records carry the authoritative pin-to-net assignment, so the
truth never depends on FabGate's own Gerber reconstruction.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import json
import math
import re


MIL_TO_MM = 0.0254


@dataclass
class PinNet:
    component_uuid: str
    pin: str
    net: str
    designator: str = ""

    @property
    def key(self) -> str:
        ref = self.designator or self.component_uuid
        return f"{ref}.{self.pin}"

    @property
    def connected(self) -> bool:
        return bool(self.net)

    def to_dict(self) -> dict:
        return {
            "designator": self.designator,
            "pin": self.pin,
            "net": self.net,
            "component_uuid": self.component_uuid,
            "connected": self.connected,
        }


@dataclass
class ProjectTruth:
    project_path: str
    pcb_path: str = ""
    components: dict[str, tuple[float, float]] = field(default_factory=dict)
    component_angles: dict[str, float] = field(default_factory=dict)
    pins: list[PinNet] = field(default_factory=list)
    component_map: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @property
    def nets(self) -> list[str]:
        return sorted({p.net for p in self.pins if p.connected})

    @property
    def connected_pins(self) -> list[PinNet]:
        return [p for p in self.pins if p.connected]

    @property
    def no_connect_pins(self) -> list[PinNet]:
        return [p for p in self.pins if not p.connected]

    @property
    def same_net_pairs(self) -> set[tuple[str, str]]:
        groups: dict[str, list[str]] = {}
        for pin in self.connected_pins:
            groups.setdefault(pin.net, []).append(pin.key)
        pairs: set[tuple[str, str]] = set()
        for keys in groups.values():
            for i, left in enumerate(keys):
                for right in keys[i + 1 :]:
                    pairs.add(tuple(sorted((left, right))))
        return pairs

    def to_dict(self) -> dict:
        return {
            "project_path": self.project_path,
            "pcb_path": self.pcb_path,
            "component_count": len(self.components),
            "pin_count": len(self.pins),
            "connected_pin_count": len(self.connected_pins),
            "no_connect_pin_count": len(self.no_connect_pins),
            "nets": self.nets,
            "component_map": dict(self.component_map),
            "same_net_pair_count": len(self.same_net_pairs),
            "pins": [p.to_dict() for p in self.pins],
            "warnings": list(self.warnings),
        }


def _iter_epcb_records(path: Path):
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip().rstrip("|")
        if "||" not in line:
            continue
        head, body = line.split("||", 1)
        try:
            header = json.loads(head)
            payload = json.loads(body)
        except json.JSONDecodeError:
            continue
        yield line_no, header, payload


def _load_manifest(project_path: Path) -> dict:
    return json.loads(project_path.read_text(encoding="utf-8"))


def _find_pcb_file(project_path: Path, manifest: dict) -> Path | None:
    root = project_path.parent
    candidates = sorted(root.glob("pcb/*.epcb2"))
    if candidates:
        # Prefer the file that actually contains components.
        for candidate in candidates:
            for _, header, _ in _iter_epcb_records(candidate):
                if header.get("type") == "COMPONENT":
                    return candidate
        return candidates[0]
    return None


def parse_epcb(path: str | Path) -> ProjectTruth:
    pcb_path = Path(path)
    truth = ProjectTruth(project_path=str(pcb_path), pcb_path=str(pcb_path))
    for line_no, header, payload in _iter_epcb_records(pcb_path):
        kind = header.get("type")
        if kind == "COMPONENT":
            uuid = header.get("id")
            if isinstance(uuid, list):
                uuid = uuid[0] if uuid else ""
            x = payload.get("x")
            y = payload.get("y")
            angle = payload.get("angle", 0.0)
            if uuid and isinstance(angle, (int, float)):
                truth.component_angles[str(uuid)] = float(angle)
            if uuid and isinstance(x, (int, float)) and isinstance(y, (int, float)):
                truth.components[str(uuid)] = (float(x) * MIL_TO_MM, float(y) * MIL_TO_MM)
        elif kind == "PAD_NET":
            raw_id = header.get("id")
            try:
                parts = json.loads(raw_id) if isinstance(raw_id, str) else raw_id
            except (TypeError, json.JSONDecodeError):
                truth.warnings.append(f"line {line_no}: unparsable PAD_NET id")
                continue
            if not isinstance(parts, list) or len(parts) < 3:
                truth.warnings.append(f"line {line_no}: unexpected PAD_NET id shape")
                continue
            uuid, pin = str(parts[1]), str(parts[2])
            net = payload.get("padNet") or ""
            truth.pins.append(PinNet(component_uuid=uuid, pin=pin, net=str(net)))
    return truth


def parse_eprj3(path: str | Path) -> ProjectTruth:
    project_path = Path(path)
    manifest = _load_manifest(project_path)
    pcb_file = _find_pcb_file(project_path, manifest)
    truth = ProjectTruth(project_path=str(project_path))
    if pcb_file is None:
        truth.warnings.append("No pcb/*.epcb2 document found")
        return truth
    parsed = parse_epcb(pcb_file)
    parsed.project_path = str(project_path)
    parsed.pcb_path = str(pcb_file)
    return parsed


def map_designators(
    truth: ProjectTruth,
    cpl,  # iterable of objects with designator / mid_x / mid_y
    tolerance_mm: float = 0.35,
) -> ProjectTruth:
    """Attach CPL designators to component UUIDs by matching placement centres."""
    rows = list(cpl)
    used: set[str] = set()
    for uuid, (x, y) in truth.components.items():
        best: tuple[float, str] | None = None
        for row in rows:
            if row.designator in used:
                continue
            distance = math.hypot(row.mid_x - x, row.mid_y - y)
            if best is None or distance < best[0]:
                best = (distance, row.designator)
        if best is not None and best[0] <= tolerance_mm:
            truth.component_map[uuid] = best[1]
            used.add(best[1])
        else:
            truth.warnings.append(
                f"component {uuid}: no CPL designator within {tolerance_mm} mm "
                f"(best={best[0]:.3f} mm)" if best else f"component {uuid}: no CPL rows"
            )
    for pin in truth.pins:
        pin.designator = truth.component_map.get(pin.component_uuid, "")
    return truth
