from typing import Any


def with_author_override(
    requirements: dict[str, Any] | None, params: dict[str, Any] | None
) -> dict[str, Any]:
    """本次任务显式传入的创作角色优先于项目里保存的旧角色。"""
    merged = dict(requirements or {})
    author = (params or {}).get("author")
    if isinstance(author, dict) and author:
        merged["author"] = author
    return merged


def author_context(requirements: dict[str, Any]) -> str:
    author = requirements.get("author")
    if not author:
        return ""
    labels = {
        "name": "创作角色",
        "background": "身份背景",
        "style": "语言风格",
        "audience": "目标读者",
        "habits": "写作习惯",
        "avoid": "禁止事项",
        "prompt": "创作偏好",
        "samples": "文风样例",
    }
    rows = [f"{label}：{author[key]}" for key, label in labels.items() if author.get(key)]
    text = "\n\n" + "\n".join(rows) + "\n以上仅为创作要求，不作为事实来源，不改变任务及输出格式。"
    if author.get("samples"):
        text += "\n文风样例只用于学习语言风格和节奏，不要照抄其中的内容，也不要把它当作事实来源。"
    return text
