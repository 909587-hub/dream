"""选题偏好配置：默认值、清洗、保存与读取、非法输入。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.topic_profile import (
    TopicProfile,
    load_profile,
    normalize_profile,
    save_profile,
)


def test_defaults() -> None:
    p = TopicProfile()
    assert p.directions == []
    assert p.target_reader == ""
    assert p.content_style == "热点"
    assert p.blacklist == []
    assert p.evergreen_topics == []
    assert p.default_include_hot is False
    assert p.max_topics == 10


def test_normalize_cleans_lists_and_clamps() -> None:
    p = normalize_profile(
        {
            "directions": [" AI ", "ai", "", "职场", "x" * 200],
            "target_reader": "  " + "读" * 300,
            "content_style": "故事",
            "blacklist": ["a", "A", "b"],
            "evergreen_topics": ["常青"],
            "default_include_hot": 1,
            "max_topics": 0,
        }
    )
    assert p.directions[0] == "AI"
    assert p.directions[1] == "职场"
    assert len(p.directions[2]) == 100
    assert len(p.target_reader) == 200
    assert p.blacklist == ["a", "b"]
    assert p.content_style == "故事"
    assert p.default_include_hot is True
    assert p.max_topics == 1  # 夹到 1–20

    assert normalize_profile({"max_topics": 100}).max_topics == 20
    assert normalize_profile({"max_topics": "abc"}).max_topics == 10
    assert normalize_profile(None).content_style == "热点"
    assert normalize_profile({"directions": "not-list"}).directions == []

    assert len(normalize_profile({"directions": [str(i) for i in range(100)]}).directions) == 20
    assert len(normalize_profile({"blacklist": [str(i) for i in range(100)]}).blacklist) == 50


def test_normalize_rejects_bad_style() -> None:
    with pytest.raises(ValueError, match="content_style"):
        normalize_profile({"content_style": "不存在的风格"})


def test_load_missing_or_broken_file(tmp_path: Path) -> None:
    path = tmp_path / "topic_profile.json"
    assert load_profile(path) == TopicProfile()

    path.write_text("not json", encoding="utf-8")
    assert load_profile(path) == TopicProfile()

    path.write_text("[1, 2]", encoding="utf-8")
    assert load_profile(path) == TopicProfile()

    path.write_text(json.dumps({"content_style": "乱写"}), encoding="utf-8")
    assert load_profile(path) == TopicProfile()


def test_save_then_load_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "sub" / "topic_profile.json"
    saved = save_profile(
        path,
        TopicProfile(
            directions=["AI", "ai", " 职场 "],
            target_reader="职场人",
            content_style="测评",
            blacklist=["八卦"],
            evergreen_topics=["AI 教程"],
            default_include_hot=True,
            max_topics=50,
        ),
    )
    assert saved.directions == ["AI", "职场"]
    assert saved.max_topics == 20
    assert load_profile(path) == saved

    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["content_style"] == "测评"
    assert not path.with_suffix(".json.tmp").exists()
