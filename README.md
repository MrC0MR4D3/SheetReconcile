# SheetReconcile

A small, local-first command-line tool for comparing two CSV or Excel tables.
Useful for checking inventory exports, accounting reports, and other tabular
data where rows have a stable identifier. It **never modifies input files**.

## Quick start

Python 3.10+ is required. CSV comparison has no third-party runtime dependency.
From this repository:

```sh
python -m sheetreconcile examples/expected.csv examples/actual.csv --key item_id --numeric qty --output report.json
```

The example intentionally contains discrepancies. It reports changed values,
missing and additional records, duplicate identifiers and blank identifiers.
It does not guess which duplicate row is correct.

To install the command locally, run `python -m pip install .`.
For Excel support, run `python -m pip install ".[excel]"`; then:

```sh
sheetreconcile baseline.xlsx export.xlsx --key item_id --left-sheet Inventory --right-sheet Report --numeric qty --tolerance 0.01
```

Options:
- Repeat `--key` to use a composite key (e.g. item and location).
- Repeat `--column` to limit comparisons to selected non-key columns.
- Repeat `--numeric` to compare decimal values exactly or with `--tolerance`.
- `--trim` and `--ignore-case` opt in to normalization of keys and text.
- `--output` saves a JSON report only when that output file does not exist.
  Without it, the report goes to standard output.

Exit codes: 0 = match, 1 = differences found, 2 = input/configuration error.
Reports include source row numbers, column-level differences, schema differences
and summary counts. Duplicate-key groups and blank keys are separately
reported, not matched.

## Input requirements and limitations

Use comma-separated UTF-8 CSV (with or without BOM) or values-only XLSX files.
The first row must contain distinct non-empty column names. Use the same key
column names in both inputs. Keys are compared as text; for Excel, store IDs
with leading zeros as actual text, not numeric cells with display formatting.
Blank keys are flagged. Formula-containing Excel files are rejected rather than
relying on stale cached values; export a values-only copy. Legacy XLS files can
be exported to CSV. Only shared non-key columns are compared by default, but
missing columns still show as schema differences. No data is sent to a server.
Reports may include sensitive cell values; do not publish actual business data.

The tool is designed for ordinary file sizes and currently loads tables into
memory. This is an initial release, not an audited accounting system.

## Development

```sh
python -m unittest discover -s tests -v
```
Excel tests are skipped if openpyxl is unavailable. The example data is
fictional and is safe to share. Contributions are welcome: include a minimal
synthetic example, expected behavior, and a regression test with each fix.
Code was developed with AI assistance; maintainers should review and test
changes before publishing.

MIT licensed; see LICENSE.
