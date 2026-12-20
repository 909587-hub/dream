"""与旧 Node 实现的黄金基准逐字对比。"""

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
