"""Cross-source sanity checks that do not need copper reconstruction.

Three checks promised by the project goal but independent of the equivalence
verdict:

- Layer inventory: map fabrication files to Gerber/Excellon roles and flag
  required layers that are absent.
- Rotation basis: compare CPL rotations with ``.eprj3`` ``COMPONENT`` angles,
  derive the global basis offset, and flag per-part outliers.
- Drill alignment: every plated hole must sit on or near a pad flash; a hole
  with no nearby pad is reported as ``drill_off_pad``.

All three are deterministic and use the standard library only.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path

from .excellon import Hole

_REQUIRED_ROLES = ("top_copper", "bottom_copper", "board_outline", "drill")
_OPTIONAL_ROLES = (
    "top_soldermask",
    "bottom_soldermask",
    "top_silkscreen",
    "bottom_silkscreen",
    "top_paste",
    "bottom_paste",
)

_EXT_ROLES = {
    ".gtl": "top_copper",
    ".gbl": "bottom_copper",
    ".gts": "top_soldermask",
    ".gbs": "bottom_soldermask",
    ".gto": "top_silkscreen",
    ".gbo": "bottom_silkscreen",
    ".gtp": "top_paste",
    ".gbp": "bottom_paste",
    ".gko": "board_outline",
    ".gm1": "mechanical",
    ".drl": "drill",
}


def classify_layer(name: str) -> str:
    """Map a fabrication file name to a role. Unknown files are ``other``."""
    lower = name.lower()
    for ext, role in _EXT_ROLES.items():
        if lower.endswith(ext):
            return role
    return "other"


def check_layers(names: list[str], has_holes: bool = True) -> dict:
    """Inventory of fabrication files and required-layer completeness.

    A drill file is only required when the package actually has holes: a
    pure-SMD board legitimately exports no Excellon file.
    """
    mapped = [{"file": name, "role": classify_layer(name)} for name in sorted(names)]
    present = {item["role"] for item in mapped}
    required_roles = [role for role in _REQUIRED_ROLES if role != "drill" or has_holes]
    required_missing = [role for role in required_roles if role not in present]
    optional_missing = [role for role in _OPTIONAL_ROLES if role not in present]
    return {
        "files": len(mapped),
        "mapped": mapped,
        "present_roles": sorted(present),
        "required_roles": required_roles,
        "has_holes": has_holes,
        "required_missing": required_missing,
        "optional_missing": optional_missing,
        "ok": not required_missing,
    }


def layer_differences(inventory: dict) -> list[dict]:
    return [
        {
            "type": "missing_layer",
            "layer_role": role,
            "detail": f"required fabrication layer '{role}' is absent from the package",
        }
        for role in inventory["required_missing"]
    ]


def _norm(angle: float) -> float:
    value = angle % 360.0
    return 0.0 if value >= 359.9999 else value


def _delta(angle: float, reference: float) -> float:
    value = (angle - reference) % 360.0
    return value - 360.0 if value >= 180.0 else value


def check_rotation_basis(
    cpl_rows,
    truth,
    tolerance_deg: float = 0.01,
) -> dict:
    """Derive the global rotation basis offset between CPL and project angles.

    The median of ``cpl_rotation - component_angle`` across matched parts is
    the basis offset (robust to isolated outliers). Zero offset with no
    outliers means the two sources agree; a non-zero offset means the CPL uses
    a different zero-angle convention and must be confirmed before placement.
    """
    cpl_by_designator = {row.designator: row.rotation for row in cpl_rows}
    pairs: list[dict] = []
    for uuid, designator in sorted(truth.component_map.items(), key=lambda item: item[1]):
        if designator not in cpl_by_designator:
            continue
        project_angle = float(truth.component_angles.get(uuid, 0.0))
        cpl_angle = float(cpl_by_designator[designator])
        pairs.append(
            {
                "designator": designator,
                "cpl_rotation": round(cpl_angle, 4),
                "project_angle": round(project_angle, 4),
                "raw_delta": round(_norm(cpl_angle - project_angle), 4),
            }
        )
    if not pairs:
        return {
            "matched_parts": 0,
            "offset_deg": 0.0,
            "outliers": [],
            "parts": [],
            "ok": False,
            "detail": "no CPL/project part pairs matched for rotation comparison",
        }
    deltas = sorted(item["raw_delta"] for item in pairs)
    median = deltas[len(deltas) // 2]
    offset = round(_delta(median, 0.0), 4)
    if abs(offset) <= 0.05:
        offset = 0.0
    outliers: list[dict] = []
    for item in pairs:
        residual = _delta(item["cpl_rotation"] - item["project_angle"], offset)
        if abs(residual) > tolerance_deg:
            outliers.append(
                {
                    "designator": item["designator"],
                    "cpl_rotation": item["cpl_rotation"],
                    "project_angle": item["project_angle"],
                    "residual_deg": round(residual, 4),
                }
            )
    return {
        "matched_parts": len(pairs),
        "offset_deg": offset,
        "basis_consistent": offset == 0.0,
        "outliers": outliers,
        "parts": pairs,
        "ok": offset == 0.0 and not outliers,
    }


def rotation_differences(basis: dict) -> list[dict]:
    differences: list[dict] = []
    if not basis["matched_parts"]:
        differences.append(
            {"type": "rotation_unverifiable", "detail": basis["detail"]}
        )
        return differences
    if basis["basis_consistent"] is False:
        differences.append(
            {
                "type": "rotation_basis_offset",
                "offset_deg": basis["offset_deg"],
                "detail": (
                    f"CPL rotation is offset by {basis['offset_deg']} deg from the "
                    ".eprj3 COMPONENT angle; confirm the pick-and-place zero-angle convention"
                ),
            }
        )
    for outlier in basis["outliers"]:
        differences.append(
            {
                "type": "rotation_mismatch",
                "designator": outlier["designator"],
                "cpl_rotation": outlier["cpl_rotation"],
                "project_angle": outlier["project_angle"],
                "residual_deg": outlier["residual_deg"],
                "detail": (
                    f"{outlier['designator']}: CPL rotation {outlier['cpl_rotation']} vs "
                    f"project angle {outlier['project_angle']} "
                    f"(residual {outlier['residual_deg']} deg after basis offset)"
                ),
            }
        )
    return differences


def check_drill_alignment(
    holes: list[Hole],
    flashes: list[tuple[float, float, str]],
    base_margin_mm: float = 1.0,
) -> dict:
    """Every plated hole must sit on or near a pad flash.

    A plated hole without a pad ring cannot be manufactured as a via/PTH; the
    test requires *every* point of the hole (centre, plus both ends of a G85
    slot) to have a pad flash within ``max(1.2, diameter + 0.6)`` mm. The
    recorded ``nearest_flash_mm`` is the worst endpoint distance, so a slot
    that leaves its pad is caught. NPTH holes are mechanical and not checked.
    """
    records: list[dict] = []
    for hole in holes:
        if not hole.plated:
            continue
        points = [(hole.x, hole.y)]
        if hole.slot_end:
            points.append(hole.slot_end)
        endpoint_distances: list[float] = []
        for px, py in points:
            point_nearest = None
            for fx, fy, _role in flashes:
                distance = math.hypot(px - fx, py - fy)
                if point_nearest is None or distance < point_nearest:
                    point_nearest = distance
            endpoint_distances.append(point_nearest)
        limit = max(1.2, hole.diameter + 0.6)
        if not flashes or any(distance is None for distance in endpoint_distances):
            nearest: float | None = None
            ok = False
        else:
            nearest = max(endpoint_distances)
            ok = nearest <= limit
        records.append(
            {
                "x": hole.x,
                "y": hole.y,
                "diameter": hole.diameter,
                "kind": hole.kind,
                "slot_end": list(hole.slot_end) if hole.slot_end else None,
                "nearest_flash_mm": None if nearest is None else round(nearest, 4),
                "limit_mm": limit,
                "ok": ok,
            }
        )
    off_pad = [record for record in records if not record["ok"]]
    aligned = [record for record in records if record["ok"]]
    return {
        "plated_holes_checked": len(records),
        "aligned": len(aligned),
        "off_pad": len(off_pad),
        "max_nearest_flash_mm": (
            max((r["nearest_flash_mm"] for r in aligned if r["nearest_flash_mm"] is not None), default=None)
        ),
        "holes": records,
        "off_pad_holes": off_pad,
        "applicable": bool(records),
        "ok": (not records) or not off_pad,
    }


def drill_differences(alignment: dict) -> list[dict]:
    return [
        {
            "type": "drill_off_pad",
            "detail": (
                f"plated {record['kind']} hole at ({record['x']:.3f}, {record['y']:.3f}) "
                f"has nearest pad flash at {record['nearest_flash_mm']} mm "
                f"(limit {record['limit_mm']} mm)"
            ),
            "x": record["x"],
            "y": record["y"],
            "nearest_flash_mm": record["nearest_flash_mm"],
        }
        for record in alignment["off_pad_holes"]
    ]
