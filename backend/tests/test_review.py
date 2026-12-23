"""正文评审：规则检查（对照迁移前自测用例）、评审模型归一化、任务流与失效规则。"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app.model_config import ResolvedRole
from app.pipeline import review as review_pipeline
from app.pipeline.review import normalize_judge, run_review, run_rule_checks
from app.providers import llm
from tests.conftest import create_project, wait_job


@pytest.fixture(autouse=True)
def fast_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm, "RETRY_MULTIPLIER", 0.001)


def _fake_role() -> ResolvedRole:
    return ResolvedRole(
        role_name="reviewer",
        label="评审",
        provider_name="ark",
        provider_kind="openai",
        base_url="https://llm.test/v1",
        api_key="k",
        model="m-reviewer",
        api="chat",
    )


def _judge_payload(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "overall": 4,
        "dimensions": [
            {"key": "naturalness", "label": "自然度", "score": 4, "reason": "读起来顺"},
            {"key": "substance", "label": "信息量", "score": 3, "reason": "细节够"},
        ],
        "strengths": ["开头有画面感", "数据引用准确"],
        "issues": [
            {"quote": "原文片段", "problem": "略空", "suggestion": "补一个数字"},
        ],
        "summary": "整体不错",
    }
    data.update(overrides)
    return data


# ---------- 规则检查 ----------


RV_ARTICLE: dict[str, Any] = {
    "sections": [
        {
            "id": "s1",
            "heading": "一、测试：冒号标题",
            "sourceIndexes": [0],
            "markdown": (
                "## 一、测试：冒号标题\n\n"
                "综上所述，这是一个测试段落，内容比较长一些用来触发跨节检查的重复检测逻辑。\n\n"
                "但完整数据尚未公开，目前的结论仍取决于后续审计。"
            ),
        },
        {
            "id": "s2",
            "heading": "第二节",
            "sourceIndexes": [0],
            "markdown": (
                "## 第二节\n\n"
                "综上所述，这是一个测试段落，内容比较长一些用来触发跨节检查的重复检测逻辑。\n\n"
                "短段落[99]。"
            ),
        },
    ]
}


def test_rule_checks_on_problematic_article() -> None:
    rv = run_rule_checks(
        article=RV_ARTICLE,
        outline={"sections": [{"wordBudget": 20}, {"wordBudget": 20}]},
        research={"sources": [{"title": "来源"}]},
    )
    items = {x["key"]: x for x in rv["items"]}
    assert items["cliche"]["level"] == "warn" and items["cliche"]["count"] >= 2
    assert items["headings"]["level"] == "warn"
    assert items["endings"]["count"] == 1 and len(items["endings"]["examples"]) == 1
    assert items["duplication"]["level"] == "warn" and items["duplication"]["examples"]
    assert items["citations"]["count"] >= 1
    assert "99" in "".join(items["citations"]["examples"])
    assert rv["words"] > 0 and rv["paragraphs"] >= 3
    assert rv["warns"] == sum(1 for x in rv["items"] if x["level"] == "warn")
    # 两个章节都明显偏离 20 字预算 → warn
    assert items["budget"]["level"] == "warn" and items["budget"]["count"] == 2


def test_rule_checks_clean_article_has_no_warnings() -> None:
    clean = {
        "sections": [
            {
                "id": "s1",
                "heading": "干净的标题",
                "markdown": (
                    "## 干净的标题\n\n短句。\n\n"
                    "这里有一段更长一些的具体描述，包含了足够的信息和细节，让段落长短出现明显变化，"
                    "符合节奏要求[0]。\n\n"
                    "还有一个中等长度的段落，讲述另一件具体的事情，字数适中，不重复。"
                ),
            }
        ]
    }
    rv = run_rule_checks(
        article=clean,
        outline={"sections": [{"wordBudget": 80}]},
        research={"sources": [{"title": "来源"}]},
    )
    warns = [x["key"] for x in rv["items"] if x["level"] == "warn"]
    assert rv["warns"] == 0, warns


def test_rule_checks_variation_and_dashes() -> None:
    # 4 个长度几乎一样的段落 → 变异系数低于 0.3
    para = "这是一段长度完全相同的正文内容用来测试段落变化指标是否正常工作"
    article = {"sections": [{"id": "s1", "heading": "标题", "markdown": "\n\n".join([para] * 4)}]}
    rv = run_rule_checks(article=article)
    items = {x["key"]: x for x in rv["items"]}
    assert items["variation"]["level"] == "warn"
    assert items["variation"]["examples"] == []

    # 破折号：字数 > 300 且数量超过 ceil(words/400)
    long_text = ("字" * 400) + "——" + "——"
    article2 = {"sections": [{"id": "s1", "heading": "标题", "markdown": long_text}]}
    rv2 = run_rule_checks(article=article2)
    dashes = {x["key"]: x for x in rv2["items"]}["dashes"]
    assert dashes["level"] == "warn" and dashes["count"] == 2
    assert "约每 200 字一处" in dashes["detail"]

    rv3 = run_rule_checks(
        article={"sections": [{"id": "s1", "heading": "t", "markdown": "短文本"}]}
    )
    dashes3 = {x["key"]: x for x in rv3["items"]}["dashes"]
    assert dashes3["level"] == "ok" and "∞" in dashes3["detail"]


def test_rule_checks_citations_without_research_sources() -> None:
    rv = run_rule_checks(
        article={"sections": [{"id": "s1", "heading": "t", "markdown": "正文[5]。"}]}
    )
    cites = {x["key"]: x for x in rv["items"]}["citations"]
    # 没有资料列表时不做越界判断，但仍统计标注
    assert cites["count"] == 0
    assert "全文 [n] 标注 1 处" in cites["detail"]

    rv2 = run_rule_checks(
        article={
            "sections": [{"id": "s1", "heading": "t", "sourceIndexes": [0], "markdown": "正文。"}]
        },
        research={"sources": [{"title": "来源"}]},
    )
    cites2 = {x["key"]: x for x in rv2["items"]}["citations"]
    # sourceIndexes 只是参考素材编号，不强制正文标注，不再因分析段无引用报警
    assert cites2["level"] == "ok"
    assert cites2["count"] == 0
    assert not any("该引用资料但正文无标注" in e for e in cites2["examples"])


# ---------- 评审模型归一化 ----------


def test_normalize_judge_clamps_and_limits() -> None:
    data = {
        "overall": 9,
        "dimensions": [
            {"key": "a", "score": 0, "reason": "r"},
            {"key": "b", "score": "abc"},
            {"key": "c", "score": None},
            {"score": 4.6, "label": "无 key"},
            "junk",
        ],
        "strengths": ["s1", "s2", "s3", "s4", ""],
        "issues": [
            {"quote": "q", "problem": "p", "suggestion": "s"},
            {"quote": "", "problem": "", "suggestion": "ignored"},
            *({"problem": f"p{i}"} for i in range(6)),
        ],
        "summary": "总评",
    }
    out = normalize_judge(data)
    assert out["overall"] == 5
    assert [(d["key"], d["score"]) for d in out["dimensions"]] == [
        ("a", 1),
        ("b", 1),
        ("", 5),
    ]
    assert out["dimensions"][2]["label"] == "无 key"
    assert out["strengths"] == ["s1", "s2", "s3"]
    assert len(out["issues"]) == 5
    assert out["issues"][0] == {"quote": "q", "problem": "p", "suggestion": "s"}
    assert out["summary"] == "总评"

    empty = normalize_judge(None)
    assert empty == {
        "overall": 1,
        "dimensions": [],
        "strengths": [],
        "issues": [],
        "summary": "",
    }


# ---------- run_review ----------


async def test_run_review_requires_article() -> None:
    with pytest.raises(ValueError, match="还没有正文可评审"):
        await run_review({"sections": []})


async def test_run_review_without_reviewer_role(monkeypatch: pytest.MonkeyPatch) -> None:
    def _no_role(name: str) -> ResolvedRole:
        raise KeyError(name)

    monkeypatch.setattr(review_pipeline, "resolve_role", _no_role)
    article = {
        "title": "T",
        "markdown": "## 小标题\n\n正文内容。",
        "sections": [{"heading": "小标题", "markdown": "## 小标题\n\n正文内容。"}],
    }
    events: list[dict[str, Any]] = []
    out = await run_review(article, on_progress=events.append)
    assert out["judge"] is None
    assert out["model"] is None
    assert out["judgeError"] == "未配置 reviewer 角色（config/models.json）"
    assert out["rules"]["items"]
    assert out["note"]
    assert out["generatedAt"].endswith("Z")
    assert [e["stage"] for e in events] == ["rules", "judge"]


@respx.mock
async def test_run_review_with_judge_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(review_pipeline, "resolve_role", lambda name: _fake_role())
    monkeypatch.setattr(llm, "resolve_role", lambda name: _fake_role())
    route = respx.post("https://llm.test/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": "```json\n" + json.dumps(_judge_payload()) + "\n```"}}
                ],
                "usage": {"prompt_tokens": 100, "completion_tokens": 50},
            },
        )
    )
    article = {
        "title": "文章标题",
        "markdown": "## 第一节\n\n正文内容[0]。",
        "sections": [
            {"heading": "第一节", "markdown": "## 第一节\n\n正文内容[0]。", "sourceIndexes": [0]}
        ],
    }
    outline = {
        "title": "大纲标题",
        "angle": "角度",
        "tone": "克制",
        "sections": [{"heading": "第一节", "summary": "要点"}],
    }
    events: list[dict[str, Any]] = []

    out = await run_review(
        article, outline=outline, research={"sources": [{"title": "s"}]}, on_progress=events.append
    )

    assert out["model"] == {"role": "reviewer", "provider": "ark", "model": "m-reviewer"}
    assert out["judge"] is not None
    assert out["judge"]["overall"] == 4
    assert out["judge"]["summary"] == "整体不错"
    assert out["judgeError"] is None
    assert out["words"] == out["rules"]["words"]
    # 进度事件：规则 → 调用评审模型 → 完成
    assert [e["stage"] for e in events] == ["rules", "judge", "judge"]
    assert "m-reviewer" in events[1]["message"]

    body = json.loads(route.calls.last.request.content)
    prompt = body["messages"][-1]["content"]
    assert "大纲标题" in prompt and "核心角度：角度" in prompt
    assert "全文大纲：\n1. 第一节 —— 要点" in prompt
    assert "正文内容[0]" in prompt
    assert body["model"] == "m-reviewer"


@respx.mock
async def test_run_review_judge_failure_still_returns_rules(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(review_pipeline, "resolve_role", lambda name: _fake_role())
    monkeypatch.setattr(llm, "resolve_role", lambda name: _fake_role())
    respx.post("https://llm.test/v1/chat/completions").mock(
        return_value=httpx.Response(400, json={"error": {"message": "模型不存在"}})
    )
    article = {
        "title": "T",
        "markdown": "## 节\n\n正文。",
        "sections": [{"heading": "节", "markdown": "## 节\n\n正文。"}],
    }
    out = await run_review(article)
    assert out["judge"] is None
    assert out["judgeError"] == "模型不存在"
    assert out["rules"]["items"]


# ---------- 任务接口与失效规则 ----------


FAKE_REVIEW: dict[str, Any] = {
    "generatedAt": "2026-12-21T00:00:00.000Z",
    "words": 12,
    "model": {"role": "reviewer", "provider": "ark", "model": "m"},
    "rules": {"words": 12, "paragraphs": 1, "warns": 0, "items": []},
    "judge": {"overall": 4, "dimensions": [], "strengths": [], "issues": [], "summary": "好"},
    "judgeError": None,
    "note": "仅供参考",
}

ARTICLE: dict[str, Any] = {
    "title": "标题",
    "subtitle": "",
    "words": 12,
    "markdown": "## 节\n\n正文内容。",
    "sections": [{"id": "s1", "heading": "节", "markdown": "## 节\n\n正文内容。", "words": 6}],
}


def test_review_job_flow_and_invalidation(
    client: TestClient, register: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_outline(ctx: Any) -> dict[str, Any]:
        return {"title": "T", "subtitle": "", "sections": []}

    async def fake_content(ctx: Any) -> dict[str, Any]:
        return ARTICLE

    async def fake_review(
        article: Any, outline: Any = None, research: Any = None, on_progress: Any = None
    ) -> dict[str, Any]:
        return FAKE_REVIEW

    monkeypatch.setattr(review_pipeline, "run_review", fake_review)
    register("outline", fake_outline)
    register("content", fake_content)

    pid = create_project(client)["id"]

    # 没有正文不能评审
    res = client.post(f"/api/projects/{pid}/steps/review", json={})
    assert res.status_code == 400
    assert res.json()["error"]["message"] == "请先生成正文"

    # 先生成大纲，再生成正文
    res = client.post(f"/api/projects/{pid}/steps/outline", json={})
    wait_job(client, res.json()["job_id"], ("succeeded",))
    res = client.post(f"/api/projects/{pid}/steps/content", json={})
    assert res.status_code == 202, res.text
    wait_job(client, res.json()["job_id"], ("succeeded",))

    # 评审作为普通 job 运行，产物落库并出现在项目详情里
    res = client.post(f"/api/projects/{pid}/steps/review", json={})
    assert res.status_code == 202, res.text
    assert res.json()["job"]["step"] == "review"
    job = wait_job(client, res.json()["job_id"], ("succeeded",))
    assert job["result"]["artifactVersion"] == 1

    project = client.get(f"/api/projects/{pid}").json()["project"]
    assert project["review"] == FAKE_REVIEW
    # 评审不计入六步进度
    assert project["step"] == 2

    # 重新评审：版本递增，保留最新
    res = client.post(f"/api/projects/{pid}/steps/review", json={})
    wait_job(client, res.json()["job_id"], ("succeeded",))
    assert client.get(f"/api/projects/{pid}").json()["project"]["review"] == FAKE_REVIEW

    # 重做正文 → 基于旧正文的评审失效
    res = client.post(f"/api/projects/{pid}/steps/content", json={})
    wait_job(client, res.json()["job_id"], ("succeeded",))
    assert client.get(f"/api/projects/{pid}").json()["project"]["review"] is None

    # 评审产物仍可检索到历史版本（未被删除？content 重做时已清掉 review）
    res = client.post(f"/api/projects/{pid}/steps/review", json={})
    wait_job(client, res.json()["job_id"], ("succeeded",))
    assert client.get(f"/api/projects/{pid}").json()["project"]["review"] == FAKE_REVIEW


def test_saving_outline_clears_review(client: TestClient, register: Any) -> None:
    async def fake_outline(ctx: Any) -> dict[str, Any]:
        return {"title": "T", "subtitle": "", "sections": []}

    async def fake_content(ctx: Any) -> dict[str, Any]:
        return ARTICLE

    async def fake_review_handler(ctx: Any) -> dict[str, Any]:
        return FAKE_REVIEW

    register("outline", fake_outline)
    register("content", fake_content)
    register("review", fake_review_handler)
    pid = create_project(client)["id"]

    # 没有正文时不能评审
    assert client.post(f"/api/projects/{pid}/steps/review", json={}).status_code == 400

    res = client.post(f"/api/projects/{pid}/steps/outline", json={})
    wait_job(client, res.json()["job_id"], ("succeeded",))
    res = client.post(f"/api/projects/{pid}/steps/content", json={})
    wait_job(client, res.json()["job_id"], ("succeeded",))
    res = client.post(f"/api/projects/{pid}/steps/review", json={})
    wait_job(client, res.json()["job_id"], ("succeeded",))
    assert client.get(f"/api/projects/{pid}").json()["project"]["review"] == FAKE_REVIEW

    # 保存新大纲 → 正文与评审都失效
    outline = {
        "title": "T2",
        "subtitle": "",
        "angle": "",
        "audience": "",
        "tone": "",
        "targetWords": 1000,
        "sections": [
            {
                "id": "s1",
                "heading": "新第一节",
                "summary": "",
                "points": [],
                "sourceIndexes": [],
                "imageHint": "",
                "wordBudget": 500,
            }
        ],
    }
    res = client.put(f"/api/projects/{pid}/outline", json={"outline": outline})
    assert res.status_code == 200, res.text
    detail = res.json()["project"]
    assert detail["review"] is None
    assert detail["article"] is None
