"""Cell clipping applies to normalized values in the actual preview."""

import json
from pathlib import Path

import pytest

from aksharamd.compiler import Compiler


@pytest.mark.parametrize("suffix,sep", [("csv", ","), ("tsv", "\t")])
@pytest.mark.parametrize("size", [79, 80, 81])
def test_normalized_cells(tmp_path, suffix, sep, size):
    source = tmp_path / f"input.{suffix}"
    value = "PRIVATE\n".ljust(size, "x")
    row = sep.join([f'"  {value}  "'] * 2 + ["small"] * 18 + ["z" * 90])
    source.write_bytes(("col\n" + row).encode("utf-8"))
    ctx = Compiler(output_dir=str(tmp_path / "out")).compile(str(source))
    assert not ctx.validation.errors
    (table,) = [b.table_data for b in ctx.document.blocks if b.table_data]
    expected = value.replace("\n", " ")[:80] + ("\u2026" if size > 80 else "")
    assert [c.text for c in table.cells if c.row == 1 and c.column < 2] == [expected, expected]
    issues = json.loads((Path(ctx.output_dir) / "validation.json").read_text(encoding="utf8"))["issues"]
    warnings = [i for i in issues if i["code"] == "W_CSV_CELL_LIMIT"]
    assert ctx.manifest.warning_codes.count("W_CSV_CELL_LIMIT") == len(warnings)
    if size <= 80:
        assert not warnings
        return
    (warning,) = warnings
    assert "PRIVATE" not in json.dumps(warning)
    assert warning["message"] in ctx.manifest.warnings
    assert warning["metadata"] == {
        "parser": "csv_parser",
        "character_limit": 80,
        "clipped_cell_count": 2,
        "warning_maturity": "candidate",
    }
