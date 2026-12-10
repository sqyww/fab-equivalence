"""Command-line interface for FabGate."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from .gerber import dumps_report as dumps_gerber_report, probe_gerber
from .report import dumps_report as dumps_package_report, probe_package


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
        print(f"package_ok={report['summary']['ok']}")
        print(f"difference_count={report['summary']['difference_count']}")
        for diff in report["differences"]:
            print(f"difference: {diff}")
        if args.require_clean and not report["summary"]["ok"]:
            return 1
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
