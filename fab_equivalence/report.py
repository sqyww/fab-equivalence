"""Assemble a reproducible production-package consistency report."""

from __future__ import annotations

from pathlib import Path
import hashlib
import json
import zipfile

from .assembly import compare_designators, parse_bom, parse_cpl
from .excellon import parse_drill_archive
from .gerber import parse_gerber_bytes, probe_gerber
from .package_checks import (
    check_drill_alignment,
    check_layers,
    check_rotation_basis,
    classify_layer,
    drill_differences,
    layer_differences,
    rotation_differences,
)
from .project import map_designators, parse_eprj3


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def probe_package(
    gerber_zip: str | Path,
    pnp: str | Path,
    bom: str | Path,
    project: str | Path,
) -> dict:
    gerber_path = Path(gerber_zip)
    pnp_path = Path(pnp)
    bom_path = Path(bom)
    project_path = Path(project)

    gerber = probe_gerber(gerber_path)
    drills = parse_drill_archive(gerber_path)
    cpl_rows = parse_cpl(pnp_path)
    bom_rows = parse_bom(bom_path)
    consistency = compare_designators(cpl_rows, bom_rows)
    truth = map_designators(parse_eprj3(project_path), cpl_rows)

    differences: list[dict] = list(consistency.differences)

    with zipfile.ZipFile(gerber_path) as archive:
        zip_names = archive.namelist()
        copper_flashes: list[tuple[float, float, str]] = []
        for name in sorted(zip_names):
            role = classify_layer(name)
            if role in ("top_copper", "bottom_copper"):
                layer = parse_gerber_bytes(archive.read(name), source=name)
                copper_flashes.extend((f.x, f.y, role) for f in layer.flashes)

    holes = [hole for drill in drills for hole in drill.holes]
    inventory = check_layers(zip_names, has_holes=bool(holes))
    differences.extend(layer_differences(inventory))

    rotation_basis = check_rotation_basis(cpl_rows, truth)
    differences.extend(rotation_differences(rotation_basis))

    drill_alignment = check_drill_alignment(holes, copper_flashes)
    differences.extend(drill_differences(drill_alignment))

    # Cross-source checks that do not require geometry reconstruction yet.
    component_count_ok = len(truth.components) == len(cpl_rows)
    if not component_count_ok:
        differences.append(
            {
                "type": "component_count_mismatch",
                "detail": f"eprj3={len(truth.components)}, cpl={len(cpl_rows)}",
            }
        )

    unmapped = sorted({p.component_uuid for p in truth.pins if not p.designator})
    if unmapped:
        differences.append(
            {"type": "unmapped_component", "detail": f"{len(unmapped)} component(s) have no designator"}
        )

    if not truth.pins:
        differences.append(
            {"type": "no_pin_records", "detail": "no PAD_NET records in the project"}
        )

    drill_summary = {
        "files": [d.to_dict() for d in drills],
        "total_holes": sum(len(d.holes) for d in drills),
        "plated_holes": sum(len(d.holes) for d in drills if d.plated),
        "non_plated_holes": sum(len(d.holes) for d in drills if not d.plated),
        "slots": sum(1 for d in drills for h in d.holes if h.kind == "slot"),
    }

    truth_summary = {
        "component_count": len(truth.components),
        "designator_count": len(truth.component_map),
        "pin_count": len(truth.pins),
        "connected_pin_count": len(truth.connected_pins),
        "no_connect_pin_count": len(truth.no_connect_pins),
        "net_count": len(truth.nets),
        "nets": truth.nets,
        "same_net_pair_count": len(truth.same_net_pairs),
    }

    ok = not differences and gerber["summary"]["pad_recognition_feasible"]
    return {
        "inputs": {
            "gerber": {"path": gerber_path.name, "sha256": _sha256(gerber_path)},
            "pnp": {"path": pnp_path.name, "sha256": _sha256(pnp_path)},
            "bom": {"path": bom_path.name, "sha256": _sha256(bom_path)},
            "project": {"path": project_path.name, "sha256": _sha256(project_path)},
        },
        "gerber": gerber["summary"],
        "gerber_layers": [
            {k: layer[k] for k in ("source", "counts", "warnings")}
            for layer in gerber["layers"]
        ],
        "drills": drill_summary,
        "assembly": consistency.to_dict(),
        "layer_inventory": inventory,
        "rotation_basis": rotation_basis,
        "drill_alignment": drill_alignment,
        "truth": truth_summary,
        "pin_net_table": [p.to_dict() for p in truth.pins],
        "summary": {
            "ok": ok,
            "difference_count": len(differences),
            "layers_ok": inventory["ok"],
            "rotation_basis_ok": rotation_basis["ok"],
            "drill_alignment_ok": drill_alignment["ok"],
            "gerber_pad_recognition_feasible": gerber["summary"]["pad_recognition_feasible"],
            "connectivity_fixture_ready": gerber["summary"]["connectivity_fixture_ready"],
        },
        "differences": differences,
        "warnings": truth.warnings,
    }


def dumps_report(report: dict) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
