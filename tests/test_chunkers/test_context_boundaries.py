"""Interactions between repeated context and worksheet or merged-label provenance."""
import warnings

import openpyxl
import pytest

from aksharamd.compiler import Compiler


@pytest.mark.parametrize("span", [3, 4, 5])
def test_keep_sample_with_all_readings(tmp_path, span):
    path = tmp_path / "cohort.html"
    caption = "Plasma concentrations (ng/mL) of compound X by cohort and time point, mean +/- SD"
    rows = []
    for i in range(300):
        label = f'<td rowspan="{span}">S{i:03}</td>' if i % span == 0 else ""
        rows.append(f"<tr>{label}<td>-{i}</td></tr>")
    path.write_text(
        f"<table><caption>{caption}</caption><tr><th>Sample</th><th>Dose</th></tr>"
        + "".join(rows) + "</table>", encoding="utf8",
    )
    _, ctx = Compiler(output_dir=str(tmp_path / "out"), chunk_size=512, chunk_overlap=0).compile_to_string(str(path))
    chunks = [c for c in ctx.chunks if c.metadata.get("content_type") == "table_chunk"]
    assert len(chunks) > 1
    expected = 0
    for c in chunks:
        assert caption in c.content and c.token_count <= 512
        for line in c.content.splitlines():
            if "| -" in line and not line.startswith("| ---"):
                assert f"| -{expected} |" in line
                assert f"S{expected - expected % span:03}" in c.content
                expected += 1
    assert expected == 300


@pytest.mark.parametrize("length", [31, 32, 8000])
def test_bound_copied_sheet_names(tmp_path, length):
    src = tmp_path / "sheet.xlsx"
    book = openpyxl.Workbook()
    title = "S" * length
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Title is more than 31 characters.*")
        book.active.title = title
    book.active.append(["Sample", "Dose", "Unit"])
    for i in range(100):
        book.active.append([f"ID{i}", -i, "mg"])
    book.save(src)
    book.close()
    _, ctx = Compiler(output_dir=str(tmp_path / "out"), chunk_size=100, chunk_overlap=0).compile_to_string(str(src))
    assert not ctx.validation.errors
    assert ctx.document.blocks[0].content == title
    chunks = [c for c in ctx.chunks if c.metadata.get("content_type") == "table_chunk"]
    assert len(chunks) > 1
    for c in chunks:
        if length <= 31:
            assert c.metadata["sheet"] == title
        else:
            assert "sheet" not in c.metadata and c.metadata["sheet_name_omitted"]
