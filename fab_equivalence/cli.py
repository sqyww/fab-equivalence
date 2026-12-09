"""Command-line interface for FabGate."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from .gerber import dumps_report, probe_gerber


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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "probe-gerber":
        report = probe_gerber(args.path)
        rendered = dumps_report(report)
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
    return 1


if __name__ == "__main__":
    sys.exit(main())
