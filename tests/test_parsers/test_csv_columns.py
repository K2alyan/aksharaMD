"""Measure parsed fields only within rows included in the preview."""

import json
from pathlib import Path

import pytest

from aksharamd.compiler import Compiler


@pytest.mark.parametrize("suffix,sep", [("csv", ","), ("tsv", "\t")])
@pytest.mark.parametrize("width", [19, 20, 23])
def test_ragged_columns(tmp_path, suffix, sep, width):
    source = tmp_path / f"input.{suffix}"
    row = sep.join(["value"] * min(width, 20) + ["PRIVATE"] * max(0, width - 20))
    source.write_text("name\n" + row + "\n" + row, encoding="utf-8")
    ctx = Compiler(output_dir=str(tmp_path / "out")).compile(str(source))
    assert not ctx.validation.errors
    (table,) = [b.table_data for b in ctx.document.blocks if b.table_data]
    assert table.column_count == min(width, 20)
    assert all("PRIVATE" not in cell.text for cell in table.cells)
    issues = json.loads((Path(ctx.output_dir) / "validation.json").read_text(encoding="utf8"))["issues"]
    warnings = [i for i in issues if i["code"] == "W_CSV_COLUMN_LIMIT"]
    assert ctx.manifest.warning_codes.count("W_CSV_COLUMN_LIMIT") == len(warnings)
    if width <= 20:
        assert not warnings
        return
    (warning,) = warnings
    assert "PRIVATE" not in json.dumps(warning)
    assert warning["message"] in ctx.manifest.warnings
    assert warning["metadata"] == {
        "parser": "csv_parser",
        "column_limit": 20,
        "affected_row_count": 2,
        "omitted_field_count": 6,
        "warning_maturity": "candidate",
    }


def test_only_omitted_row_is_wide(tmp_path):
    source = tmp_path / "input.csv"
    source.write_text("a,b\n" * 501 + "x," * 22 + "last", encoding="utf-8")
    ctx = Compiler(output_dir=str(tmp_path / "out")).compile(str(source))
    assert not ctx.validation.errors
    assert "W_CSV_COLUMN_LIMIT" not in ctx.manifest.warning_codes
    (table,) = [b.table_data for b in ctx.document.blocks if b.table_data]
    assert table.metadata["omitted_rows"] == 1
