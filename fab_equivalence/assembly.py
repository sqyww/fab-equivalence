"""CPL / BOM parsing and designator-set consistency checks.

Only the Python standard library is used: the BOM is an OOXML workbook
parsed as a ZIP + XML, and CPL is a tab-separated UTF-16 CSV.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import csv
import io
import re
import xml.etree.ElementTree as ET
import zipfile


_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_CELL_COL_RE = re.compile(r"^([A-Z]+)")


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _number(value: str) -> float:
    """Strip unit suffixes such as ``35.291mm`` and return a float."""
    if value is None:
        return 0.0
    cleaned = re.sub(r"[^\d.+-]", "", str(value))
    if cleaned in ("", "+", "-", "."):
        return 0.0
    try:
        return float(cleaned)
    except ValueError:
        return 0.0


@dataclass
class CPLRow:
    designator: str
    device: str
    footprint: str
    mid_x: float
    mid_y: float
    pad_x: float
    pad_y: float
    pins: int
    layer: str
    rotation: float
    smd: str

    def to_dict(self) -> dict:
        return {
            "designator": self.designator,
            "device": self.device,
            "footprint": self.footprint,
            "mid_x": self.mid_x,
            "mid_y": self.mid_y,
            "pad_x": self.pad_x,
            "pad_y": self.pad_y,
            "pins": self.pins,
            "layer": self.layer,
            "rotation": self.rotation,
            "smd": self.smd,
        }


@dataclass
class BOMRow:
    quantity: int
    comment: str
    designators: list[str]
    footprint: str
    value: str
    manufacturer_part: str
    supplier_part: str

    def to_dict(self) -> dict:
        return {
            "quantity": self.quantity,
            "comment": self.comment,
            "designators": list(self.designators),
            "footprint": self.footprint,
            "value": self.value,
            "manufacturer_part": self.manufacturer_part,
            "supplier_part": self.supplier_part,
        }


@dataclass
class ConsistencyResult:
    cpl_designators: list[str] = field(default_factory=list)
    bom_designators: list[str] = field(default_factory=list)
    missing_in_bom: list[str] = field(default_factory=list)
    extra_in_bom: list[str] = field(default_factory=list)
    quantity_mismatches: list[str] = field(default_factory=list)
    duplicate_designators: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not (
            self.missing_in_bom
            or self.extra_in_bom
            or self.quantity_mismatches
            or self.duplicate_designators
        )

    @property
    def differences(self) -> list[dict]:
        diffs: list[dict] = []
        for ref in self.missing_in_bom:
            diffs.append({"type": "missing_in_bom", "designator": ref})
        for ref in self.extra_in_bom:
            diffs.append({"type": "extra_in_bom", "designator": ref})
        for item in self.quantity_mismatches:
            diffs.append({"type": "quantity_mismatch", "detail": item})
        for ref in self.duplicate_designators:
            diffs.append({"type": "duplicate_designator", "designator": ref})
        return diffs

    def to_dict(self) -> dict:
        return {
            "cpl_designator_count": len(self.cpl_designators),
            "bom_designator_count": len(self.bom_designators),
            "cpl_designators": list(self.cpl_designators),
            "bom_designators": list(self.bom_designators),
            "ok": self.ok,
            "difference_count": len(self.differences),
            "differences": self.differences,
        }


def parse_cpl(path: str | Path) -> list[CPLRow]:
    data = Path(path).read_bytes()
    text = _decode(data)
    reader = csv.DictReader(io.StringIO(text), delimiter="\t")
    rows: list[CPLRow] = []
    for raw in reader:
        if not raw:
            continue
        get = lambda key: (raw.get(key) or "").strip().strip('"')
        designator = get("Designator")
        if not designator:
            continue
        rows.append(
            CPLRow(
                designator=designator,
                device=get("Device"),
                footprint=get("Footprint"),
                mid_x=_number(get("Mid X")),
                mid_y=_number(get("Mid Y")),
                pad_x=_number(get("Pad X")),
                pad_y=_number(get("Pad Y")),
                pins=int(_number(get("Pins"))),
                layer=get("Layer"),
                rotation=_number(get("Rotation")),
                smd=get("SMD"),
            )
        )
    return rows


def _shared_strings(archive: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in archive.namelist():
        return []
    root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
    strings: list[str] = []
    for si in root.findall(f"{_NS}si"):
        strings.append("".join(t.text or "" for t in si.iter(f"{_NS}t")))
    return strings


def _cell_value(cell: ET.Element, shared: list[str]) -> str:
    kind = cell.get("t")
    if kind == "inlineStr":
        node = cell.find(f"{_NS}is")
        return "".join(t.text or "" for t in node.iter(f"{_NS}t")) if node is not None else ""
    value = cell.find(f"{_NS}v")
    if value is None or value.text is None:
        return ""
    if kind == "s":
        try:
            return shared[int(value.text)]
        except (ValueError, IndexError):
            return ""
    return value.text


def parse_bom(path: str | Path) -> list[BOMRow]:
    file_path = Path(path)
    with zipfile.ZipFile(file_path) as archive:
        shared = _shared_strings(archive)
        first_sheet = next(
            (n for n in archive.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
            None,
        )
        if first_sheet is None:
            raise ValueError("No worksheet found in BOM workbook")
        root = ET.fromstring(archive.read(first_sheet))

        table: list[dict[str, str]] = []
        for row in root.iter(f"{_NS}row"):
            cells: dict[str, str] = {}
            for cell in row.findall(f"{_NS}c"):
                ref = cell.get("r", "")
                match = _CELL_COL_RE.match(ref)
                if match:
                    cells[match.group(1)] = _cell_value(cell, shared)
            table.append(cells)

    if not table:
        return []
    header = table[0]
    column_for = {
        name: col for col, name in header.items() if name
    }

    def value(cells: dict[str, str], name: str) -> str:
        col = column_for.get(name)
        return cells.get(col, "") if col else ""

    rows: list[BOMRow] = []
    for cells in table[1:]:
        raw_refs = value(cells, "Designator").strip()
        if not raw_refs:
            continue
        designators = [item.strip() for item in raw_refs.split(",") if item.strip()]
        rows.append(
            BOMRow(
                quantity=int(_number(value(cells, "Quantity"))),
                comment=value(cells, "Comment"),
                designators=designators,
                footprint=value(cells, "Footprint"),
                value=value(cells, "Value"),
                manufacturer_part=value(cells, "Manufacturer Part"),
                supplier_part=value(cells, "Supplier Part"),
            )
        )
    return rows


def compare_designators(cpl_rows: list[CPLRow], bom_rows: list[BOMRow]) -> ConsistencyResult:
    cpl_refs = [row.designator for row in cpl_rows]
    bom_refs = [ref for row in bom_rows for ref in row.designators]
    cpl_set, bom_set = set(cpl_refs), set(bom_refs)

    duplicates = sorted(
        ref for ref in set(bom_refs) if bom_refs.count(ref) > 1
    )
    quantity_mismatches = [
        f"{','.join(row.designators)}: quantity={row.quantity}, designators={len(row.designators)}"
        for row in bom_rows
        if row.quantity != len(row.designators)
    ]
    return ConsistencyResult(
        cpl_designators=sorted(cpl_refs),
        bom_designators=sorted(bom_refs),
        missing_in_bom=sorted(cpl_set - bom_set),
        extra_in_bom=sorted(bom_set - cpl_set),
        quantity_mismatches=quantity_mismatches,
        duplicate_designators=duplicates,
    )
