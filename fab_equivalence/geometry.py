"""Deterministic copper rasterisation and connectivity reconstruction.

This module converts parsed RS-274X geometry into a shared integer grid, marks
connected copper components with flood fill, and joins layers through plated
holes only. It deliberately uses nothing outside the Python standard library:
the equivalence decision must be reproducible on any machine with Python 3.10+
and must not depend on a numerical or imaging stack.

Scope and known limits are documented in ``docs/ARCHITECTURE.md``. In
particular this is a *pixel* approximation of copper geometry: pitch is chosen
from the smallest feature of interest, and apertures smaller than one pixel
are clamped to one pixel. It answers "are these two pads on the same copper
island?", not "is this trace exactly 0.2 mm wide?".
"""

from __future__ import annotations

from array import array
from collections import deque
from dataclasses import dataclass, field
import math

from .excellon import Hole
from .gerber import Aperture, Draw, Flash, GerberLayer, Point, Region


@dataclass
class CopperRaster:
    """A single copper layer on a grid shared by every layer of the board."""

    source: str
    x0: float
    y0: float
    pitch: float
    width: int
    height: int
    cells: bytearray = field(default_factory=bytearray)

    @property
    def copper_pixels(self) -> int:
        return sum(1 for value in self.cells if value)

    def ij(self, x: float, y: float) -> tuple[int, int]:
        return (
            int(round((x - self.x0) / self.pitch)),
            int(round((y - self.y0) / self.pitch)),
        )

    def _set(self, i: int, j: int, value: int) -> None:
        if 0 <= i < self.width and 0 <= j < self.height:
            self.cells[j * self.width + i] = value

    def stamp_disk(self, x: float, y: float, radius: float, value: int = 1) -> None:
        i0, j0 = self.ij(x, y)
        rp = max(radius / self.pitch, 0.75)
        lo_i = max(0, int(math.floor(i0 - rp - 1)))
        hi_i = min(self.width - 1, int(math.ceil(i0 + rp + 1)))
        lo_j = max(0, int(math.floor(j0 - rp - 1)))
        hi_j = min(self.height - 1, int(math.ceil(j0 + rp + 1)))
        limit = rp * rp + 1e-9
        for j in range(lo_j, hi_j + 1):
            dy = j - j0
            for i in range(lo_i, hi_i + 1):
                dx = i - i0
                if dx * dx + dy * dy <= limit:
                    self._set(i, j, value)

    def stamp_rect(self, x: float, y: float, w: float, h: float, value: int = 1) -> None:
        i0, j0 = self.ij(x, y)
        half_w = max(w / 2 / self.pitch, 0.75)
        half_h = max(h / 2 / self.pitch, 0.75)
        lo_i = max(0, int(math.floor(i0 - half_w)))
        hi_i = min(self.width - 1, int(math.ceil(i0 + half_w)))
        lo_j = max(0, int(math.floor(j0 - half_h)))
        hi_j = min(self.height - 1, int(math.ceil(j0 + half_h)))
        for j in range(lo_j, hi_j + 1):
            for i in range(lo_i, hi_i + 1):
                self._set(i, j, value)

    def stamp_ellipse(self, x: float, y: float, w: float, h: float, value: int = 1) -> None:
        i0, j0 = self.ij(x, y)
        rx = max(w / 2 / self.pitch, 0.75)
        ry = max(h / 2 / self.pitch, 0.75)
        lo_i = max(0, int(math.floor(i0 - rx - 1)))
        hi_i = min(self.width - 1, int(math.ceil(i0 + rx + 1)))
        lo_j = max(0, int(math.floor(j0 - ry - 1)))
        hi_j = min(self.height - 1, int(math.ceil(j0 + ry + 1)))
        for j in range(lo_j, hi_j + 1):
            dy = (j - j0) / ry
            for i in range(lo_i, hi_i + 1):
                dx = (i - i0) / rx
                if dx * dx + dy * dy <= 1.0 + 1e-9:
                    self._set(i, j, value)

    def stamp_polygon(self, points: tuple[Point, ...], value: int = 1) -> None:
        """Scan-line fill with an even/odd rule on pixel centre rows."""
        if len(points) < 3:
            return
        world_ys = [p.y for p in points]
        j_lo = max(0, self.ij(0, min(world_ys))[1] - 1)
        j_hi = min(self.height - 1, self.ij(0, max(world_ys))[1] + 1)
        edges = list(zip(points, points[1:] + points[:1]))
        for j in range(j_lo, j_hi + 1):
            y = self.y0 + j * self.pitch
            crossings: list[float] = []
            for a, b in edges:
                if (a.y <= y < b.y) or (b.y <= y < a.y):
                    t = (y - a.y) / (b.y - a.y)
                    crossings.append(a.x + t * (b.x - a.x))
            crossings.sort()
            for k in range(0, len(crossings) - 1, 2):
                i_lo = max(0, int(math.ceil((crossings[k] - self.x0) / self.pitch)))
                i_hi = min(
                    self.width - 1,
                    int(math.floor((crossings[k + 1] - self.x0) / self.pitch)),
                )
                for i in range(i_lo, i_hi + 1):
                    self._set(i, j, value)

    def stamp_aperture(self, x: float, y: float, aperture: Aperture | None, value: int = 1) -> bool:
        """Stamp an aperture at a point. Returns False for unsupported shapes."""
        if aperture is None:
            return False
        kind = aperture.kind.upper()
        params = aperture.params
        if kind == "C" and len(params) >= 1:
            self.stamp_disk(x, y, params[0] / 2.0, value)
            return True
        if kind in ("R", "RECT", "S") and len(params) >= 2:
            self.stamp_rect(x, y, params[0], params[1], value)
            return True
        if kind == "O" and len(params) >= 2:
            self.stamp_ellipse(x, y, params[0], params[1], value)
            return True
        return False

    def stamp_segment(
        self,
        start: Point,
        end: Point,
        aperture: Aperture | None,
        value: int = 1,
    ) -> bool:
        """Sweep an aperture along a straight segment at half-pitch steps."""
        length = math.hypot(end.x - start.x, end.y - start.y)
        steps = max(1, int(math.ceil(length / (self.pitch * 0.5))))
        ok = True
        for step in range(steps + 1):
            t = step / steps
            ok &= self.stamp_aperture(
                start.x + (end.x - start.x) * t,
                start.y + (end.y - start.y) * t,
                aperture,
                value,
            )
        return ok


