"""Skill 运行快照测试：每次任务实际提交的输入、提示词、模型与产物版本都会落库。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import create_project, wait_job

BRIEF = {
    "genre": "事件解读",
    "theme": "AI 芯片",
    "hook": "从财报切入",
    "question": "价格战怎么打起来的",
    "thesis": "成本结构决定降价空间",
    "audience": "公众号读者",
    "avoid": "写成股评",
    "takeaway": "看懂算力成本",
}

RESEARCH = {"topic": "AI 芯片", "sources": [], "digest": None, "degraded": True, "note": ""}
OUTLINE = {"title": "算力账本", "sections": []}


def _start(
    client: TestClient, register: Any, pid: str, step: str, handler: Any, params: dict | None = None
) -> str:
    register(step, handler)
    res = client.post(f"/api/projects/{pid}/steps/{step}", json=params or {})
    assert res.status_code == 202, res.text
    return res.json()["job_id"]


def _runs(
    client: TestClient, pid: str, skill: str | None = None, limit: int = 5
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"limit": limit}
    if skill is not None:
        params["skill"] = skill
    res = client.get(f"/api/projects/{pid}/skill-runs", params=params)
    assert res.status_code == 200, res.text
    return res.json()["runs"]


def test_successful_job_saves_full_skill_snapshot(client: TestClient, register: Any) -> None:
    res = client.post("/api/projects", json={"topic": "AI 芯片", "notes": "偏技术"})
    assert res.status_code == 200, res.text
    pid = res.json()["project"]["id"]

    async def research_handler(_ctx: Any) -> dict[str, Any]:
        return RESEARCH

    job_id = _start(client, register, pid, "research", research_handler, {"brief": BRIEF})
    wait_job(client, job_id, ("succeeded",))

    runs = _runs(client, pid, "research")
    assert len(runs) == 1
    run = runs[0]
    assert run["jobId"] == job_id
    assert run["skill"] == "research"
    assert run["status"] == "succeeded"
    assert run["artifactVersion"] == 1
    assert run["skillVersion"] == "1.3.0"
    assert run["error"] is None
    assert run["startedAt"] and run["finishedAt"]
    assert run["params"]["brief"]["theme"] == "AI 芯片"

    snapshot = run["snapshot"]
    assert snapshot["skill"]["key"] == "research"
    assert snapshot["ready"] is True
    assert [c["key"] for c in snapshot["calls"]] == ["angles", "search", "digest"]
    assert "已确认的创作方向" in snapshot["calls"][0]["prompt"]
    assert "AI 芯片" in snapshot["calls"][0]["prompt"]
    assert snapshot["calls"][0]["provider"] and snapshot["calls"][0]["model"]
    assert "api_key" not in str(snapshot).lower() and "apikey" not in str(snapshot).lower()
    inputs = {i["key"]: i for i in snapshot["inputs"]}
    assert inputs["topic"]["value"] == "AI 芯片"
    assert inputs["brief"]["present"] is True


def test_failed_job_marks_run_failed_with_error(client: TestClient, register: Any) -> None:
    p = create_project(client, topic="会失败的选题")
    pid = p["id"]

    async def boom(_ctx: Any) -> dict[str, Any]:
        raise RuntimeError("模型调用失败")

    job_id = _start(client, register, pid, "outline", boom)
    job = wait_job(client, job_id, ("failed",))
    assert "模型调用失败" in (job["error"] or "")

    runs = _runs(client, pid, "outline")
    assert len(runs) == 1
    run = runs[0]
    assert run["status"] == "failed"
    assert run["artifactVersion"] is None
    assert "模型调用失败" in run["error"]
    assert run["snapshot"]["skill"]["key"] == "outline"
    assert run["snapshot"]["calls"][0]["key"] == "outline"


def test_runs_are_filtered_and_ordered_newest_first(client: TestClient, register: Any) -> None:
    p = create_project(client, topic="AI 芯片")
    pid = p["id"]

    async def one(_ctx: Any) -> dict[str, Any]:
        return {"title": "第一版大纲", "sections": []}

    async def two(_ctx: Any) -> dict[str, Any]:
        return {"title": "第二版大纲", "sections": []}

    async def research_handler(_ctx: Any) -> dict[str, Any]:
        return RESEARCH

    j1 = _start(client, register, pid, "outline", one)
    wait_job(client, j1, ("succeeded",))
    j2 = _start(client, register, pid, "outline", two)
    wait_job(client, j2, ("succeeded",))
    j3 = _start(client, register, pid, "research", research_handler)
    wait_job(client, j3, ("succeeded",))

    outline_runs = _runs(client, pid, "outline")
    assert [r["jobId"] for r in outline_runs] == [j2, j1]
    assert [r["artifactVersion"] for r in outline_runs] == [2, 1]

    all_runs = _runs(client, pid)
    assert [r["jobId"] for r in all_runs] == [j3, j2, j1]
    assert len(_runs(client, pid, limit=1)) == 1
    assert _runs(client, pid, "content") == []


def test_retry_creates_a_new_skill_run(client: TestClient, register: Any) -> None:
    p = create_project(client, topic="重试选题")
    pid = p["id"]

    async def boom(_ctx: Any) -> dict[str, Any]:
        raise RuntimeError("第一次失败")

    failed_id = _start(client, register, pid, "outline", boom)
    wait_job(client, failed_id, ("failed",))

    async def ok(_ctx: Any) -> dict[str, Any]:
        return OUTLINE

    register("outline", ok)
    res = client.post(f"/api/jobs/{failed_id}/retry")
    assert res.status_code == 202, res.text
    retry_id = res.json()["job_id"]
    assert retry_id != failed_id
    wait_job(client, retry_id, ("succeeded",))

    runs = _runs(client, pid, "outline")
    assert [r["jobId"] for r in runs] == [retry_id, failed_id]
    assert runs[0]["status"] == "succeeded"
    assert runs[0]["artifactVersion"] == 1
    assert runs[1]["status"] == "failed"
    assert "第一次失败" in runs[1]["error"]


def test_skill_runs_validation(client: TestClient) -> None:
    p = create_project(client)
    assert client.get("/api/projects/nope/skill-runs").status_code == 404
    assert client.get(f"/api/projects/{p['id']}/skill-runs?skill=nope").status_code == 404
    assert client.get(f"/api/projects/{p['id']}/skill-runs").json() == {"runs": []}
