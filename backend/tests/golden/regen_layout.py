#!/usr/bin/env python
"""重新生成 golden.json 里 layout 的 expected。

排版输出是有意改动时才跑这个脚本，并且务必先 review `git diff` 确认每一处差异都是预期内的
——基准的意义就在于让无意的改动暴露出来。只覆盖 layout，其余三组（normalize_outline /
count_words / image_size）是迁移前 Node 实现的原始基准，不要重新生成。

    cd backend && .venv/bin/python tests/golden/regen_layout.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.pipeline import layout  # noqa: E402

GOLDEN = Path(__file__).parent / "golden.json"


def main() -> None:
    data = json.loads(GOLDEN.read_text(encoding="utf-8"))
    for case in data["layout"].values():
        inp = case["input"]
        case["expected"] = layout.run_layout(
            inp["article"],
            inp.get("illustrations"),
            inp.get("research"),
            inp.get("cover"),
            inp.get("options"),
        )
    GOLDEN.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已重新生成 {len(data['layout'])} 个 layout 基准：{', '.join(data['layout'])}")


if __name__ == "__main__":
    main()
