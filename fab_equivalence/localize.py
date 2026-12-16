"""Root-cause grouping and deterministic local layout views for differences.

The verdict itself stays purely geometric. This module only *localises* an
already-computed difference list: it groups differences that share one expected
net or one observed copper island, then renders a cropped, labelled SVG of the
same raster the verdict used. No model, no imaging stack, no wall clock: the
same inputs produce byte-identical views that can be checksummed and reviewed.

The SVG is a localisation aid, not evidence of the verdict. The verdict comes
from ``rebuild.check_equivalence`` and is not recomputed here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
from pathlib import Path
from xml.sax.saxutils import escape
import zipfile

from .excellon import Hole, parse_drill_archive
from .geometry import LabeledLayer, label_components, rasterize_package
from .gerber import GerberLayer, _is_copper_layer, parse_gerber_bytes

_PALETTE = (
    "#c0392b",
    "#2471a3",
    "#1e8449",
    "#7d3c98",
    "#ca6f1e",
    "#117a65",
    "#566573",
    "#a93226",
)
_INK = "#111827"
_GRID = "#e5e9f0"
_BG = "#ffffff"
_PLATED = "#0284c7"
_NON_PLATED = "#9ca3af"
_HIGHLIGHT = "#dc2626"

_SUGGESTIONS = {
    "open_circuit": (
        "期望同网的引脚在生产包中落在不同铜岛：核对该网络的走线与铺铜是否未导出、"
        "是否复铺铜，或是否交了上一版 Gerber。"
    ),
    "short_circuit": (
        "生产包把不该同网的引脚连到同一铜岛：核对桥接铜、残留铺铜、层错位或钻孔错。"
    ),
    "floating_pin": "引脚中心无铜：核对漏件、漏焊盘、位号坐标与工程↔Gerber 基准。",
    "unsupported_pad_geometry": (
        "焊盘 flash 使用光栅器无法重建的 aperture 形状，属工具能力边界；"
        "该脚需人工核对，已单列告警，不计入检出率评价。"
    ),
    "pin_missing_from_package": "网表有而生产包无此引脚：核对位号表与生产包版本。",
    "pin_missing_from_netlist": "生产包有而网表无此引脚：核对网表版本与位号映射。",
}


def _fmt(value: float) -> str:
    """Fixed-width numeric formatting keeps SVG bytes deterministic."""
    return f"{value:.4f}".rstrip("0").rstrip(".")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _layer_role(name: str) -> str:
    lower = name.lower()
    if lower.endswith((".gtl", ".cmp", ".gtp")):
        return "top"
    if lower.endswith((".gbl", ".sol", ".gbp")):
        return "bottom"
    return "inner"


class _Groups:
    """Minimal union-find over pin keys, used to recover expected net groups."""

    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, node: str) -> str:
        self.parent.setdefault(node, node)
        root = node
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[node] != node:
            nxt = self.parent[node]
            self.parent[node] = root
            node = nxt
        return root

    def union(self, left: str, right: str) -> None:
        a, b = self.find(left), self.find(right)
        if a != b:
            self.parent[b] = a


@dataclass
class DifferenceCluster:
    key: str
    kind: str
    group: str
    difference_indices: list[int] = field(default_factory=list)
    pins: list[dict] = field(default_factory=list)
    suggestion: str = ""
    view: dict = field(default_factory=dict)

    @property
    def pin_count(self) -> int:
        return len(self.pins)

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "kind": self.kind,
            "group": self.group,
            "difference_indices": list(self.difference_indices),
            "difference_count": len(self.difference_indices),
            "pin_count": self.pin_count,
            "pins": [dict(pin) for pin in self.pins],
            "suggestion": self.suggestion,
            "view": dict(self.view),
        }


def _pins_of(diff: dict) -> list[dict]:
    return list(diff.get("pins") or [])


def _pin_keys(diff: dict) -> list[str]:
    return [str(pin.get("pin", "")) for pin in _pins_of(diff)]


def cluster_differences(
    differences: list[dict],
    partitions: dict[str, str] | None = None,
) -> tuple[list[DifferenceCluster], dict[int, int]]:
    """Group differences by their geometric root cause.

    Expected nets are recovered without net names: all ``open_circuit`` pairs
    are unioned into connected groups of pins. Observed shorts are grouped by
    the copper partition recorded in the rebuild report. Single-pin difference
    types get one cluster each so their local view stays local.
    """
    partitions = partitions or {}
    open_groups = _Groups()
    for index, diff in enumerate(differences):
        if diff.get("type") != "open_circuit":
            continue
        keys = _pin_keys(diff)
        for key in keys[1:]:
            open_groups.union(keys[0], key)

    buckets: dict[tuple[str, str], list[int]] = {}
    for index, diff in enumerate(differences):
        kind = str(diff.get("type", "unknown"))
        keys = _pin_keys(diff)
        if kind == "open_circuit" and keys:
            group = open_groups.find(keys[0])
        elif kind == "short_circuit":
            found = [partitions[key] for key in keys if key in partitions]
            group = min(found) if found else (min(keys) if keys else "unknown")
        else:
            group = keys[0] if keys else "unknown"
        buckets.setdefault((kind, group), []).append(index)

    clusters: list[DifferenceCluster] = []
    assignment: dict[int, int] = {}
    for order, ((kind, group), indices) in enumerate(
        sorted(buckets.items(), key=lambda item: (item[0][0], item[0][1]))
    ):
        seen: dict[str, dict] = {}
        for index in indices:
            for pin in _pins_of(differences[index]):
                key = str(pin.get("pin", ""))
                seen.setdefault(key, dict(pin))
        pins = [seen[key] for key in sorted(seen)]
        cluster = DifferenceCluster(
            key=f"C{order:03d}",
            kind=kind,
            group=group,
            difference_indices=sorted(indices),
            pins=pins,
            suggestion=_SUGGESTIONS.get(kind, "核对生产包与工程源文件。"),
        )
        clusters.append(cluster)
        for index in indices:
            assignment[index] = order
    return clusters, assignment


def _bbox(pins: list[dict], radius_mm: float, fallback: tuple[float, float, float, float]) -> list[float]:
    xs = [float(p["x"]) for p in pins if p.get("x") is not None]
    ys = [float(p["y"]) for p in pins if p.get("y") is not None]
    if not xs or not ys:
        return list(fallback)
    return [min(xs) - radius_mm, min(ys) - radius_mm, max(xs) + radius_mm, max(ys) + radius_mm]


@dataclass
class _Window:
    i0: int
    i1: int
    j0: int
    j1: int
    step: int
    cols: int
    rows: int
    cell_px: float
    bbox_mm: list[float]


def _window(pins: list[dict], labeled: list[LabeledLayer], radius_mm: float, max_cells: int) -> _Window:
    raster = labeled[0].raster
    board = (
        raster.x0,
        raster.y0,
        raster.x0 + (raster.width - 1) * raster.pitch,
        raster.y0 + (raster.height - 1) * raster.pitch,
    )
    x0, y0, x1, y1 = _bbox(pins, radius_mm, board)
    i0 = max(0, min(raster.width - 1, int(math.floor((x0 - raster.x0) / raster.pitch))))
    i1 = max(0, min(raster.width - 1, int(math.ceil((x1 - raster.x0) / raster.pitch))))
    j0 = max(0, min(raster.height - 1, int(math.floor((y0 - raster.y0) / raster.pitch))))
    j1 = max(0, min(raster.height - 1, int(math.ceil((y1 - raster.y0) / raster.pitch))))
    i1, j1 = max(i1, i0), max(j1, j0)
    step = max(1, math.ceil(max(i1 - i0 + 1, j1 - j0 + 1) / max_cells))
    cols = len(range(i0, i1 + 1, step))
    rows = len(range(j0, j1 + 1, step))
    cell_px = max(2.0, min(10.0, 560.0 / max(cols, 1)))
    return _Window(
        i0=i0,
        i1=i1,
        j0=j0,
        j1=j1,
        step=step,
        cols=cols,
        rows=rows,
        cell_px=cell_px,
        bbox_mm=[
            raster.x0 + i0 * raster.pitch,
            raster.y0 + j0 * raster.pitch,
            raster.x0 + i1 * raster.pitch,
            raster.y0 + j1 * raster.pitch,
        ],
    )


def _block_label(layer: LabeledLayer, i: int, j: int, win: _Window) -> int:
    """Return the first copper label inside a sampled block (never drops copper)."""
    width = layer.raster.width
    for jj in range(j, min(j + win.step, win.j1 + 1)):
        row = jj * width
        for ii in range(i, min(i + win.step, win.i1 + 1)):
            label = layer.labels[row + ii]
            if label:
                return label
    return 0


def _px(win: _Window, i: int, j: int) -> tuple[float, float]:
    """Grid cell to SVG position; the y axis is flipped to match board coordinates."""
    ci = (i - win.i0) // win.step
    cj = (j - win.j0) // win.step
    return ci * win.cell_px, (win.rows - 1 - cj) * win.cell_px


def _render_svg(
    cluster: DifferenceCluster,
    labeled: list[LabeledLayer],
    holes: list[Hole],
    radius_mm: float,
    max_cells: int,
) -> tuple[str, dict]:
    win = _window(cluster.pins, labeled, radius_mm, max_cells)
    raster = labeled[0].raster
    panel_w = win.cols * win.cell_px
    panel_h = win.rows * win.cell_px
    margin = 22.0
    title_h = 46.0
    layer_h = 20.0
    gap = 18.0
    footer_h = 84.0
    width = 2 * margin + panel_w
    height = title_h + len(labeled) * (panel_h + layer_h + gap) + footer_h

    out: list[str] = []
    out.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{_fmt(width)}" '
        f'height="{_fmt(height)}" viewBox="0 0 {_fmt(width)} {_fmt(height)}">'
    )
    out.append(f'<rect width="{_fmt(width)}" height="{_fmt(height)}" fill="{_BG}"/>')
    title = f"{cluster.key} {cluster.kind} | {cluster.group} | {len(cluster.difference_indices)} difference(s)"
    out.append(
        f'<text x="{_fmt(margin)}" y="20" font-family="monospace" font-size="13" '
        f'fill="{_INK}">{escape(title)}</text>'
    )
    out.append(
        f'<text x="{_fmt(margin)}" y="37" font-family="monospace" font-size="9" '
        f'fill="#4b5563">{escape(cluster.suggestion)}</text>'
    )

    copper_pixels = 0
    components: set[tuple[int, int]] = set()
    for layer_index, layer in enumerate(labeled):
        top = title_h + layer_index * (panel_h + layer_h + gap)
        out.append(
            f'<text x="{_fmt(margin)}" y="{_fmt(top + 12)}" font-family="monospace" '
            f'font-size="11" fill="{_INK}">{escape(layer.source)} '
            f'[{_layer_role(layer.source)}]</text>'
        )
        panel_top = top + layer_h
        out.append(
            f'<rect x="{_fmt(margin)}" y="{_fmt(panel_top)}" width="{_fmt(panel_w)}" '
            f'height="{_fmt(panel_h)}" fill="{_BG}" stroke="{_GRID}" stroke-width="1"/>'
        )
        # Copper runs: merge consecutive sampled blocks with the same label.
        sample_i = list(range(win.i0, win.i1 + 1, win.step))
        for j in range(win.j0, win.j1 + 1, win.step):
            run_label = 0
            run_start = 0
            for k, i in enumerate(sample_i + [None]):
                label = 0 if i is None else _block_label(layer, i, j, win)
                if label != run_label:
                    if run_label:
                        x, y = _px(win, sample_i[run_start], j)
                        count = k - run_start
                        out.append(
                            f'<rect x="{_fmt(margin + x)}" y="{_fmt(panel_top + y)}" '
                            f'width="{_fmt(count * win.cell_px)}" height="{_fmt(win.cell_px)}" '
                            f'fill="{_PALETTE[(run_label - 1) % len(_PALETTE)]}" opacity="0.82"/>'
                        )
                        copper_pixels += count
                        components.add((layer_index, run_label))
                    run_label = label
                    run_start = k
        # Drill holes inside the window.
        for hole in holes:
            points = [(hole.x, hole.y)]
            if hole.slot_end:
                points.append(hole.slot_end)
            if not any(
                win.bbox_mm[0] - 1 <= x <= win.bbox_mm[2] + 1
                and win.bbox_mm[1] - 1 <= y <= win.bbox_mm[3] + 1
                for x, y in points
            ):
                continue
            colour = _PLATED if hole.plated else _NON_PLATED
            sx, sy = _px(win, raster.ij(hole.x, hole.y)[0], raster.ij(hole.x, hole.y)[1])
            cx, cy = margin + sx + win.cell_px / 2, panel_top + sy + win.cell_px / 2
            if hole.slot_end:
                ei, ej = raster.ij(*hole.slot_end)
                ex, ey = _px(win, ei, ej)
                out.append(
                    f'<line x1="{_fmt(cx)}" y1="{_fmt(cy)}" '
                    f'x2="{_fmt(margin + ex + win.cell_px / 2)}" '
                    f'y2="{_fmt(panel_top + ey + win.cell_px / 2)}" '
                    f'stroke="{colour}" stroke-width="2" opacity="0.9"/>'
                )
            else:
                out.append(
                    f'<circle cx="{_fmt(cx)}" cy="{_fmt(cy)}" r="2.5" '
                    f'fill="none" stroke="{colour}" stroke-width="1.5"/>'
                )
        # Pin markers, drawn only on the copper layer the pin belongs to.
        role = _layer_role(layer.source)
        for pin in cluster.pins:
            if pin.get("x") is None or pin.get("y") is None:
                continue
            if str(pin.get("layer") or "top").lower() != role:
                continue
            i, j = raster.ij(float(pin["x"]), float(pin["y"]))
            if not (win.i0 <= i <= win.i1 and win.j0 <= j <= win.j1):
                continue
            x, y = _px(win, i, j)
            cx, cy = margin + x + win.cell_px / 2, panel_top + y + win.cell_px / 2
            out.append(
                f'<circle cx="{_fmt(cx)}" cy="{_fmt(cy)}" r="4" fill="{_BG}" '
                f'stroke="{_HIGHLIGHT}" stroke-width="1.5"/>'
            )
            out.append(
                f'<line x1="{_fmt(cx - 7)}" y1="{_fmt(cy)}" x2="{_fmt(cx + 7)}" '
                f'y2="{_fmt(cy)}" stroke="{_HIGHLIGHT}" stroke-width="1"/>'
            )
            out.append(
                f'<line x1="{_fmt(cx)}" y1="{_fmt(cy - 7)}" x2="{_fmt(cx)}" '
                f'y2="{_fmt(cy + 7)}" stroke="{_HIGHLIGHT}" stroke-width="1"/>'
            )
            out.append(
                f'<text x="{_fmt(cx + 8)}" y="{_fmt(cy - 5)}" font-family="monospace" '
                f'font-size="9" fill="{_INK}">{escape(str(pin.get("pin", "")))}</text>'
            )
        out.append(
            f'<text x="{_fmt(margin)}" y="{_fmt(panel_top + panel_h + 12)}" '
            f'font-family="monospace" font-size="9" fill="#6b7280">'
            f'x {_fmt(win.bbox_mm[0])}..{_fmt(win.bbox_mm[2])} mm, '
            f'y {_fmt(win.bbox_mm[1])}..{_fmt(win.bbox_mm[3])} mm</text>'
        )

    legend_y = height - footer_h + 18
    scale_px = 1.0 / (raster.pitch * win.step) * win.cell_px
    out.append(
        f'<line x1="{_fmt(margin)}" y1="{_fmt(legend_y)}" '
        f'x2="{_fmt(margin + scale_px)}" y2="{_fmt(legend_y)}" '
        f'stroke="{_INK}" stroke-width="2"/>'
    )
    out.append(
        f'<text x="{_fmt(margin + scale_px + 6)}" y="{_fmt(legend_y + 3)}" '
        f'font-family="monospace" font-size="9" fill="{_INK}">1 mm</text>'
    )
    out.append(
        f'<text x="{_fmt(margin)}" y="{_fmt(legend_y + 22)}" font-family="monospace" '
        f'font-size="9" fill="#4b5563">colours = copper islands (label mod {len(_PALETTE)}); '
        f'red cross = pin on its own layer; blue = plated, grey = non-plated</text>'
    )
    out.append(
        f'<text x="{_fmt(margin)}" y="{_fmt(legend_y + 36)}" font-family="monospace" '
        f'font-size="9" fill="#4b5563">pitch {_fmt(raster.pitch)} mm, '
        f'sample step {win.step}, radius {_fmt(radius_mm)} mm</text>'
    )
    out.append(
        f'<text x="{_fmt(margin)}" y="{_fmt(legend_y + 50)}" font-family="monospace" '
        f'font-size="9" fill="#4b5563">{escape(cluster.key)} / {escape(cluster.kind)} / '
        f'{len(cluster.pins)} pin(s) / {len(components)} island(s) in view</text>'
    )
    out.append("</svg>")
    meta = {
        "bbox_mm": [round(v, 6) for v in win.bbox_mm],
        "layers": [layer.source for layer in labeled],
        "copper_blocks": copper_pixels,
        "islands_in_view": len(components),
        "pitch_mm": raster.pitch,
        "sample_step": win.step,
        "radius_mm": radius_mm,
        "grid_cells": [win.cols, win.rows],
    }
    return "\n".join(out) + "\n", meta


def _read_inputs(path: Path) -> tuple[list[GerberLayer], list[Hole], list[str]]:
    layers: list[GerberLayer] = []
    with zipfile.ZipFile(path) as archive:
        for name in sorted(archive.namelist()):
            if _is_copper_layer(name):
                layers.append(parse_gerber_bytes(archive.read(name), source=name))
    drills = parse_drill_archive(path)
    holes = [hole for drill in drills for hole in drill.holes]
    warnings = [f"{d.source}: {w}" for d in drills for w in d.warnings]
    return layers, holes, warnings


def _safe_name(cluster: DifferenceCluster) -> str:
    group = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in cluster.group)
    return f"{cluster.key}-{cluster.kind}-{group[:40]}.svg"


def build_localization(
    gerber_zip: str | Path,
    report: dict,
    out_dir: str | Path,
    pitch: float = 0.05,
    radius_mm: float = 1.5,
    max_cells: int = 320,
    max_clusters: int | None = None,
    report_name: str | None = None,
) -> dict:
    """Group differences and write one deterministic SVG per cluster."""
    zip_path = Path(gerber_zip)
    root = Path(out_dir)
    root.mkdir(parents=True, exist_ok=True)
    differences = list(report.get("differences") or [])
    clusters, assignment = cluster_differences(
        differences, report.get("rebuild", {}).get("partitions")
    )
    selected = clusters if max_clusters is None else clusters[:max_clusters]

    layers, holes, warnings = _read_inputs(zip_path)
    rasters, raster_warnings = rasterize_package(layers, holes, pitch=pitch)
    labeled = [label_components(raster) for raster in rasters]
    if not labeled:
        raise ValueError("no copper layers found in the fabrication package")

    views: list[dict] = []
    for cluster in selected:
        svg, meta = _render_svg(cluster, labeled, holes, radius_mm, max_cells)
        name = _safe_name(cluster)
        data = svg.encode("utf-8")
        (root / name).write_bytes(data)
        meta.update({"file": name, "sha256": _sha256(data), "bytes": len(data)})
        cluster.view = meta
        views.append(
            {
                "cluster": cluster.key,
                "kind": cluster.kind,
                "group": cluster.group,
                "difference_count": len(cluster.difference_indices),
                "pin_count": cluster.pin_count,
                "pins": [str(pin.get("pin", "")) for pin in cluster.pins if pin.get("pin")],
                "suggestion": cluster.suggestion,
                **meta,
            }
        )

    report_path = {
        "path": str(report.get("inputs", {}).get("gerber", {}).get("path", "")),
        "sha256": str(report.get("inputs", {}).get("gerber", {}).get("sha256", "")),
    }
    return {
        "inputs": {
            "gerber": {"path": zip_path.name, "sha256": _sha256(zip_path.read_bytes())},
            "report_gerber": report_path,
            "report_file": report_name or "",
        },
        "method": {
            "description": (
                "Differences are grouped by recovered expected net, observed copper "
                "partition, or single pin. Views are cropped from the same raster "
                "used by the equivalence verdict; copper islands are coloured by label."
            ),
            "pitch_mm": pitch,
            "radius_mm": radius_mm,
            "max_cells": max_cells,
            "max_clusters": max_clusters,
            "svg_is_vector_raster_of_copper_grid": True,
        },
        "summary": {
            "difference_count": len(differences),
            "cluster_count": len(clusters),
            "views_written": len(selected),
            "truncated": len(selected) < len(clusters),
            "equivalent": bool(report.get("summary", {}).get("equivalent")),
        },
        "clusters": views,
        "assignment": {str(k): v for k, v in sorted(assignment.items())},
        "warnings": warnings + raster_warnings,
    }


def annotate_report(report: dict, localization: dict, view_prefix: str = "") -> dict:
    """Attach cluster ids and view paths to the equivalence report in place."""
    assignment = {int(k): v for k, v in localization["assignment"].items()}
    clusters = localization["clusters"]
    for index, diff in enumerate(report.get("differences") or []):
        cluster_index = assignment.get(index)
        if cluster_index is None or cluster_index >= len(clusters):
            continue
        cluster = clusters[cluster_index]
        diff["cluster"] = cluster["cluster"]
        diff["local_view"] = view_prefix + cluster["file"]
    report["localization"] = {
        "difference_count": localization["summary"]["difference_count"],
        "cluster_count": localization["summary"]["cluster_count"],
        "views_written": localization["summary"]["views_written"],
        "truncated": localization["summary"]["truncated"],
        "radius_mm": localization["method"]["radius_mm"],
        "clusters": [
            {
                "key": c["cluster"],
                "kind": c["kind"],
                "group": c["group"],
                "difference_count": c["difference_count"],
                "pin_count": c["pin_count"],
                "suggestion": c["suggestion"],
                "file": view_prefix + c["file"],
                "sha256": c["sha256"],
                "bbox_mm": c["bbox_mm"],
                "islands_in_view": c["islands_in_view"],
            }
            for c in clusters
        ],
    }
    return report


def dumps_report(report: dict) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
