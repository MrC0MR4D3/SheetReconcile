import csv
import json
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal, localcontext
from pathlib import Path

from sheetreconcile.core import ReconcileError, compare, has_differences, read_table


class ReconcileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, name, records):
        p = self.root / name
        with p.open("w", encoding="utf-8-sig", newline="") as f:
            csv.writer(f).writerows(records)
        return p

    def tables(self, a, b):
        return read_table(self.write("a.csv", a)), read_table(self.write("b.csv", b))

    def test_order_independent_and_unicode(self):
        a, b = self.tables(
            [["id", "name"], ["002", "বাংলা"], ["001", "A"]],
            [["name", "id"], ["A", "001"], ["বাংলা", "002"]],
        )
        report = compare(a, b, keys=("id",))
        self.assertEqual(report["summary"]["matched"], 2)
        self.assertFalse(has_differences(report))

    def test_missing_new_changed_duplicates_blank(self):
        a, b = self.tables(
            [["id", "qty"], ["1", "2"], ["2", "3"], ["4", "7"], ["5", "9"]],
            [["id", "qty"], ["1", "4"], ["2", "3"], ["3", "7"], ["4", "7"], ["4", "8"], ["", "5"]],
        )
        report = compare(a, b, keys=("id",))
        self.assertEqual(report["summary"], dict(left_rows=4, right_rows=6,
            matched=1, changed=1, left_only=1, right_only=1, duplicate_keys=1, blank_key_rows=1))
        changed = next(x for x in report["findings"] if x["status"] == "changed")
        self.assertEqual(changed["changes"], [{"column": "qty", "left": "2", "right": "4"}])
        self.assertTrue(has_differences(report))

    def test_duplicate_in_left_not_arbitrarily_matched(self):
        a, b = self.tables([["id", "qty"], ["A", "1"], ["A", "2"]], [["id", "qty"], ["A", "1"]])
        report = compare(a, b, keys=("id",))
        self.assertEqual(report["summary"]["matched"], 0)
        self.assertEqual(report["findings"][0]["left_rows"], [2, 3])

    def test_composite_key_and_leading_zero(self):
        a, b = self.tables([["id", "site", "qty"], ["001", "A", "1"], ["001", "B", "2"]],
                           [["id", "site", "qty"], ["001", "B", "2"], ["1", "A", "1"]])
        report = compare(a, b, keys=("id", "site"))
        self.assertEqual(report["summary"]["matched"], 1)
        self.assertEqual(report["summary"]["left_only"], 1)
        self.assertEqual(report["summary"]["right_only"], 1)

    def test_tolerance(self):
        a, b = self.tables([["id", "qty"], ["1", "1.10"]], [["id", "qty"], ["1", "1.11"]])
        self.assertFalse(has_differences(compare(a, b, keys=("id",), numeric=("qty",), tolerance=Decimal(".01"))))
        self.assertTrue(has_differences(compare(a, b, keys=("id",), numeric=("qty",), tolerance=Decimal(".001"))))

    def test_tolerance_does_not_round_down_to_a_false_match(self):
        a, b = self.tables([["id", "qty"], ["1", "0"]],
                           [["id", "qty"], ["1", "1.00000000000000000000000000001"]])
        for left, right in ((a, b), (b, a)):
            with localcontext() as context:
                context.prec = 2
                report = compare(left, right, keys=("id",), numeric=("qty",),
                                 tolerance=Decimal("1"))
            self.assertEqual(report["summary"]["changed"], 1)

    def test_high_precision_tolerance_boundary(self):
        a, b = self.tables([["id", "qty"], ["1", "-1.00000000000000000000000000001"]],
                           [["id", "qty"], ["1", "0"]])
        for tolerance, matched in (
            ("1.00000000000000000000000000001", True),
            ("1.00000000000000000000000000000", False),
            ("1.00000000000000000000000000002", True),
        ):
            with localcontext() as context:
                context.prec = 2
                report = compare(a, b, keys=("id",), numeric=("qty",),
                                 tolerance=Decimal(tolerance))
            self.assertEqual(not has_differences(report), matched)

    def test_large_numeric_exponent_does_not_overflow_default_context(self):
        a, b = self.tables([["id", "qty"], ["1", "1E+1000000"]],
                           [["id", "qty"], ["1", "0"]])
        self.assertTrue(has_differences(compare(
            a, b, keys=("id",), numeric=("qty",), tolerance=Decimal("1")
        )))
        self.assertFalse(has_differences(compare(
            a, b, keys=("id",), numeric=("qty",), tolerance=Decimal("1E+1000000")
        )))

    def test_cli_high_precision_difference_exit_code(self):
        a = self.write("a.csv", [["id", "qty"], ["1", "0"]])
        b = self.write("b.csv", [["id", "qty"], ["1", "1.00000000000000000000000000001"]])
        result = subprocess.run(
            [sys.executable, "-m", "sheetreconcile", str(a), str(b), "--key",
             "id", "--numeric", "qty", "--tolerance", "1"], capture_output=True
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)["summary"]["changed"], 1)

    def test_invalid_numeric(self):
        for value in ("NaN", "Infinity", "oops"):
            a, b = self.tables([["id", "qty"], ["1", value]], [["id", "qty"], ["1", value]])
            with self.assertRaises(ReconcileError):
                compare(a, b, keys=("id",), numeric=("qty",))

    def test_one_blank_numeric_cell_and_invalid(self):
        a, b = self.tables([["id", "qty"], ["1", ""]], [["id", "qty"], ["1", "bad"]])
        with self.assertRaises(ReconcileError):
            compare(a, b, keys=("id",), numeric=("qty",))

    def test_text_normalization_opt_in(self):
        a, b = self.tables([["id", "name"], [" A ", "HELLO "]], [["id", "name"], ["a", "hello"]])
        self.assertFalse(has_differences(compare(a, b, keys=("id",), trim=True, ignore_case=True)))
        self.assertTrue(has_differences(compare(a, b, keys=("id",))))

    def test_normalized_key_duplicates(self):
        a, b = self.tables([["id", "name"], ["A", "one"], ["a", "two"]], [["id", "name"], ["a", "one"]])
        self.assertEqual(compare(a, b, keys=("id",), ignore_case=True)["summary"]["duplicate_keys"], 1)

    def test_schema_difference(self):
        a, b = self.tables([["id", "qty", "note"], ["1", "1", "hi"]], [["id", "qty"], ["1", "1"]])
        report = compare(a, b, keys=("id",))
        self.assertEqual(report["schema"]["left_only_columns"], ["note"])
        self.assertTrue(has_differences(report))

    def test_selected_columns(self):
        a, b = self.tables([["id", "qty", "note"], ["1", "1", "a"]], [["id", "qty", "note"], ["1", "1", "b"]])
        self.assertFalse(has_differences(compare(a, b, keys=("id",), columns=("qty",))))

    def test_missing_key_error(self):
        a, b = self.tables([["id", "qty"], ["1", "1"]], [["other", "qty"], ["1", "1"]])
        with self.assertRaises(ReconcileError):
            compare(a, b, keys=("id",))

    def test_duplicate_header(self):
        with self.assertRaises(ReconcileError):
            read_table(self.write("a.csv", [["id", "id"], ["1", "2"]]))

    def test_ragged_row(self):
        with self.assertRaises(ReconcileError):
            read_table(self.write("a.csv", [["id", "qty"], ["1"]]))

    def test_empty_input(self):
        with self.assertRaises(ReconcileError):
            read_table(self.write("a.csv", []))

    def test_cli_non_destructive_and_exit_codes(self):
        a = self.write("a.csv", [["id", "qty"], ["1", "1"]])
        b = self.write("b.csv", [["id", "qty"], ["1", "2"]])
        before = a.read_bytes(), b.read_bytes()
        args = [sys.executable, "-m", "sheetreconcile", str(a), str(b), "--key", "id"]
        out = self.root / "report.json"
        r = subprocess.run(args + ["--output", str(out)], capture_output=True)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(json.loads(out.read_text())["summary"]["changed"], 1)
        old_report = out.read_bytes()
        self.assertEqual(subprocess.run(args + ["--output", str(out)], capture_output=True).returncode, 2)
        self.assertEqual(out.read_bytes(), old_report)
        self.assertEqual(subprocess.run(args + ["--output", str(a)], capture_output=True).returncode, 2)
        self.assertEqual((a.read_bytes(), b.read_bytes()), before)
        self.assertEqual(subprocess.run([sys.executable, "-m", "sheetreconcile", str(a), str(a), "--key", "id"], capture_output=True).returncode, 0)

    def test_xlsx_values_only_and_sheet_selection(self):
        try:
            from openpyxl import Workbook
        except ImportError:
            self.skipTest("Excel support not installed")
        p = self.root / "source.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "Inventory"
        ws.append(["id", "qty"])
        ws.append(["001", 10])
        wb.create_sheet("Other").append(["x"])
        wb.save(p)
        self.assertEqual(read_table(p, "Inventory").rows[0].values, {"id": "001", "qty": "10"})
        with self.assertRaises(ReconcileError):
            read_table(p, "Unknown")

    def test_xlsx_formula_rejected(self):
        try:
            from openpyxl import Workbook
        except ImportError:
            self.skipTest("Excel support not installed")
        p = self.root / "formula.xlsx"
        wb = Workbook()
        wb.active.append(["id", "qty"])
        wb.active.append(["001", "=3+4"])
        wb.save(p)
        with self.assertRaisesRegex(ReconcileError, "formula"):
            read_table(p)


if __name__ == "__main__":
    unittest.main()
