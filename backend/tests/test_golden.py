"""黄金基准逐字对比。

`normalize_outline` / `count_words` / `image_size` 仍是迁移前 Node 实现产出的原始基准，
用来保证迁移没有改变行为。`layout` 的基准已在 587bf61 按产品需要重新生成（移除标题下方
的字数行、新增目录与关注引导样式、输出回显 options、四个开关统一改为「不勾选即不显示」），
此后它守的是「排版输出不被无意改动」，不再是与 Node 实现的一致性。

改排版输出时，确认差异符合预期后用 `tests/golden/regen_layout.py` 重新生成基准。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.pipeline import content, layout, outline
from app.providers import scrape

GOLDEN = json.loads((Path(__file__).parent / "golden" / "golden.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", list(GOLDEN["layout"].keys()))
def test_layout_matches_golden(case: str) -> None:
    inp = GOLDEN["layout"][case]["input"]
    expected = GOLDEN["layout"][case]["expected"]
    got = layout.run_layout(
        inp["article"],
        inp.get("illustrations"),
        inp.get("research"),
        inp.get("cover"),
        inp.get("options"),
    )
    assert got == expected


async def test_normalize_outline_matches_golden() -> None:
    case = GOLDEN["normalize_outline"]
    got = await outline.normalize_outline(case["input"])
    assert got == case["expected"]


@pytest.mark.parametrize("case", GOLDEN["count_words"], ids=lambda c: c["input"][:16])
def test_count_words_matches_golden(case: dict) -> None:
    assert content.count_words(case["input"]) == case["expected"]


@pytest.mark.parametrize("case", GOLDEN["image_size"], ids=lambda c: c["name"])
def test_image_size_matches_golden(case: dict) -> None:
    assert scrape.image_size(bytes.fromhex(case["hex"])) == case["expected"]
