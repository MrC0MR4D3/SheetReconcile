"""Command line interface; source files are always read-only."""
import argparse
import json
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import __version__
from .core import ReconcileError, compare, has_differences, read_table


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Reconcile CSV/XLSX tables by identifier columns.")
    parser.add_argument("left", type=Path)
    parser.add_argument("right", type=Path)
    parser.add_argument("--key", required=True, action="append", help="Key column; repeat for composite identifiers.")
    parser.add_argument("--column", action="append", help="Column to compare; repeat. Default: shared non-key columns.")
    parser.add_argument("--numeric", action="append", default=[], help="Compare this column as decimal numbers; repeat.")
    parser.add_argument("--tolerance", default="0", help="Absolute numeric tolerance (default: 0).")
    parser.add_argument("--trim", action="store_true", help="Ignore surrounding whitespace.")
    parser.add_argument("--ignore-case", action="store_true", help="Ignore letter case.")
    parser.add_argument("--left-sheet")
    parser.add_argument("--right-sheet")
    parser.add_argument("--output", type=Path, help="Write JSON report to a NEW file; default stdout.")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)
    try:
        report = compare(
            read_table(args.left, args.left_sheet), read_table(args.right, args.right_sheet),
            keys=tuple(args.key), columns=tuple(args.column) if args.column else None,
            numeric=tuple(args.numeric), tolerance=Decimal(args.tolerance),
            trim=args.trim, ignore_case=args.ignore_case,
        )
        output = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            with args.output.open("x", encoding="utf-8") as file:
                file.write(output)
            print(f"Report written: {args.output}", file=sys.stderr)
        else:
            # Use a Unicode-safe output encoding on older Windows consoles.
            if hasattr(sys.stdout, "reconfigure"):
                sys.stdout.reconfigure(errors="backslashreplace")
            sys.stdout.write(output)
        return int(has_differences(report))
    except (OSError, ValueError, InvalidOperation, UnicodeError) as exc:
        print(f"sheetreconcile: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"sheetreconcile: could not read or compare input ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
