"""Read tabular files and reconcile by one or more identifier columns."""
from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from decimal import Context, Decimal, InvalidOperation, MAX_EMAX, MIN_EMIN, ROUND_CEILING
from pathlib import Path
from typing import Iterable


class ReconcileError(ValueError):
    """An input or configuration cannot be safely reconciled."""


@dataclass(frozen=True)
class Row:
    number: int
    values: dict[str, str]


@dataclass(frozen=True)
class Table:
    headers: tuple[str, ...]
    rows: tuple[Row, ...]


def _string(value: object) -> str:
    return "" if value is None else str(value)


def _table(records: Iterable[Iterable[object]], path: Path) -> Table:
    it = iter(records)
    try:
        headers = tuple(_string(value).strip() for value in next(it))
    except StopIteration:
        raise ReconcileError(f"{path.name}: empty input") from None
    if not headers or any(not name for name in headers):
        raise ReconcileError(f"{path.name}: blank column name")
    if len(set(headers)) != len(headers):
        raise ReconcileError(f"{path.name}: duplicate column names")
    rows = []
    for number, raw in enumerate(it, start=2):
        values = tuple(_string(value) for value in raw)
        if not values or all(not value.strip() for value in values):
            continue
        if len(values) != len(headers):
            raise ReconcileError(
                f"{path.name}: row {number} has {len(values)} cells, expected {len(headers)}"
            )
        rows.append(Row(number, dict(zip(headers, values))))
    return Table(headers, tuple(rows))


def read_table(path: Path, sheet: str | None = None) -> Table:
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".csv":
        if sheet is not None:
            raise ReconcileError("Sheet selection is only valid for Excel inputs")
        with path.open(encoding="utf-8-sig", newline="") as file:
            return _table(csv.reader(file, strict=True), path)
    if suffix == ".xlsx":
        try:
            from openpyxl import load_workbook
        except ImportError:
            raise ReconcileError("Install Excel support: pip install 'sheetreconcile[excel]'") from None
        # Data-only reads cached results, which may be stale. Reject formula cells
        # instead of silently comparing cached or missing results.
        workbook = load_workbook(path, read_only=True, data_only=False)
        try:
            if sheet is not None and sheet not in workbook.sheetnames:
                raise ReconcileError(f"{path.name}: worksheet {sheet!r} not found")
            ws = workbook[sheet] if sheet is not None else workbook.active

            def records():
                for row in ws.iter_rows():
                    if any(cell.data_type == "f" for cell in row):
                        raise ReconcileError(
                            f"{path.name}: formula cells detected; export a values-only copy first"
                        )
                    yield tuple(cell.value for cell in row)

            return _table(records(), path)
        finally:
            workbook.close()
    raise ReconcileError("Supported formats: .csv and .xlsx; export legacy .xls to CSV first")


def _normalize(value: str, *, trim: bool, ignore_case: bool) -> str:
    if trim:
        value = value.strip()
    return value.casefold() if ignore_case else value


def _index(table: Table, keys: tuple[str, ...], *, trim: bool, ignore_case: bool):
    groups: dict[tuple[str, ...], list[Row]] = defaultdict(list)
    blanks = []
    for row in table.rows:
        key = tuple(_normalize(row.values[col], trim=trim, ignore_case=ignore_case) for col in keys)
        if any(not part.strip() for part in key):
            blanks.append(row)
        else:
            groups[key].append(row)
    return groups, blanks


def _decimal(value: str) -> Decimal:
    try:
        result = Decimal(value)
    except (InvalidOperation, ValueError):
        raise ReconcileError("Numeric comparison requires finite decimal values") from None
    if not result.is_finite():
        raise ReconcileError("Numeric comparison requires finite decimal values")
    return result


def _within_tolerance(left: Decimal, right: Decimal, tolerance: Decimal) -> bool:
    if tolerance.is_zero():
        return left == right

    # Compute a non-negative distance rounded toward +infinity, with enough
    # precision to represent the tolerance itself exactly. An exact distance
    # <= a representable tolerance remains <= it after upward rounding; a
    # larger distance cannot round down to the tolerance. This avoids false
    # matches when the caller's decimal context has limited precision, without
    # allocating a coefficient spanning arbitrarily distant exponents.
    context = Context(
        prec=max(28, len(tolerance.as_tuple().digits)),
        rounding=ROUND_CEILING, Emin=MIN_EMIN, Emax=MAX_EMAX,
        traps=[InvalidOperation],
    )
    return context.subtract(max(left, right), min(left, right)) <= tolerance


