"""Verify native wrapped titles in the delivered Markdown and JSON."""

import json

import pymupdf

from aksharamd.compiler import Compiler


def test_wrapped_bold_title_stays_one_heading(tmp_path):
    source = tmp_path / "notice.pdf"
    title = "Public Meeting of the National Volcano Early Warning System Advisory Committee"
    body = "The committee will take comments on the proposed agenda."
    bold_prose = "The agenda and further details are available to the public."
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((72, 60), "[DOCKET-001]", fontname="hebo", fontsize=8)
        page.insert_textbox(
            (72, 75, 260, 120),
            "Public Meeting of the National Volcano\nEarly Warning System Advisory\nCommittee",
            fontname="hebo",
            fontsize=9,
        )
        page.insert_text((72, 139), body, fontsize=9)
        page.insert_textbox(
            (72, 155, 260, 199),
            "The agenda and further details are\navailable to the public.",
            fontname="hebo",
            fontsize=9,
        )
        page.insert_text((72, 218), "Written submissions close at noon.", fontsize=9)
        page.insert_textbox(
            (72, 240, 310, 282),
            "The field office is responsible for operations in\nNew Mexico",
            fontname="hebo",
            fontsize=9,
        )
        pdf.save(source)

    output = tmp_path / "converted"
    Compiler(output_dir=str(output), safe_mode=True).compile(str(source))
    markdown = (output / "document.md").read_text(encoding="utf-8")
    blocks = json.loads((output / "document.json").read_text(encoding="utf-8"))["blocks"]

    markdown_headings = [line.lstrip("# ") for line in markdown.splitlines() if line.startswith("#")]
    assert markdown_headings.count(title) == 1
    assert "Committee" not in markdown_headings
    assert not any(line.startswith("The field office") for line in markdown_headings)
    headings = [block for block in blocks if block["type"] == "heading"]
    assert [(block["page"], block["content"]) for block in headings if block["content"] == title] == [(1, title)]
    assert not any(block["content"].startswith("The field office") for block in headings)
    assert any(body in block["content"] for block in blocks if block["type"] == "paragraph")
    assert any(bold_prose in block["content"] for block in blocks if block["type"] == "paragraph")