@dataclass
class LabeledLayer:
    source: str
    raster: CopperRaster
    labels: array
    component_count: int

    def label_at(self, x: float, y: float) -> int:
        i, j = self.raster.ij(x, y)
        if not (0 <= i < self.raster.width and 0 <= j < self.raster.height):
            return 0
        return self.labels[j * self.raster.width + i]

    def label_near(self, x: float, y: float, radius_px: int = 2) -> int:
        """Return the first copper label in a small neighbourhood of a pin centre."""
        i0, j0 = self.raster.ij(x, y)
        for radius in range(0, radius_px + 1):
            for dj in range(-radius, radius + 1):
                for di in range(-radius, radius + 1):
                    if max(abs(di), abs(dj)) != radius:
                        continue
                    i, j = i0 + di, j0 + dj
                    if 0 <= i < self.raster.width and 0 <= j < self.raster.height:
                        label = self.labels[j * self.raster.width + i]
                        if label:
                            return label
        return 0


class UnionFind:
    def __init__(self) -> None:
        self.parent: dict[tuple[int, int], tuple[int, int]] = {}

    def find(self, node: tuple[int, int]) -> tuple[int, int]:
        self.parent.setdefault(node, node)
        root = node
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[node] != node:
            nxt = self.parent[node]
            self.parent[node] = root
            node = nxt
        return root

    def union(self, left: tuple[int, int], right: tuple[int, int]) -> None:
        a, b = self.find(left), self.find(right)
        if a != b:
            self.parent[b] = a


_SIZED_APERTURES = {"C", "R", "RECT", "S", "O"}


