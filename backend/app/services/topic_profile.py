"""选题偏好（账号定位）：单用户本地配置，存 `data/topic_profile.json`。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

CONTENT_STYLES = ("热点", "干货", "故事", "情绪", "测评", "观点")
MAX_ITEM_LENGTH = 100
LIMITS = {"directions": 20, "blacklist": 50, "evergreen_topics": 20}


class TopicProfile(BaseModel):
    directions: list[str] = Field(default_factory=list)  # 关注领域，如 ["AI", "职场"]
    target_reader: str = ""  # 目标读者
    content_style: str = "热点"  # 热点 / 干货 / 故事 / 情绪 / 测评 / 观点
    blacklist: list[str] = Field(default_factory=list)  # 黑名单关键词，命中直接淘汰
    evergreen_topics: list[str] = Field(default_factory=list)  # 常青选题方向
    default_include_hot: bool = False  # 是否默认参考全网热榜
    max_topics: int = 10  # 每次最多返回多少条


def _clean_list(values: Any, limit: int) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for v in values if isinstance(values, list) else []:
        s = str(v).strip()[:MAX_ITEM_LENGTH]
        if not s or s.lower() in seen:
            continue
        seen.add(s.lower())
        out.append(s)
        if len(out) >= limit:
            break
    return out


def normalize_profile(data: dict[str, Any] | None) -> TopicProfile:
    """清洗并校验偏好；非法 `content_style` 抛 ValueError（接口层转 400）。"""
    data = data or {}
    style = str(data.get("content_style") or "热点").strip() or "热点"
    if style not in CONTENT_STYLES:
        raise ValueError(f"content_style 只能是：{' / '.join(CONTENT_STYLES)}")
    raw_max = data.get("max_topics")
    if raw_max is None or raw_max == "":
        max_topics = 10
    else:
        try:
            max_topics = int(raw_max)
        except (TypeError, ValueError):
            max_topics = 10
    max_topics = max(1, min(20, max_topics))
    return TopicProfile(
        directions=_clean_list(data.get("directions"), LIMITS["directions"]),
        target_reader=str(data.get("target_reader") or "").strip()[:200],
        content_style=style,
        blacklist=_clean_list(data.get("blacklist"), LIMITS["blacklist"]),
        evergreen_topics=_clean_list(data.get("evergreen_topics"), LIMITS["evergreen_topics"]),
        default_include_hot=bool(data.get("default_include_hot") or False),
        max_topics=max_topics,
    )


def load_profile(path: Path) -> TopicProfile:
    """读取偏好；文件不存在或损坏时返回默认配置。"""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return TopicProfile()
    if not isinstance(raw, dict):
        return TopicProfile()
    try:
        return normalize_profile(raw)
    except ValueError:
        return TopicProfile()


def save_profile(path: Path, profile: TopicProfile) -> TopicProfile:
    """写临时文件 + 原子替换，返回清洗后的实际保存值。"""
    clean = normalize_profile(profile.model_dump())
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(clean.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return clean
