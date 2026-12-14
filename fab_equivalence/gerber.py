"""Minimal, deterministic RS-274X Gerber parser.

Supported scope:
- FS / MO / AD / LP extended commands
- absolute coordinates and linear interpolation
- aperture selection, flashes, draws and regions

The parser deliberately reports unsupported constructs instead of silently
ignoring them. It is the input layer for the connectivity reconstruction
engine, not yet a complete Gerber implementation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import hashlib
import json
import re
import zipfile
from typing import Iterable


_TOKEN_RE = re.compile(r"\s*%[^%]*%|[^*]+\*")
_COORD_RE = re.compile(r"([XY])([+-]?\d+)")
_G_RE = re.compile(r"G(\d+)")
_D_RE = re.compile(r"D(\d+)")
_AD_RE = re.compile(r"ADD(\d+)([^,*]+)(?:,(.*))?")
_FS_RE = re.compile(r"FS([LT]?)([AI]?)X(\d)(\d)Y(\d)(\d)")
_COPPER_SUFFIXES = (".gtl", ".gbl", ".g1", ".g2", ".g3", ".g4", ".cmp", ".sol")


@dataclass(frozen=True)
class Aperture:
    code: int
    kind: str
    params: tuple[float, ...]
    raw: str


@dataclass(frozen=True)
class Point:
    x: float
    y: float


@dataclass(frozen=True)
class Flash:
    x: float
    y: float
    aperture: int | None
    polarity: str
    line: int


@dataclass(frozen=True)
class Draw:
    start: Point | None
    end: Point
    aperture: int | None
    polarity: str
    interpolation: int
    line: int


@dataclass(frozen=True)
class Region:
    points: tuple[Point, ...]
    polarity: str
    line: int


@dataclass
class GerberLayer:
    source: str
    unit: str = "mm"
    source_unit: str = "mm"
    x_integer: int = 2
    x_decimal: int = 4
    y_integer: int = 2
    y_decimal: int = 4
    apertures: dict[int, Aperture] = field(default_factory=dict)
    flashes: list[Flash] = field(default_factory=list)
    draws: list[Draw] = field(default_factory=list)
    regions: list[Region] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def undefined_aperture_references(self) -> int:
        refs = [f.aperture for f in self.flashes] + [d.aperture for d in self.draws]
        return sum(1 for code in refs if code is not None and code not in self.apertures)

    def to_dict(self) -> dict:
        points: list[Point] = []
        points.extend(Point(f.x, f.y) for f in self.flashes)
        points.extend(d.end for d in self.draws)
        for region in self.regions:
            points.extend(region.points)
        bbox = None
        if points:
            xs = [p.x for p in points]
            ys = [p.y for p in points]
            bbox = [min(xs), min(ys), max(xs), max(ys)]
        return {
            "source": self.source,
            "unit": self.unit,
            "source_unit": self.source_unit,
            "format": {
                "x": [self.x_integer, self.x_decimal],
                "y": [self.y_integer, self.y_decimal],
            },
            "apertures": [
                {
                    "code": a.code,
                    "kind": a.kind,
                    "params": list(a.params),
                    "raw": a.raw,
                }
                for a in self.apertures.values()
            ],
            "counts": {
                "apertures": len(self.apertures),
                "flashes": len(self.flashes),
                "draws": len(self.draws),
                "regions": len(self.regions),
                "undefined_aperture_references": self.undefined_aperture_references,
            },
            "bbox_mm": bbox,
            "warnings": list(self.warnings),
        }


def _coord(raw: str, decimals: int) -> float:
    return int(raw) / (10**decimals)


def _parse_aperture(body: str) -> Aperture | None:
    match = _AD_RE.fullmatch(body.strip())
    if not match:
        return None
    code = int(match.group(1))
    kind = match.group(2).strip()
    raw_params = match.group(3) or ""
    params: list[float] = []
    for item in raw_params.split("X"):
        if not item:
            continue
        try:
            params.append(float(item))
        except ValueError:
            params.append(float("nan"))
    return Aperture(code=code, kind=kind, params=tuple(params), raw=body.strip())


def parse_gerber_bytes(data: bytes | str, source: str = "<memory>") -> GerberLayer:
    if isinstance(data, bytes):
        text = data.decode("utf-8-sig", errors="replace")
    else:
        text = data
    layer = GerberLayer(source=source)
    current: Point | None = None
    current_aperture: int | None = None
    polarity = "D"
    interpolation = 1
    absolute = True
    region_start: int | None = None
    region_points: list[Point] = []
    saw_format = False

    for match in _TOKEN_RE.finditer(text):
        token = match.group(0).strip()
        line_no = text.count("\n", 0, match.start()) + 1
        if not token:
            continue

        if token.startswith("%"):
            body = token[1:-1].strip()
            for command in body.split("*"):
                command = command.strip()
                if not command:
                    continue
                if command.startswith("FS"):
                    fs = _FS_RE.fullmatch(command)
                    if fs:
                        layer.x_integer = int(fs.group(3))
                        layer.x_decimal = int(fs.group(4))
                        layer.y_integer = int(fs.group(5))
                        layer.y_decimal = int(fs.group(6))
                        saw_format = True
                    else:
                        layer.warnings.append(f"line {line_no}: unsupported FS format: {command}")
                elif command.startswith("MO"):
                    unit = command[2:].upper()
                    if unit == "MM":
                        layer.unit = "mm"
                    elif unit == "IN":
                        layer.unit = "in"
                    else:
                        layer.warnings.append(f"line {line_no}: unknown unit: {command}")
                elif command.startswith("AD"):
                    aperture = _parse_aperture(command)
                    if aperture is None:
                        layer.warnings.append(f"line {line_no}: malformed aperture: {command}")
                    else:
                        layer.apertures[aperture.code] = aperture
                elif command.startswith("LP"):
                    code = command[2:].upper()
                    polarity = "D" if code == "D" else "C" if code == "C" else polarity
                elif command.startswith("AM"):
                    # Macros are retained through their AD references.
                    pass
                elif command.startswith(("SR", "LM", "LR", "LS")):
                    layer.warnings.append(f"line {line_no}: unsupported transform: {command}")
            continue

        body = token[:-1].strip()
        if not body or body.startswith("G04"):
            continue
        body = re.sub(r"\s+", "", body)

        gcodes = [int(value) for value in _G_RE.findall(body)]
        dcodes = [int(value) for value in _D_RE.findall(body)]
        for code in dcodes:
            if code >= 10:
                current_aperture = code
        operation = next((code for code in dcodes if code <= 3), None)

        if 70 in gcodes:
            layer.unit = "in"
        if 71 in gcodes:
            layer.unit = "mm"
        if 90 in gcodes:
            absolute = True
        if 91 in gcodes:
            absolute = False
            layer.warnings.append(f"line {line_no}: incremental coordinates are not supported")
        if 1 in gcodes:
            interpolation = 1
        elif 2 in gcodes:
            interpolation = 2
        elif 3 in gcodes:
            interpolation = 3

        if 36 in gcodes:
            region_start = line_no
            region_points = []

        coords = {axis: raw for axis, raw in _COORD_RE.findall(body)}
        if coords:
            x_raw = coords.get("X")
            y_raw = coords.get("Y")
            x = (
                _coord(x_raw, layer.x_decimal)
                if x_raw is not None
                else (current.x if current else 0.0)
            )
            y = (
                _coord(y_raw, layer.y_decimal)
                if y_raw is not None
                else (current.y if current else 0.0)
            )
            if not absolute and current is not None:
                x = current.x + x
                y = current.y + y
            new_point = Point(x, y)

            if operation == 3:
                layer.flashes.append(
                    Flash(x=x, y=y, aperture=current_aperture, polarity=polarity, line=line_no)
                )
                if region_start is not None:
                    region_points.append(new_point)
            elif operation == 2:
                if region_start is not None and (not region_points or region_points[-1] != new_point):
                    region_points.append(new_point)
            elif operation == 1:
                if region_start is not None:
                    if not region_points or region_points[-1] != new_point:
                        region_points.append(new_point)
                else:
                    layer.draws.append(
                        Draw(
                            start=current,
                            end=new_point,
                            aperture=current_aperture,
                            polarity=polarity,
                            interpolation=interpolation,
                            line=line_no,
                        )
                    )
                    if interpolation in (2, 3):
                        layer.warnings.append(
                            f"line {line_no}: arc recorded but arc geometry is not reconstructed yet"
                        )
            current = new_point

        if 37 in gcodes:
            if region_start is None:
                layer.warnings.append(f"line {line_no}: G37 without G36")
            elif len(region_points) >= 3:
                layer.regions.append(
                    Region(points=tuple(region_points), polarity=polarity, line=region_start)
                )
            else:
                layer.warnings.append(f"line {region_start}: region has fewer than 3 points")
            region_start = None
            region_points = []

        if "M02" in body:
            break

    if layer.unit == "in":
        # RS-274X allows MOIN (inches) with FSLAX36Y36 etc. Normalise every
        # geometric value to millimetres so all downstream layers share a grid.
        scale = 25.4

        def scaled(point: Point) -> Point:
            return Point(point.x * scale, point.y * scale)

        layer.source_unit = "in"
        layer.flashes = [
            Flash(f.x * scale, f.y * scale, f.aperture, f.polarity, f.line)
            for f in layer.flashes
        ]
        layer.draws = [
            Draw(
                scaled(d.start) if d.start is not None else None,
                scaled(d.end),
                d.aperture,
                d.polarity,
                d.interpolation,
                d.line,
            )
            for d in layer.draws
        ]
        layer.regions = [
            Region(tuple(scaled(p) for p in r.points), r.polarity, r.line)
            for r in layer.regions
        ]
        layer.apertures = {
            code: Aperture(
                aperture.code,
                aperture.kind,
                tuple(value * scale for value in aperture.params),
                aperture.raw,
            )
            for code, aperture in layer.apertures.items()
        }
        layer.unit = "mm"

    if not saw_format:
        layer.warnings.append("FS format not found; using 2 integer / 4 decimal fallback")
    if current_aperture is not None and current_aperture not in layer.apertures:
        layer.warnings.append(f"aperture D{current_aperture} is referenced but not defined")
    return layer


def parse_gerber(path: str | Path) -> GerberLayer:
    file_path = Path(path)
    return parse_gerber_bytes(file_path.read_bytes(), source=str(file_path))


def _is_copper_layer(name: str) -> bool:
    lower = name.lower()
    return lower.endswith(_COPPER_SUFFIXES)


def probe_gerber(path: str | Path) -> dict:
    file_path = Path(path)
    raw = file_path.read_bytes()
    layers: list[GerberLayer] = []
    if zipfile.is_zipfile(file_path):
        with zipfile.ZipFile(file_path) as archive:
            for name in archive.namelist():
                if _is_copper_layer(name):
                    layers.append(parse_gerber_bytes(archive.read(name), source=name))
    else:
        layers.append(parse_gerber_bytes(raw, source=file_path.name))

    layer_dicts = [layer.to_dict() for layer in layers]
    total_flashes = sum(len(layer.flashes) for layer in layers)
    total_draws = sum(len(layer.draws) for layer in layers)
    total_regions = sum(len(layer.regions) for layer in layers)
    undefined = sum(layer.undefined_aperture_references for layer in layers)
    pad_feasible = total_flashes > 0 and undefined == 0
    connectivity_ready = total_draws + total_regions > 0

    notes: list[str] = []
    if not layers:
        notes.append("No copper layers were found in the input.")
    if total_flashes == 0:
        notes.append("No pad flashes were found; pad recognition cannot be evaluated.")
    if undefined:
        notes.append(f"{undefined} object(s) reference undefined apertures.")
    if not connectivity_ready:
        notes.append(
            "No draws or regions were found. Pad recognition is testable, but this input "
            "is not yet a connectivity golden fixture."
        )

    return {
        "input": file_path.name,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "layers": layer_dicts,
        "summary": {
            "copper_layers": len(layers),
            "flashes": total_flashes,
            "draws": total_draws,
            "regions": total_regions,
            "undefined_aperture_references": undefined,
            "pad_recognition_feasible": pad_feasible,
            "connectivity_fixture_ready": connectivity_ready,
        },
        "notes": notes,
    }


def dumps_report(report: dict) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