def _layer_objects(layer: GerberLayer) -> list[tuple[int, int, str, object]]:
    """Objects sorted by source line, because Gerber polarity is order-sensitive."""
    objects: list[tuple[int, int, str, object]] = []
    for obj in layer.flashes:
        objects.append((obj.line, 0, "flash", obj))
    for obj in layer.draws:
        objects.append((obj.line, 1, "draw", obj))
    for obj in layer.regions:
        objects.append((obj.line, 2, "region", obj))
    objects.sort(key=lambda item: (item[0], item[1]))
    return objects


def _bounds(
    layers: list[GerberLayer],
    holes: list[Hole],
    margin_mm: float = 1.0,
) -> tuple[float, float, float, float]:
    xs: list[float] = []
    ys: list[float] = []
    for layer in layers:
        for obj in layer.flashes:
            xs.append(obj.x)
            ys.append(obj.y)
            aperture = layer.apertures.get(obj.aperture or -1)
            # Macro apertures carry parameters such as rotation angles; only
            # standard shapes have usable width/height parameters.
            if aperture and aperture.kind.upper() in _SIZED_APERTURES and aperture.params:
                params = aperture.params
                width = params[0] / 2
                height = (params[1] if len(params) > 1 else params[0]) / 2
                xs.extend((obj.x - width, obj.x + width))
                ys.extend((obj.y - height, obj.y + height))
        for obj in layer.draws:
            xs.append(obj.end.x)
            ys.append(obj.end.y)
            if obj.start:
                xs.append(obj.start.x)
                ys.append(obj.start.y)
        for region in layer.regions:
            xs.extend(p.x for p in region.points)
            ys.extend(p.y for p in region.points)
    for hole in holes:
        radius = max(hole.diameter / 2, 0.3)
        xs.extend((hole.x - radius, hole.x + radius))
        ys.extend((hole.y - radius, hole.y + radius))
        if hole.slot_end:
            xs.extend((hole.slot_end[0] - radius, hole.slot_end[0] + radius))
            ys.extend((hole.slot_end[1] - radius, hole.slot_end[1] + radius))
    if not xs or not ys:
        return (0.0, 0.0, 1.0, 1.0)
    return (
        min(xs) - margin_mm,
        min(ys) - margin_mm,
        max(xs) + margin_mm,
        max(ys) + margin_mm,
    )


def rasterize_package(
    layers: list[GerberLayer],
    holes: list[Hole],
    pitch: float = 0.05,
) -> tuple[list[CopperRaster], list[str]]:
    """Rasterise every copper layer onto one shared grid.

    All layers must share the same origin, pitch and dimensions so that a
    plated hole can address the same (i, j) cell on two layers.
    """
    if pitch <= 0:
        raise ValueError("pitch must be positive")
    x_min, y_min, x_max, y_max = _bounds(layers, holes)
    width = max(1, int(math.ceil((x_max - x_min) / pitch)) + 1)
    height = max(1, int(math.ceil((y_max - y_min) / pitch)) + 1)
    warnings: list[str] = []

    rasters = [
        CopperRaster(
            source=layer.source,
            x0=x_min,
            y0=y_min,
            pitch=pitch,
            width=width,
            height=height,
            cells=bytearray(width * height),
        )
        for layer in layers
    ]

    for layer, raster in zip(layers, rasters):
        for line_no, _, kind, obj in _layer_objects(layer):
            value = 0 if getattr(obj, "polarity", "D") == "C" else 1
            if kind == "flash":
                flash: Flash = obj  # type: ignore[assignment]
                aperture = layer.apertures.get(flash.aperture or -1)
                if not raster.stamp_aperture(flash.x, flash.y, aperture, value):
                    warnings.append(
                        f"{layer.source}:{line_no}: unsupported aperture "
                        f"D{flash.aperture} ({aperture.kind if aperture else 'undefined'})"
                    )
            elif kind == "draw":
                draw: Draw = obj  # type: ignore[assignment]
                if draw.start is None:
                    warnings.append(f"{layer.source}:{line_no}: draw without a D02 start")
                    continue
                aperture = layer.apertures.get(draw.aperture or -1)
                if not raster.stamp_segment(draw.start, draw.end, aperture, value):
                    warnings.append(
                        f"{layer.source}:{line_no}: unsupported aperture "
                        f"D{draw.aperture} ({aperture.kind if aperture else 'undefined'})"
                    )
                if draw.interpolation in (2, 3):
                    warnings.append(
                        f"{layer.source}:{line_no}: arc approximated by its chord endpoints"
                    )
            else:
                region: Region = obj  # type: ignore[assignment]
                raster.stamp_polygon(region.points, value)
    return rasters, warnings