def compare(
    left: Table, right: Table, *, keys: tuple[str, ...],
    columns: tuple[str, ...] | None = None,
    numeric: tuple[str, ...] = (), tolerance: Decimal = Decimal("0"),
    trim: bool = False, ignore_case: bool = False,
) -> dict:
    if not keys or len(set(keys)) != len(keys):
        raise ReconcileError("Specify at least one unique key column")
    if not tolerance.is_finite() or tolerance < 0:
        raise ReconcileError("Tolerance must be a finite non-negative number")
    if tolerance and tolerance.adjusted() < MIN_EMIN:
        raise ReconcileError("Tolerance is too small for safe decimal comparison")
    for side, table in (("left", left), ("right", right)):
        missing = [key for key in keys if key not in table.headers]
        if missing:
            raise ReconcileError(f"{side}: missing key column(s): {', '.join(missing)}")
    left_only_columns = [col for col in left.headers if col not in right.headers]
    right_only_columns = [col for col in right.headers if col not in left.headers]
    if columns is None:
        columns = tuple(col for col in left.headers if col in right.headers and col not in keys)
    if not columns or len(set(columns)) != len(columns) or set(keys) & set(columns):
        raise ReconcileError("Specify at least one unique non-key comparison column")
    unknown = [col for col in columns if col not in left.headers or col not in right.headers]
    if unknown:
        raise ReconcileError(f"Comparison columns missing: {', '.join(unknown)}")
    if len(set(numeric)) != len(numeric) or not set(numeric) <= set(columns):
        raise ReconcileError("Numeric columns must be unique comparison columns")
    li, lb = _index(left, keys, trim=trim, ignore_case=ignore_case)
    ri, rb = _index(right, keys, trim=trim, ignore_case=ignore_case)
    result = {
        "key_columns": list(keys), "comparison_columns": list(columns),
        "schema": {"left_only_columns": left_only_columns, "right_only_columns": right_only_columns},
        "summary": {
            "left_rows": len(left.rows), "right_rows": len(right.rows),
            "matched": 0, "changed": 0, "left_only": 0, "right_only": 0,
            "duplicate_keys": 0, "blank_key_rows": len(lb) + len(rb),
        }, "findings": [],
    }
    findings = result["findings"]
    counts = result["summary"]
    for side, blank_rows in (("left", lb), ("right", rb)):
        for row in blank_rows:
            findings.append({"status": "blank_key", "side": side, "row": row.number})
    for key in sorted(set(li) | set(ri)):
        a, b = li.get(key, []), ri.get(key, [])
        item = {"key": list(key), "left_rows": [r.number for r in a], "right_rows": [r.number for r in b]}
        if len(a) > 1 or len(b) > 1:
            counts["duplicate_keys"] += 1
            findings.append({"status": "duplicate_key", **item})
            continue
        if not a or not b:
            status = "left_only" if a else "right_only"
            counts[status] += 1
            findings.append({"status": status, **item})
            continue
        changes = []
        for col in columns:
            x, y = a[0].values[col], b[0].values[col]
            if col in numeric:
                try:
                    # Validate each nonblank value, even when its peer is blank.
                    left_number = _decimal(x) if x.strip() else None
                    right_number = _decimal(y) if y.strip() else None
                    equal = left_number is None and right_number is None
                    if left_number is not None and right_number is not None:
                        equal = _within_tolerance(left_number, right_number, tolerance)
                except ReconcileError as exc:
                    raise ReconcileError(f"{col!r}, left row {a[0].number}, right row {b[0].number}: {exc}") from None
            else:
                equal = _normalize(x, trim=trim, ignore_case=ignore_case) == _normalize(y, trim=trim, ignore_case=ignore_case)
            if not equal:
                changes.append({"column": col, "left": x, "right": y})
        if changes:
            counts["changed"] += 1
            findings.append({"status": "changed", **item, "changes": changes})
        else:
            counts["matched"] += 1
    return result


def has_differences(report: dict) -> bool:
    s = report["summary"]
    return bool(any(s[k] for k in ("changed", "left_only", "right_only", "duplicate_keys", "blank_key_rows"))
                or any(report["schema"].values()))
