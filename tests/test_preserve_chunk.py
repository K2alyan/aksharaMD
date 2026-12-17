from aksharamd.compiler import Compiler
from aksharamd.plugins.chunkers.semantic import SemanticChunker


def test_over_budget_keeps_source_and_identifies_target(tmp_path):
    path = tmp_path / "large.txt"
    body = "Calibration reading 19.3 mg " * 500 + "End marker."
    path.write_text(body)
    ctx = Compiler(output_dir=str(tmp_path / "out")).compile(str(path))
    (chunk,) = SemanticChunker(max_tokens=512).execute(ctx).chunks
    assert chunk.token_count > 512
    assert chunk.content.strip() == body
    assert chunk.block_ids == [b.id for b in ctx.document.blocks]
    assert chunk.metadata["over_budget"] is True
    assert chunk.metadata["budget_tokens"] == 512
    (exact,) = SemanticChunker(max_tokens=chunk.token_count).execute(ctx).chunks
    assert exact.id == chunk.id
    assert "over_budget" not in exact.metadata
