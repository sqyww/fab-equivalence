"""Deterministic Excellon drill-file parser.

Supports:
- M48 header with METRIC/INCH, leading/trailing zero notation
- tool definitions ``T01C0.60000``
- ``;TYPE=PLATED`` / ``;TYPE=NON_PLATED``
- round holes and ``G85`` slots (two coordinate pairs)
- multiple drill files inside a Gerber ZIP

All coordinates are normalised to millimetres.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import zipfile


_TOOL_RE = re.compile(r"^T(\d+)C([+-]?[\d.]+)", re.IGNORECASE)
_TOOL_SELECT_RE = re.compile(r"^T(\d+)$", re.IGNORECASE)
_COORD_RE = re.compile(r"X([+-]?[\d.]+)Y([+-]?[\d.]+)")
_UNIT_RE = re.compile(r"^(METRIC|INCH)", re.IGNORECASE)
_ZERO_RE = re.compile(r"(LZ|TZ)", re.IGNORECASE)
_FILE_FORMAT_RE = re.compile(r"FILE_FORMAT\s*=\s*(\d+):(\d+)", re.IGNORECASE)


def _decimals_from_mask(unit_line: str) -> int | None:
    """``METRIC,LZ,000.000`` means three decimal places in leading-zero mode."""
    parts = unit_line.split(",")
    for part in parts[1:]:
        if "." in part:
            return len(part.split(".", 1)[1])
    return None


@dataclass(frozen=True)
class Hole:
    x: float
    y: float
    diameter: float
    plated: bool
    tool: int | None
    kind: str  # "round" | "slot"
    slot_end: tuple[float, float] | None = None
    source: str = ""


@dataclass
class DrillFile:
    source: str
    unit: str
    plated: bool
    tools: dict[int, float]
    holes: list[Hole]
    warnings: list[str]

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "unit": self.unit,
            "plated": self.plated,
            "tools": {str(k): v for k, v in sorted(self.tools.items())},
            "hole_count": len(self.holes),
            "round_holes": sum(1 for h in self.holes if h.kind == "round"),
            "slots": sum(1 for h in self.holes if h.kind == "slot"),
            "holes": [
                {
                    "x": h.x,
                    "y": h.y,
                    "diameter": h.diameter,
                    "plated": h.plated,
                    "tool": h.tool,
                    "kind": h.kind,
                    "slot_end": list(h.slot_end) if h.slot_end else None,
                }
                for h in self.holes
            ],
            "warnings": list(self.warnings),
        }


def _parse_coord(raw: str, decimals: int, has_point: bool) -> float:
    """Excellon coordinates may be explicit decimals or omitted-point integers."""
    if "." in raw:
        return float(raw)
    if has_point:
        return float(raw)
    value = int(raw)
    return value / (10**decimals)


def parse_drill_bytes(data: bytes | str, source: str = "<memory>") -> DrillFile:
    text = data.decode("utf-8-sig", errors="replace") if isinstance(data, bytes) else data
    unit = "mm"
    plated = True
    zero_mode = "LZ"
    decimals = 5
    tools: dict[int, float] = {}
    current_tool: int | None = None
    holes: list[Hole] = []
    warnings: list[str] = []
    in_header = False

    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue

        if line.startswith(";"):
            upper = line.upper()
            if "TYPE=PLATED" in upper and "NON" not in upper:
                plated = True
            elif "NON_PLATED" in upper or "NON-PLATED" in upper:
                plated = False
            fmt = _FILE_FORMAT_RE.search(upper)
            if fmt:
                decimals = int(fmt.group(2))
            continue

        if line.upper().startswith("M48"):
            in_header = True
            continue
        if line == "%":
            in_header = False
            continue

        if in_header:
            unit_match = _UNIT_RE.match(line)
            if unit_match:
                unit = "mm" if unit_match.group(1).upper() == "METRIC" else "in"
                zero_match = _ZERO_RE.search(line)
                if zero_match:
                    zero_mode = zero_match.group(1).upper()
                # ``000.000`` -> 3 decimals; ``0000.00000`` -> 5 decimals.
                mask = _decimals_from_mask(line)
                if mask is not None:
                    decimals = mask
                continue
            tool_match = _TOOL_RE.match(line)
            if tool_match:
                tools[int(tool_match.group(1))] = float(tool_match.group(2))
                continue
            continue

        if line.upper().startswith("M30"):
            break
        if line.upper() in ("G05", "G90", "G91"):
            continue
        if line.upper().startswith("G") and not _COORD_RE.search(line):
            continue

        select = _TOOL_SELECT_RE.match(line)
        if select:
            current_tool = int(select.group(1))
            if current_tool not in tools:
                warnings.append(f"line {line_no}: tool T{current_tool} selected but not defined")
            continue

        pairs = _COORD_RE.findall(line)
        if not pairs:
            continue

        scale = 1.0 if unit == "mm" else 25.4
        diameter = tools.get(current_tool, 0.0) * scale
        is_slot = "G85" in line.upper() and len(pairs) >= 2
        x = _parse_coord(pairs[0][0], decimals, "." in pairs[0][0]) * scale
        y = _parse_coord(pairs[0][1], decimals, "." in pairs[0][1]) * scale
        slot_end = None
        if is_slot:
            ex = _parse_coord(pairs[1][0], decimals, "." in pairs[1][0]) * scale
            ey = _parse_coord(pairs[1][1], decimals, "." in pairs[1][1]) * scale
            slot_end = (ex, ey)
        holes.append(
            Hole(
                x=x,
                y=y,
                diameter=diameter,
                plated=plated,
                tool=current_tool,
                kind="slot" if is_slot else "round",
                slot_end=slot_end,
                source=source,
            )
        )

    return DrillFile(
        source=source,
        unit=unit,
        plated=plated,
        tools=tools,
        holes=holes,
        warnings=warnings,
    )


def parse_drill(path: str | Path) -> DrillFile:
    file_path = Path(path)
    return parse_drill_bytes(file_path.read_bytes(), source=file_path.name)


def parse_drill_archive(path: str | Path) -> list[DrillFile]:
    """Parse every ``*.DRL`` / ``*.drl`` file in a ZIP archive."""
    file_path = Path(path)
    results: list[DrillFile] = []
    with zipfile.ZipFile(file_path) as archive:
        for name in archive.namelist():
            if name.lower().endswith((".drl", ".txt")) and (
                "drill" in name.lower() or name.lower().endswith(".drl")
            ):
                results.append(parse_drill_bytes(archive.read(name), source=name))
    return results
