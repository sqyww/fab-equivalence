"""Verification on real, routed open-source hardware projects.

The boards below are third-party works published on the LCEDA open-source
hardware platform (oshwhub.com). Their fabrication archives are **not**
redistributed by this repository: ``fetch_board`` downloads the original
attachment and verifies its SHA-256 against the recorded digest. The derived
measurements in ``reports/`` are our own results, not copies of the works.

Verification method
-------------------
A fabrication package carries no net names, so an external netlist oracle is
not available for these boards. Instead we derive a *partition fingerprint*
from the package itself: a deterministic sample of pad flashes acts as
anchors, and the reverse-engineered connected-component root of each anchor
gives a name-independent set of same-domain anchor pairs. That fingerprint is
then used as the oracle for two controlled experiments:

* **Invariance** -- transformations that must not change connectivity
  (comments, aperture renumbering, drill-line reordering) must reproduce the
  fingerprint exactly. Any change is a false positive.
* **Fault injection** -- transformations that do change the copper or the
  inter-layer channels (remove one trace, shift one copper layer, remove one
  plated hole) must change the fingerprint. A miss is a false negative.

This establishes sensitivity and specificity of the reconstruction on real
EDA output dialects. It does **not** prove cross-domain equivalence between an
``.eprj3`` project and a fabrication package; that requires a native netlist
and is covered separately by ``check-equivalence``.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import io
import re
import urllib.request
import zipfile
from pathlib import Path

from .gerber import _is_copper_layer, parse_gerber_bytes
from .rebuild import PinSite, layer_role, rebuild_partitions


@dataclass(frozen=True)
class BoardSource:
    key: str
    name: str
    project: str
    author: str
    license: str
    attachment: str
    url: str
    sha256: str
    copper_layers: int
    dialect: str
    note: str = ""

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "name": self.name,
            "project": self.project,
            "author": self.author,
            "license": self.license,
            "attachment": self.attachment,
            "url": self.url,
            "sha256": self.sha256,
            "copper_layers": self.copper_layers,
            "dialect": self.dialect,
            "note": self.note,
        }


_CDN = "https://image.lceda.cn"

BOARDS: tuple[BoardSource, ...] = (
    BoardSource(
        key="sfp-gbe",
        name="SFP 接口的千兆光电转换器 (V1.2)",
        project="https://oshwhub.com/Kirito/SFPjie-kou-de-qian-zhao-guang-di",
        author="Kirito",
        license="GPL 3.0",
        attachment="Gerber_PCB_SFP_V1.2.zip",
        url=f"{_CDN}/attachments/2021/10/J2ytIouXgbWuG9MminB5bpHiqsuzpfGFPfSGa4Ou.zip",
        sha256="cd938e64fabd0caac9775767b52fbe739c0fad5a359f9edeba5f15cc35c6c38f",
        copper_layers=4,
        dialect="RS-274X / MOMM / FSLAX46Y46, Excellon METRIC 3:3",
        note="4 层，含内层；PTH/NPTH 分离；少量圆弧近似告警",
    ),
    BoardSource(
        key="desktop-charger-main",
        name="六路 249W 桌面充电器（母板 2.2）",
        project="https://oshwhub.com/zzzzzzzzz/zhuo-mian-chong-dian-qi-2-0_copy",
        author="周洁玉",
        license="CC-BY-NC 3.0",
        attachment="Gerber_【母板】桌面充电器2.2.zip",
        url=f"{_CDN}/attachments/2023/2/CqU2hwNcGAMJn5cv8vxtwXpfh8XnnVXc8tJIw1UT.zip",
        sha256="1dc8c9b3f8f9c38b6a3fab1c972739872a0abf75fd52d28560792dcc49020333",
        copper_layers=4,
        dialect="RS-274X / MOIN / FSLAX36Y36 (inches), Excellon INCH 2:4",
        note="英寸方言板；用于验证单位归一化与多钻孔文件",
    ),
    BoardSource(
        key="si4844-main",
        name="si4844 机械调谐数字显示全波段收音机（上板）",
        project="https://oshwhub.com/xxdz12345/si4844-ji-xie-diao-xie-shuo-zi-xian-shi-quan-bo-duan-shou-yin-ji",
        author="xxdz12345",
        license="GPL 3.0",
        attachment="Gerber_SI488收音机上板.zip",
        url=f"{_CDN}/attachments/2022/3/zTT36DCixYcnfT1GNqj6lMy27mDVrLPEVai0AmrL.zip",
        sha256="b0e61351300260dfab009e92c8a161ed1327100955fa7f751466b9612d14f5de",
        copper_layers=2,
        dialect="RS-274X / MOMM, Excellon METRIC 3:3",
        note="约 100×100 mm 大板，889 段走线 / 465 个铺铜 region",
    ),
    BoardSource(
        key="brushless-esc",
        name="无刷电调 PN 双层 v2",
        project="https://oshwhub.com/maker-lee/luo-li-wu-shua-dian-diao-2020-ban-pn-shuang-ceng-v1_copy",
        author="Maker-Lee",
        license="Public Domain",
        attachment="Gerber_PCB_无刷电调PN双层 v2_2023-01-31.zip",
        url=f"{_CDN}/attachments/2023/2/2ItQKXa445zTqaTteIO5rkkVsK97xX92VRC4vzsL.zip",
        sha256="74afd2e78587c1034a0afc097299bb9e9961bb026347b556c131e58a57e7bc04",
        copper_layers=2,
        dialect="RS-274X / MOMM, Excellon METRIC 3:3",
        note="Public Domain，作为可离线复现的入库样例；零解析告警",
    ),
    BoardSource(
        key="desktop-charger-sw3526",
        name="六路 249W 桌面充电器（SW3526 模块）",
        project="https://oshwhub.com/zzzzzzzzz/zhuo-mian-chong-dian-qi-2-0_copy",
        author="周洁玉",
        license="CC-BY-NC 3.0",
        attachment="Gerber_PCB_SW3526模块_2023-01-01.zip",
        url=f"{_CDN}/attachments/2023/1/BisnEpW0dwl63AYbxSc8IAg7spBySpHmg9hEAxZJ.zip",
        sha256="6b2642e1f6b487d0e5aa909af9ddb6ebc2fa9feddc59f900da9e666453ab84f7",
        copper_layers=2,
        dialect="RS-274X / MOMM, Excellon METRIC 3:3",
        note="小板，含圆弧；用于记录圆弧按弦近似的能力边界",
    ),
)

BOARD_BY_KEY = {board.key: board for board in BOARDS}

INVARIANCE_TRANSFORMS = ("add_comments", "rename_apertures", "reorder_drill")
FAULT_TRANSFORMS = ("cut_traces", "shift_layer", "drop_plated_channels")

_SUPPORTED_FLASH_KINDS = {"C", "R", "RECT", "S", "O"}
_AD_CODE_RE = re.compile(r"(?m)^%ADD(\d+)")
_AP_SELECT_RE = re.compile(r"(?m)^((?:G\d+)*)D(\d+)\*")
_X_COORD_RE = re.compile(r"(?m)^([^%\n]*?X)([+-]?\d+)")
_DRILL_COORD_RE = re.compile(r"^X[+-]?[\d.]+Y[+-]?[\d.]+")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fetch_board(key: str, dest: str | Path) -> Path:
    """Download one original attachment and verify its recorded digest."""
    board = BOARD_BY_KEY[key]
    request = urllib.request.Request(
        board.url, headers={"User-Agent": "Mozilla/5.0 (fab-equivalence verification)"}
    )
    data = urllib.request.urlopen(request, timeout=60).read()
    digest = sha256_bytes(data)
    if digest != board.sha256:
        raise ValueError(f"{key}: SHA-256 mismatch: expected {board.sha256}, got {digest}")
    target = Path(dest)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return target


def fetch_all(dest: str | Path, keys: tuple[str, ...] | None = None) -> list[Path]:
    target = Path(dest)
    return [fetch_board(key, target / (BOARD_BY_KEY[key].key + ".zip")) for key in (keys or BOARD_BY_KEY)]


def _read_archive(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {info.filename: archive.read(info.filename) for info in archive.infolist()}


def _write_archive(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, payload in files.items():
            info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, payload)
    return out.getvalue()


def _text(files: dict[str, bytes], name: str) -> str:
    return files[name].decode("utf-8-sig", errors="replace")


def _copper_names(files: dict[str, bytes]) -> list[str]:
    return sorted(name for name in files if _is_copper_layer(name))


def _drill_names(files: dict[str, bytes]) -> list[str]:
    return sorted(name for name in files if name.lower().endswith(".drl"))


def _top_name(files: dict[str, bytes]) -> str:
    for name in _copper_names(files):
        if layer_role(name) == "top":
            return name
    return _copper_names(files)[0]


def _bottom_name(files: dict[str, bytes]) -> str | None:
    for name in _copper_names(files):
        if layer_role(name) == "bottom":
            return name
    return None


def mutate(data: bytes, transform: str) -> bytes:
    """Apply one controlled, deterministic transformation to a Gerber ZIP."""
    files = _read_archive(data)
    copper = _copper_names(files)
    drills = _drill_names(files)
    if not copper:
        raise ValueError("no copper layers in package")

    if transform == "add_comments":
        for name in copper:
            files[name] = ("G04 FabGate invariance probe*\n" + _text(files, name)).encode("utf-8")

    elif transform == "rename_apertures":
        # Re-number every aperture definition and its D-select commands.
        codes = [int(m.group(1)) for name in copper for m in _AD_CODE_RE.finditer(_text(files, name))]
        if not codes:
            raise ValueError("no aperture definitions to renumber")
        offset = max(codes) + 1000
        for name in copper:
            text = _text(files, name)
            text = re.sub(
                r"(?m)^(%ADD)(\d+)",
                lambda m: m.group(1) + str(int(m.group(2)) + offset),
                text,
            )
            text = _AP_SELECT_RE.sub(
                lambda m: (m.group(1) + "D" + str(int(m.group(2)) + offset) + "*")
                if int(m.group(2)) >= 10
                else m.group(0),
                text,
            )
            files[name] = text.encode("utf-8")

    elif transform == "reorder_drill":
        # Reverse coordinate lines inside each tool block; tool blocks keep order.
        touched = False
        for name in drills:
            lines = _text(files, name).splitlines(keepends=True)
            out: list[str] = []
            block: list[str] = []

            def flush() -> None:
                nonlocal block
                out.extend(reversed(block))
                block = []

            for line in lines:
                if line.strip().startswith("T") and len(line.strip()) <= 4:
                    flush()
                    out.append(line)
                elif _DRILL_COORD_RE.match(line.strip()):
                    block.append(line)
                    touched = True
                else:
                    flush()
                    out.append(line)
            flush()
            files[name] = "".join(out).encode("utf-8")
        if not touched:
            raise ValueError("no drill coordinate lines to reorder")

    elif transform == "cut_traces":
        # Remove the first tenth of non-region traces. A single trace need not
        # carry any anchor-to-anchor connectivity, so a deterministic group is
        # used to guarantee a reproducible, non-vacuous open-circuit fault.
        name = _top_name(files)
        lines = _text(files, name).splitlines(keepends=True)
        candidates: list[int] = []
        in_region = False
        for index, line in enumerate(lines):
            stripped = line.strip()
            if stripped.startswith("G36"):
                in_region = True
                continue
            if stripped.startswith("G37"):
                in_region = False
                continue
            if in_region or "D01*" not in stripped or "X" not in stripped:
                continue
            candidates.append(index)
        if not candidates:
            raise ValueError("no non-region D01 trace to cut")
        for index in candidates[: max(1, len(candidates) // 10)]:
            lines[index] = lines[index].replace("D01*", "D02*", 1)
        files[name] = "".join(lines).encode("utf-8")

    elif transform == "shift_layer":
        name = _bottom_name(files) or _top_name(files)
        layer = parse_gerber_bytes(files[name], source=name)
        delta_mm = 2.0
        scale = 1.0 if layer.source_unit == "in" else 1.0
        raw_delta = int(round(delta_mm / (25.4 if layer.source_unit == "in" else 1.0) * (10**layer.x_decimal))) * scale
        text = _text(files, name)
        changed = [0]

        def shift(match: re.Match) -> str:
            changed[0] += 1
            raw = match.group(2)
            sign = "-" if raw.startswith("-") else ""
            return match.group(1) + sign + str(abs(int(raw)) + raw_delta)

        text = _X_COORD_RE.sub(shift, text)
        if not changed[0]:
            raise ValueError("no X coordinates shifted")
        files[name] = text.encode("utf-8")

    elif transform == "drop_plated_channels":
        # Remove every second plated-hole coordinate line: a deterministic
        # loss of inter-layer channels that must change the partition.
        target = None
        for name in drills:
            text = _text(files, name)
            if "TYPE=PLATED" in text.upper() and "NON" not in text.upper():
                target = name
                break
        if target is None:
            raise ValueError("no plated drill file")
        lines = _text(files, target).splitlines(keepends=True)
        indices = [i for i, line in enumerate(lines) if _DRILL_COORD_RE.match(line.strip())]
        if not indices:
            raise ValueError("no plated holes to drop")
        for offset, index in enumerate(indices):
            if offset % 2 == 0:
                lines[index] = None  # type: ignore[assignment]
        files[target] = "".join(line for line in lines if line is not None).encode("utf-8")

    else:
        raise ValueError(f"unknown transform: {transform}")

    return _write_archive(files)


def anchor_sites(data: bytes, limit: int = 60) -> list[PinSite]:
    """Deterministic sample of pad flashes used as connectivity anchors."""
    files = _read_archive(data)
    candidates: list[tuple[float, float, str]] = []
    for name in _copper_names(files):
        role = layer_role(name)
        if role not in ("top", "bottom"):
            continue
        layer = parse_gerber_bytes(files[name], source=name)
        for flash in layer.flashes:
            aperture = layer.apertures.get(flash.aperture or -1)
            if aperture is None or aperture.kind.upper() not in _SUPPORTED_FLASH_KINDS:
                continue
            candidates.append((flash.x, flash.y, role))
    candidates.sort()
    if len(candidates) > limit:
        step = len(candidates) / limit
        candidates = [candidates[min(len(candidates) - 1, int(i * step))] for i in range(limit)]
    return [
        PinSite(designator=f"A{index:03d}", pin="1", x=x, y=y, layer=role)
        for index, (x, y, role) in enumerate(candidates)
    ]


def fingerprint(data: bytes, pitch: float = 0.1) -> dict:
    """Reverse-engineer the connectivity partition of one package."""
    with __import__("tempfile").TemporaryDirectory() as directory:
        path = Path(directory) / "board.zip"
        path.write_bytes(data)
        sites = anchor_sites(data)
        result = rebuild_partitions(path, sites, pitch=pitch)
    pairs = sorted(f"{left}|{right}" for left, right in result.same_net_pairs)
    # A partition covers every copper island, not only the islands carrying an
    # anchor. Real boards contain dense inner planes with no pin anchors, so
    # component counts, pin-free islands and plated channels are part of the
    # signature; otherwise a severed trace or a missing via can go unnoticed.
    signature = [
        *pairs,
        "components:" + ",".join(str(value) for value in result.component_counts),
        f"islands:{result.island_count}",
        f"plated:{result.plated_holes}",
        f"non_plated:{result.non_plated_holes}",
    ]
    return {
        "anchors": len(sites),
        "mapped_anchors": sum(1 for value in result.partitions.values() if value),
        "floating_anchors": len(result.floating_pins),
        "unsupported_anchors": len(result.unsupported_pins),
        "partitions": result.partition_count,
        "copper_islands_without_anchors": result.island_count,
        "same_domain_pairs": len(pairs),
        "copper_pixels": result.copper_pixels,
        "connected_components": result.component_counts,
        "plated_holes": result.plated_holes,
        "non_plated_holes": result.non_plated_holes,
        "grid": result.grid,
        "layer_roles": result.layer_roles,
        "warning_count": len(result.warnings),
        "warnings_sample": result.warnings[:5],
        "pairs": pairs,
        "signature": signature,
    }


def _pair_delta(baseline: dict, observed: dict) -> dict:
    base = set(baseline["pairs"])
    seen = set(observed["pairs"])
    return {
        "lost_pairs": len(base - seen),
        "gained_pairs": len(seen - base),
        "partition_delta": observed["partitions"] - baseline["partitions"],
        "component_count_delta": [
            after - before
            for before, after in zip(
                baseline["connected_components"], observed["connected_components"]
            )
        ],
        "island_delta": (
            observed["copper_islands_without_anchors"]
            - baseline["copper_islands_without_anchors"]
        ),
        "plated_hole_delta": observed["plated_holes"] - baseline["plated_holes"],
        "copper_pixel_delta": [
            after - before
            for before, after in zip(baseline["copper_pixels"], observed["copper_pixels"])
        ],
    }


def verify_board(data: bytes, pitch: float = 0.1) -> dict:
    """Run invariance and fault-injection evidence on one real board."""
    baseline = fingerprint(data, pitch=pitch)
    invariance = []
    for transform in INVARIANCE_TRANSFORMS:
        observed = fingerprint(mutate(data, transform), pitch=pitch)
        same = observed["signature"] == baseline["signature"]
        invariance.append(
            {
                "transform": transform,
                "fingerprint_unchanged": same,
                "false_positive": not same,
                "delta": _pair_delta(baseline, observed),
            }
        )
    faults = []
    for transform in FAULT_TRANSFORMS:
        observed = fingerprint(mutate(data, transform), pitch=pitch)
        changed = observed["signature"] != baseline["signature"]
        faults.append(
            {
                "fault": transform,
                "detected": changed,
                "false_negative": not changed,
                "delta": _pair_delta(baseline, observed),
            }
        )
    return {
        "pitch_mm": pitch,
        "baseline": {k: v for k, v in baseline.items() if k not in ("pairs", "signature")},
        "baseline_pair_count": baseline["same_domain_pairs"],
        "invariance": invariance,
        "faults": faults,
        "summary": {
            "invariance_pass": sum(1 for row in invariance if row["fingerprint_unchanged"]),
            "invariance_total": len(invariance),
            "false_positives": sum(1 for row in invariance if row["false_positive"]),
            "faults_detected": sum(1 for row in faults if row["detected"]),
            "faults_total": len(faults),
            "false_negatives": sum(1 for row in faults if row["false_negative"]),
        },
    }


def verify_package(path: str | Path, pitch: float = 0.1) -> dict:
    return verify_board(Path(path).read_bytes(), pitch=pitch)


def build_realboards_report(
    source_dir: str | Path,
    pitch: float = 0.1,
    keys: tuple[str, ...] | None = None,
) -> dict:
    """Verify every locally available board and assemble one reproducible report."""
    directory = Path(source_dir)
    boards = []
    for key in keys or tuple(BOARD_BY_KEY):
        board = BOARD_BY_KEY[key]
        path = directory / (key + ".zip")
        if not path.exists():
            boards.append({"source": board.to_dict(), "status": "not_downloaded", "path": str(path)})
            continue
        data = path.read_bytes()
        boards.append(
            {
                "source": board.to_dict(),
                "status": "verified",
                "file": path.name,
                "sha256": sha256_bytes(data),
                "sha256_matches_record": sha256_bytes(data) == board.sha256,
                "verification": verify_board(data, pitch=pitch),
            }
        )
    verified = [row for row in boards if row["status"] == "verified"]
    return {
        "method": (
            "Partition fingerprint from a deterministic pad-flash anchor sample; "
            "invariance transforms test false positives, injected geometry faults "
            "test false negatives. Oracle is the package itself, not an .eprj3 netlist."
        ),
        "pitch_mm": pitch,
        "boards": boards,
        "summary": {
            "boards_total": len(boards),
            "boards_verified": len(verified),
            "invariance_pass": sum(r["verification"]["summary"]["invariance_pass"] for r in verified),
            "invariance_total": sum(r["verification"]["summary"]["invariance_total"] for r in verified),
            "false_positives": sum(r["verification"]["summary"]["false_positives"] for r in verified),
            "faults_detected": sum(r["verification"]["summary"]["faults_detected"] for r in verified),
            "faults_total": sum(r["verification"]["summary"]["faults_total"] for r in verified),
            "false_negatives": sum(r["verification"]["summary"]["false_negatives"] for r in verified),
        },
    }


def dumps_report(report: dict) -> str:
    import json

    return json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
