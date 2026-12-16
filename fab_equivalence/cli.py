"""Command-line interface for FabGate."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

from .explain import (
    PROVIDERS,
    build_prompt,
    build_task,
    dumps_report as dumps_explain_report,
    explain_report,
    list_models,
    resolve_provider,
)
from .fixtures import write_fixture
from .gerber import dumps_report as dumps_gerber_report, probe_gerber
from .localize import (
    annotate_report,
    build_localization,
    dumps_report as dumps_localization_report,
)
from .pinmap import build_pin_map, calibration_report, write_pin_table
from .realboards import (
    BOARD_BY_KEY,
    build_realboards_report,
    dumps_report as dumps_realboards_report,
    fetch_all,
    verify_package,
)
from .rebuild import check_equivalence, dumps_report as dumps_equivalence_report
from .report import dumps_report as dumps_package_report, probe_package


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _eprj3_pin_source(project: Path, cpl: Path, pcb: Path) -> dict:
    return {
        "project": {"path": project.name, "sha256": _sha256(project)},
        "cpl": {"path": cpl.name, "sha256": _sha256(cpl)},
        "pcb": {"path": pcb.name, "sha256": _sha256(pcb)},
    }


def _view_prefix(local_views: Path, output: Path | None) -> str:
    """Relative path from the JSON report to the SVG directory."""
    base = output.parent if output else Path.cwd()
    try:
        rel = os.path.relpath(local_views, base).replace(os.sep, "/")
    except ValueError:
        rel = local_views.name
    return rel.rstrip("/") + "/"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fabgate",
        description="FabGate: fabrication-package equivalence checking",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    probe = subparsers.add_parser(
        "probe-gerber",
        help="parse a Gerber file or Gerber ZIP and report pad-recognition feasibility",
    )
    probe.add_argument("path", type=Path, help="Gerber file or ZIP archive")
    probe.add_argument("--output", type=Path, help="write the JSON report to this path")
    probe.add_argument(
        "--require-connectivity",
        action="store_true",
        help="exit 2 when the input has no draws or regions",
    )

    package = subparsers.add_parser(
        "probe-package",
        help="cross-check Gerber, drill, CPL, BOM and .eprj3 native netlist",
    )
    package.add_argument("gerber_zip", type=Path, help="Gerber ZIP archive")
    package.add_argument("--pnp", type=Path, required=True, help="CPL / pick-and-place file")
    package.add_argument("--bom", type=Path, required=True, help="BOM XLSX file")
    package.add_argument("--project", type=Path, required=True, help=".eprj3 project manifest")
    package.add_argument("--output", type=Path, help="write the JSON report to this path")
    package.add_argument(
        "--require-clean",
        action="store_true",
        help="exit 1 when any cross-source difference is found",
    )

    equivalence = subparsers.add_parser(
        "check-equivalence",
        help="rebuild pin connectivity from Gerber/drills and compare with the native netlist",
    )
    equivalence.add_argument("gerber_zip", type=Path, help="Gerber ZIP archive")
    equivalence.add_argument("--pins", type=Path, help="pin coordinate table (JSON)")
    equivalence.add_argument("--netlist", type=Path, help="native netlist truth (JSON)")
    equivalence.add_argument(
        "--project",
        type=Path,
        help=".eprj3 project manifest; derive pin sites and netlist instead of --pins/--netlist",
    )
    equivalence.add_argument("--cpl", type=Path, help="CPL file, required with --project")
    equivalence.add_argument("--pitch", type=float, default=0.05, help="raster pitch in mm")
    equivalence.add_argument("--output", type=Path, help="write the JSON report to this path")
    equivalence.add_argument(
        "--local-views",
        type=Path,
        help="directory for deterministic SVG local views of each difference cluster",
    )
    equivalence.add_argument(
        "--view-radius", type=float, default=1.5, help="crop margin around cluster pins in mm"
    )
    equivalence.add_argument(
        "--max-clusters", type=int, default=None, help="limit the number of generated views"
    )
    equivalence.add_argument(
        "--require-clean",
        action="store_true",
        help="exit 1 when the package is not equivalent to the design",
    )

    localize = subparsers.add_parser(
        "localize",
        help="group an existing equivalence report into root-cause clusters and render local views",
    )
    localize.add_argument("gerber_zip", type=Path, help="Gerber ZIP archive")
    localize.add_argument("--report", type=Path, required=True, help="equivalence JSON report")
    localize.add_argument("--output-dir", type=Path, required=True, help="SVG output directory")
    localize.add_argument("--pitch", type=float, default=0.05, help="raster pitch in mm")
    localize.add_argument(
        "--view-radius", type=float, default=1.5, help="crop margin around cluster pins in mm"
    )
    localize.add_argument("--max-clusters", type=int, default=None)
    localize.add_argument("--output", type=Path, help="write the localization JSON report here")

    fixture = subparsers.add_parser(
        "make-fixture",
        help="regenerate the deterministic connectivity verification fixture",
    )
    fixture.add_argument("directory", type=Path, help="output directory")

    pins = subparsers.add_parser(
        "make-pins",
        help="derive pin coordinates and native netlist from an .eprj3 project",
    )
    pins.add_argument("project", type=Path, help=".eprj3 project manifest")
    pins.add_argument("--cpl", type=Path, required=True, help="CPL / pick-and-place file")
    pins.add_argument("--gerber", type=Path, required=True, help="Gerber ZIP for alignment")
    pins.add_argument("--output-dir", type=Path, required=True, help="output directory")

    fetch = subparsers.add_parser(
        "fetch-realboards",
        help="download third-party open-source board packages and verify their SHA-256",
    )
    fetch.add_argument("--dest", type=Path, required=True, help="download directory")
    fetch.add_argument("--keys", nargs="*", default=None, choices=tuple(BOARD_BY_KEY))

    verify = subparsers.add_parser(
        "verify-realboards",
        help="run invariance and fault-injection evidence on real routed boards",
    )
    verify.add_argument("--source", type=Path, required=True, help="directory with <key>.zip files")
    verify.add_argument("--keys", nargs="*", default=None, choices=tuple(BOARD_BY_KEY))
    verify.add_argument("--pitch", type=float, default=0.1, help="raster pitch in mm")
    verify.add_argument("--output", type=Path, help="write the JSON report to this path")
    verify.add_argument(
        "--require-clean",
        action="store_true",
        help="exit 1 on any false positive or false negative",
    )

    single = subparsers.add_parser(
        "verify-realboard",
        help="verify one local fabrication package with the same evidence method",
    )
    single.add_argument("gerber_zip", type=Path, help="Gerber ZIP archive")
    single.add_argument("--pitch", type=float, default=0.1, help="raster pitch in mm")
    single.add_argument("--output", type=Path, help="write the JSON report to this path")

    explain = subparsers.add_parser(
        "explain",
        help="turn a structured difference report into Chinese repair guidance via a chat model",
    )
    explain.add_argument("report", type=Path, help="equivalence / localization JSON report")
    explain.add_argument(
        "--localization",
        type=Path,
        help="localization JSON with root-cause clusters (optional)",
    )
    explain.add_argument(
        "--providers",
        default=",".join(PROVIDERS),
        help="comma-separated provider names (default: deepseek,minimax,openai)",
    )
    explain.add_argument(
        "--model",
        action="append",
        default=[],
        metavar="NAME=MODEL",
        help="override model id for one provider; repeatable",
    )
    explain.add_argument(
        "--max-clusters", type=int, default=16, help="clusters included in the prompt"
    )
    explain.add_argument("--timeout", type=float, default=120.0, help="per-request timeout (s)")
    explain.add_argument("--output", type=Path, help="write the explanation JSON report here")
    explain.add_argument(
        "--prompt-only",
        action="store_true",
        help="print the canonical prompt without calling any provider",
    )
    explain.add_argument(
        "--list-models",
        action="store_true",
        help="list model ids exposed by each provider endpoint (needs credentials)",
    )
    explain.add_argument(
        "--require-all",
        action="store_true",
        help="exit 2 unless every requested provider returned an explanation",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "probe-gerber":
        report = probe_gerber(args.path)
        rendered = dumps_gerber_report(report)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered, encoding="utf-8")
        summary = report["summary"]
        print(
            f"{report['input']}: {summary['copper_layers']} copper layer(s), "
            f"{summary['flashes']} flash(es), {summary['draws']} draw(s), "
            f"{summary['regions']} region(s)"
        )
        print(f"pad_recognition_feasible={summary['pad_recognition_feasible']}")
        print(f"connectivity_fixture_ready={summary['connectivity_fixture_ready']}")
        for note in report["notes"]:
            print(f"note: {note}")
        if args.require_connectivity and not summary["connectivity_fixture_ready"]:
            return 2
        return 0 if summary["pad_recognition_feasible"] else 1

    if args.command == "probe-package":
        report = probe_package(args.gerber_zip, args.pnp, args.bom, args.project)
        rendered = dumps_package_report(report)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered, encoding="utf-8")
        truth = report["truth"]
        drills = report["drills"]
        print(
            f"{report['inputs']['gerber']['path']}: "
            f"{report['gerber']['flashes']} flash(es), "
            f"{drills['total_holes']} hole(s), "
            f"{report['assembly']['cpl_designator_count']} CPL designator(s), "
            f"{truth['pin_count']} pin(s), {truth['net_count']} net(s)"
        )
        print(f"assembly_consistent={report['assembly']['ok']}")
        print(f"layers_ok={report['summary']['layers_ok']}")
        print(
            f"rotation_basis_offset={report['rotation_basis']['offset_deg']} "
            f"rotation_basis_ok={report['summary']['rotation_basis_ok']}"
        )
        print(f"drill_alignment_ok={report['summary']['drill_alignment_ok']}")
        print(f"package_ok={report['summary']['ok']}")
        print(f"difference_count={report['summary']['difference_count']}")
        for diff in report["differences"]:
            print(f"difference: {diff.get('type')} {diff.get('detail', '')}".rstrip())
        if args.require_clean and not report["summary"]["ok"]:
            return 1
        return 0

    if args.command == "check-equivalence":
        if args.project:
            if args.cpl is None:
                print("error: --cpl is required with --project")
                return 2
            pin_map = build_pin_map(args.project, args.cpl, args.gerber_zip)
            report = check_equivalence(
                args.gerber_zip,
                pitch=args.pitch,
                sites=pin_map.sites,
                truth=pin_map.netlist,
                pin_source=_eprj3_pin_source(
                    args.project, args.cpl, Path(pin_map.pcb_path)
                ),
                calibration=pin_map.calibration,
            )
        elif args.pins and args.netlist:
            report = check_equivalence(
                args.gerber_zip,
                args.pins,
                args.netlist,
                pitch=args.pitch,
            )
        else:
            print("error: provide --pins and --netlist, or --project and --cpl")
            return 2
        if args.local_views:
            localization = build_localization(
                args.gerber_zip,
                report,
                args.local_views,
                pitch=args.pitch,
                radius_mm=args.view_radius,
                max_clusters=args.max_clusters,
                report_name=args.output.name if args.output else "",
            )
            annotate_report(
                report, localization, _view_prefix(args.local_views, args.output)
            )
            print(
                f"local_views={localization['summary']['views_written']}/"
                f"{localization['summary']['cluster_count']} cluster(s) -> {args.local_views}"
            )
            if localization["summary"]["truncated"]:
                print("local_views_truncated=True (see the JSON report for the full cluster list)")
        rendered = dumps_equivalence_report(report)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered, encoding="utf-8")
        rebuild = report["rebuild"]
        summary = report["summary"]
        print(
            f"{report['inputs']['gerber']['path']}: "
            f"{len(report['geometry']['layers'])} copper layer(s), "
            f"{report['geometry']['plated_holes']} plated / "
            f"{report['geometry']['non_plated_holes']} non-plated hole(s), "
            f"{rebuild['mapped_pin_count']}/{rebuild['pin_count']} pin(s) mapped"
        )
        print(
            f"same_net_pairs={rebuild['same_net_pair_count']}/"
            f"{report['truth']['same_net_pair_count']} "
            f"precision={summary['precision']:.4f} recall={summary['recall']:.4f}"
        )
        print(f"copper_islands_without_pins={rebuild['copper_islands_without_pins']}")
        print(f"equivalent={summary['equivalent']}")
        print(f"difference_count={summary['difference_count']}")
        if summary["unsupported_pad_geometry_count"]:
            print(
                f"unsupported_pad_geometry_count="
                f"{summary['unsupported_pad_geometry_count']} (tool capability boundary)"
            )
        shown = report["differences"][:20]
        for diff in shown:
            pins = ", ".join(p["pin"] for p in diff["pins"])
            print(f"difference: {diff['type']} [{pins}]")
        remaining = len(report["differences"]) - len(shown)
        if remaining:
            print(f"... {remaining} more difference(s); see the JSON report")
        if args.require_clean and not summary["equivalent"]:
            return 1
        return 0

    if args.command == "explain":
        providers = [p.strip() for p in args.providers.split(",") if p.strip()]
        unknown = [p for p in providers if p not in PROVIDERS]
        if unknown:
            print(f"error: unknown provider(s): {', '.join(unknown)}")
            return 2
        models: dict[str, str] = {}
        for item in args.model:
            if "=" not in item:
                print(f"error: --model expects NAME=MODEL, got {item!r}")
                return 2
            name, model_id = item.split("=", 1)
            if name not in PROVIDERS or not model_id.strip():
                print(f"error: bad --model value: {item!r}")
                return 2
            models[name] = model_id.strip()
        if args.list_models:
            any_ok = False
            for name in providers:
                config = resolve_provider(name, model=models.get(name))
                key = (os.environ.get(config["api_key_env"]) or "").strip()
                if not key:
                    print(f"{name}: skipped ({config['api_key_env']} not set)")
                    continue
                listing = list_models(config, key)
                if not listing["ok"]:
                    print(f"{name}: error ({listing['error']})")
                    continue
                any_ok = True
                print(f"{name}: {len(listing['models'])} model(s)")
                for model_id in listing["models"][:60]:
                    print(f"  {model_id}")
            return 0 if any_ok else 2
        report = json.loads(args.report.read_text(encoding="utf-8"))
        localization = None
        if args.localization:
            localization = json.loads(args.localization.read_text(encoding="utf-8"))
        if args.prompt_only:
            task = build_task(
                report,
                sample=args.report.name,
                report_sha256=_sha256(args.report),
                localization=localization,
                max_clusters=args.max_clusters,
            )
            prompt = build_prompt(task)
            print(f"prompt_sha256={prompt['prompt_sha256']}")
            print(f"prompt_chars={prompt['prompt_chars']}")
            for message in prompt["messages"]:
                print(f"--- {message['role']} ---")
                print(message["content"])
            return 0
        result = explain_report(
            report,
            sample=args.report.name,
            report_sha256=_sha256(args.report),
            providers=providers,
            models=models,
            localization=localization,
            timeout=args.timeout,
            max_clusters=args.max_clusters,
        )
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(dumps_explain_report(result), encoding="utf-8")
        for entry in result["providers"]:
            if entry["status"] == "ok":
                print(
                    f"{entry['provider']} {entry['model']}: ok, "
                    f"{entry['response_chars']} chars, {entry['elapsed_ms']} ms"
                )
            elif entry["status"] == "skipped_no_credentials":
                print(
                    f"{entry['provider']} {entry['model']}: skipped_no_credentials "
                    f"({entry['error']})"
                )
            else:
                print(f"{entry['provider']} {entry['model']}: error ({entry['error']})")
        summary = result["summary"]
        print(
            f"explained={summary['ok']}/{summary['requested']} "
            f"skipped={summary['skipped_no_credentials']} failed={summary['failed']}"
        )
        if args.require_all and summary["ok"] < summary["requested"]:
            return 2
        return 0

    if args.command == "localize":
        report = json.loads(args.report.read_text(encoding="utf-8"))
        localization = build_localization(
            args.gerber_zip,
            report,
            args.output_dir,
            pitch=args.pitch,
            radius_mm=args.view_radius,
            max_clusters=args.max_clusters,
            report_name=args.report.name,
        )
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(dumps_localization_report(localization), encoding="utf-8")
        summary = localization["summary"]
        print(
            f"{args.report.name}: {summary['difference_count']} difference(s) -> "
            f"{summary['cluster_count']} cluster(s), {summary['views_written']} view(s)"
        )
        for cluster in localization["clusters"]:
            print(
                f"{cluster['cluster']}: {cluster['kind']} [{cluster['group']}] "
                f"{cluster['difference_count']} difference(s), {cluster['pin_count']} pin(s), "
                f"{cluster['islands_in_view']} island(s) -> {cluster['file']}"
            )
        return 0

    if args.command == "make-fixture":
        paths = write_fixture(args.directory)
        for key, value in sorted(paths.items()):
            print(f"{key}: {value}")
        return 0

    if args.command == "make-pins":
        pin_map = build_pin_map(args.project, args.cpl, args.gerber)
        root = args.output_dir
        root.mkdir(parents=True, exist_ok=True)
        write_pin_table(pin_map, root / "pins.json", root / "netlist.json")
        cal = calibration_report(pin_map, args.cpl)
        (root / "calibration.json").write_text(
            dumps_equivalence_report(cal), encoding="utf-8"
        )
        print(f"pins.json: {len(pin_map.sites)} pin(s)")
        print(f"netlist.json: {len(pin_map.netlist)} pin-net record(s)")
        print(
            f"calibration: {pin_map.calibration['transform']}, "
            f"max_residual_mm={pin_map.calibration['max_residual_mm']}, "
            f"residual_over_tolerance={pin_map.calibration['residual_over_tolerance']}"
        )
        for warning in pin_map.warnings:
            print(f"warning: {warning}")
        return 0

    if args.command == "fetch-realboards":
        for path in fetch_all(args.dest, tuple(args.keys) if args.keys else None):
            board = BOARD_BY_KEY[path.stem]
            print(f"{board.key}: {path} ({board.license})")
        return 0

    if args.command == "verify-realboards":
        report = build_realboards_report(
            args.source,
            pitch=args.pitch,
            keys=tuple(args.keys) if args.keys else None,
        )
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(dumps_realboards_report(report), encoding="utf-8")
        summary = report["summary"]
        for board in report["boards"]:
            name = board["source"]["key"]
            if board["status"] != "verified":
                print(f"{name}: {board['status']} (use fetch-realboards)")
                continue
            result = board["verification"]["summary"]
            print(
                f"{name}: invariance {result['invariance_pass']}/{result['invariance_total']}, "
                f"faults {result['faults_detected']}/{result['faults_total']}, "
                f"FP={result['false_positives']}, FN={result['false_negatives']}"
            )
        print(f"boards_verified={summary['boards_verified']}/{summary['boards_total']}")
        if args.require_clean and (summary["false_positives"] or summary["false_negatives"]):
            return 1
        return 0

    if args.command == "verify-realboard":
        report = verify_package(args.gerber_zip, pitch=args.pitch)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(dumps_realboards_report(report), encoding="utf-8")
        summary = report["summary"]
        print(
            f"{args.gerber_zip.name}: {report['baseline_pair_count']} same-domain pair(s), "
            f"invariance {summary['invariance_pass']}/{summary['invariance_total']}, "
            f"faults {summary['faults_detected']}/{summary['faults_total']}"
        )
        return 0 if not summary["false_positives"] and not summary["false_negatives"] else 1

    return 1


if __name__ == "__main__":
    sys.exit(main())