def label_components(raster: CopperRaster) -> LabeledLayer:
    """8-connected copper islands; label 0 means no copper."""
    width, height = raster.width, raster.height
    labels = array("i", [0]) * (width * height)
    component_count = 0
    neighbours = [
        (di, dj)
        for dj in (-1, 0, 1)
        for di in (-1, 0, 1)
        if (di, dj) != (0, 0)
    ]
    for index in range(width * height):
        if not raster.cells[index] or labels[index]:
            continue
        component_count += 1
        labels[index] = component_count
        queue: deque[int] = deque([index])
        while queue:
            current = queue.popleft()
            j, i = divmod(current, width)
            for di, dj in neighbours:
                ni, nj = i + di, j + dj
                if not (0 <= ni < width and 0 <= nj < height):
                    continue
                nxt = nj * width + ni
                if raster.cells[nxt] and not labels[nxt]:
                    labels[nxt] = component_count
                    queue.append(nxt)
    return LabeledLayer(
        source=raster.source,
        raster=raster,
        labels=labels,
        component_count=component_count,
    )


def _hole_pixels(hole: Hole, x0: float, y0: float, pitch: float) -> list[tuple[int, int]]:
    """Grid cells covered by a plated hole (round or G85 slot)."""
    radius = max(hole.diameter / 2.0, pitch)
    centres: list[tuple[float, float]] = [(hole.x, hole.y)]
    if hole.slot_end:
        ex, ey = hole.slot_end
        length = math.hypot(ex - hole.x, ey - hole.y)
        steps = max(1, int(math.ceil(length / (pitch * 0.5))))
        for step in range(1, steps + 1):
            t = step / steps
            centres.append((hole.x + (ex - hole.x) * t, hole.y + (ey - hole.y) * t))
    rp = max(radius / pitch, 0.75)
    covered: set[tuple[int, int]] = set()
    for cx, cy in centres:
        i0 = int(round((cx - x0) / pitch))
        j0 = int(round((cy - y0) / pitch))
        reach = int(math.ceil(rp + 1))
        for dj in range(-reach, reach + 1):
            for di in range(-reach, reach + 1):
                if di * di + dj * dj <= rp * rp + 1e-9:
                    covered.add((i0 + di, j0 + dj))
    return sorted(covered)


def build_connectivity(
    labeled: list[LabeledLayer],
    holes: list[Hole],
) -> tuple[UnionFind, int]:
    """Join layers through plated holes only. Returns the union-find and via count.

    A plated hole electrically connects every copper island it touches on
    every layer. Non-plated holes are ignored: they are mechanical features,
    not vias.
    """
    uf = UnionFind()
    plated = [hole for hole in holes if hole.plated]
    if not labeled or not plated:
        return uf, 0
    x0 = labeled[0].raster.x0
    y0 = labeled[0].raster.y0
    pitch = labeled[0].raster.pitch
    width = labeled[0].raster.width
    height = labeled[0].raster.height

    for hole in plated:
        nodes: set[tuple[int, int]] = set()
        for i, j in _hole_pixels(hole, x0, y0, pitch):
            if not (0 <= i < width and 0 <= j < height):
                continue
            index = j * width + i
            for layer_index, layer in enumerate(labeled):
                label = layer.labels[index]
                if label:
                    nodes.add((layer_index, label))
        ordered = sorted(nodes)
        for node in ordered[1:]:
            uf.union(ordered[0], node)
    return uf, len(plated)
