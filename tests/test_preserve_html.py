from aksharamd.compiler import Compiler


def test_multiple_terms_and_values_survive_once_in_order(tmp_path):
    path = tmp_path / "source.html"
    labels = ["Analyte", "Alias", "17 mg", "23 mg", "Control", "Negative"]
    path.write_text("<dl><dt>Analyte</dt><dt>Alias</dt><dd>17 mg</dd>"
                    "<dd>23 mg</dd><dt>Control</dt><dd>Negative</dd></dl>")
    ctx = Compiler(output_dir=str(tmp_path / "out")).compile(str(path))
    assert not ctx.validation.errors
    text = (tmp_path / "out" / "document.md").read_text(encoding="utf8")
    assert all(text.count(label) == 1 for label in labels)
    assert sorted(labels, key=text.index) == labels
