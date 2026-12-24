"""创作角色：文风样例注入提示词。"""

from __future__ import annotations

from app.pipeline import author as author_pipeline


def test_author_context_includes_samples_note() -> None:
    text = author_pipeline.author_context({"author": {"name": "主笔", "samples": "一段范文"}})
    assert "文风样例：一段范文" in text
    assert "不要照抄" in text
    assert "不作为事实来源" in text

    no_samples = author_pipeline.author_context({"author": {"name": "主笔"}})
    assert "文风样例" not in no_samples
