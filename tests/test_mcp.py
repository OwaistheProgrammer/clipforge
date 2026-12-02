"""M14b MCP server: the tools call the review server's API (here a test server, no real run)."""

import asyncio
import json

import httpx
import pytest

from clipforge import mcp_server

from test_web import JOB, env  # noqa: F401  (fixture)


@pytest.fixture()
def mcp(env, monkeypatch):  # noqa: F811
    c, jd, tmp = env
    c.app.state.store.tasks.set_paused(True)         # nothing really runs
    base = "http://127.0.0.1:8765"

    def request(method, url, timeout=None, **kw):
        return c.request(method, url.removeprefix(base), **kw)
    monkeypatch.setattr(mcp_server.httpx, "request", request)
    monkeypatch.setattr(mcp_server.httpx, "get", lambda url, timeout=None: c.get(url.removeprefix(base)))
    return mcp_server.build(8765, start_ui=False), c, tmp


def call(server, name, args=None):
    res = asyncio.run(server.call_tool(name, args or {}))
    assert not getattr(res, "isError", False) and not getattr(res, "is_error", False), res
    sc = getattr(res, "structuredContent", None) or getattr(res, "structured_content", None)
    if sc is not None:
        return sc.get("result", sc) if isinstance(sc, dict) and set(sc) == {"result"} else sc
    return json.loads(res.content[0].text)


def test_tools_are_listed_with_hints(mcp):
    server, _, _ = mcp
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    assert {"add_videos", "queue_status", "list_jobs", "get_clips", "review_clip", "render_job", "cancel_task",
            "open_review_page", "get_settings"} <= set(tools)
    assert tools["queue_status"].annotations.read_only_hint is True
    assert tools["add_videos"].annotations.read_only_hint is False
    assert "sources" in json.dumps(tools["add_videos"].input_schema)


def test_flow_add_status_review_render(mcp):
    server, c, tmp = mcp
    v = tmp / "a.mp4"
    v.write_bytes(b"0")
    got = call(server, "add_videos", {"sources": [str(v)], "profile": "fast", "platforms": ["tiktok"]})
    assert len(got["queued"]) == 1 and got["review_page"].endswith("/")
    again = call(server, "add_videos", {"sources": [str(v)], "profile": "fast", "platforms": ["tiktok"]})
    assert again["queued"] == [] and again["already_waiting"] == got["queued"]
    st = call(server, "queue_status")
    assert st["paused"] and st["tasks"][0]["state"] == "queued"
    jobs = call(server, "list_jobs")
    assert jobs[0]["job_id"] == JOB
    clips = call(server, "get_clips", {"job_id": JOB})
    assert clips["clips"][0]["clip_id"] == "c01" and clips["review_page"].endswith(f"/#/job/{JOB}")
    r = call(server, "review_clip", {"job_id": JOB, "clip_id": "c01", "decision": "accepted", "title": "Neu"})
    assert r["review"] == "accepted" and r["title"] == "Neu"
    t = call(server, "render_job", {"job_id": JOB})
    assert t["queued"] is True
    assert call(server, "cancel_task", {"task_id": t["task_id"]})["state"] == "cancelled"
    s = call(server, "get_settings")
    assert "llm" in s and "key" not in json.dumps(s).lower().replace("key_", "")


def test_errors_come_back_as_tool_errors(mcp):
    """The reason (not a generic crash) reaches the assistant; the protocol layer turns it into isError."""
    server, _, _ = mcp
    with pytest.raises(mcp_server.ToolError, match="404"):
        asyncio.run(server.call_tool("get_clips", {"job_id": "nope"}))
    with pytest.raises(mcp_server.ToolError, match="decision or title"):
        asyncio.run(server.call_tool("review_clip", {"job_id": JOB, "clip_id": "c01"}))


def test_ui_not_running_without_start(monkeypatch):
    def down(url, timeout=None):
        raise httpx.ConnectError("no")
    monkeypatch.setattr(mcp_server.httpx, "get", down)
    with pytest.raises(mcp_server.ToolError, match="clipforge ui"):
        mcp_server.Ui(9, start=False).ensure()


def test_radar_tools(mcp):
    server, c, tmp = mcp
    r = call(server, "radar_watch", {"add": ["youtube.com/channel/UCX6OQ3DkcsbYNE6H8uQQuVA", "twitch.tv/xqc"]})
    assert len(r["channels"]) == 2 and r["hits"] == []
    assert call(server, "radar_watch", {"remove": ["twitch:xqc"]})["channels"] == ["UCX6OQ3DkcsbYNE6H8uQQuVA"]
    assert call(server, "radar_hits")["enabled"] is True


def test_learned_tool(mcp):
    server, c, tmp = mcp
    r = call(server, "learned")
    assert r["suggestions"] == [] and r["info"]["min_labels"] == 30
