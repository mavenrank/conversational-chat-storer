"""Statistics over listing rows: buckets, stable series slots, projects, overview."""

from __future__ import annotations

from datetime import UTC, date, datetime

from test_delta import PROJECTS, link

from ccsweb import stats
from ccsweb.models import Activity, SessionSummary, Usage

TODAY = date(2026, 12, 23)  # a Wednesday


def chat(id, day, *, source="claude", cwd="", prompts=1, out=0, cost=None, **kw):
    when = datetime(2026, 12, day, 12, tzinfo=UTC)
    return SessionSummary(
        id=id,
        source=source,
        cwd=cwd,
        created_at=when,
        updated_at=when,
        user_message_count=prompts,
        usage=Usage(output_tokens=out, cost_usd=cost),
        **kw,
    )


def rows(chats, billable=None, delta_link=None):
    return stats.Rows(
        chats=chats,
        billable=billable if billable is not None else chats,
        link=delta_link,
        local="fjora",
        cost_of=lambda s: s.usage.cost_usd,
    )


def test_days_count_on_the_day_each_chat_started():
    data = rows([chat("claude:a", 23, prompts=3), chat("claude:b", 21), chat("claude:c", 1)])
    out = stats.timeseries(data, metric="prompts", days=3, today=TODAY)
    assert out["buckets"] == ["2026-12-21", "2026-12-22", "2026-12-23"]
    assert out["series"][0]["values"] == [1, 0, 3]
    assert out["total"] == 4


def test_time_zone_moves_late_chats_to_the_next_day():
    late = SessionSummary(
        id="claude:x", source="claude", created_at=datetime(2026, 12, 22, 23, 30, tzinfo=UTC)
    )
    out = stats.timeseries(rows([late]), days=2, tz_minutes=60, today=TODAY)
    assert out["series"][0]["values"] == [0, 1]


def test_weeks_start_on_monday():
    data = rows([chat("claude:a", 21), chat("claude:b", 20)])  # Monday, Sunday
    out = stats.timeseries(data, bucket="week", days=14, today=TODAY)
    assert out["buckets"] == ["2026-12-07", "2026-12-14", "2026-12-21"]
    assert out["series"][0]["values"] == [0, 1, 1]


def test_series_keep_their_slot_when_the_range_changes():
    data = rows(
        [chat("claude:old", 1, prompts=50)]
        + [chat(f"codex:{i}", 23, source="codex") for i in range(3)]
    )
    narrow = stats.timeseries(data, by="source", metric="prompts", days=1, today=TODAY)
    wide = stats.timeseries(data, by="source", metric="prompts", days=30, today=TODAY)
    slots = {s["key"]: s["slot"] for s in narrow["series"]}
    assert slots == {s["key"]: s["slot"] for s in wide["series"]} == {"claude": 0, "codex": 1}
    # Out of range, claude is listed after codex but keeps its colour.
    assert [s["key"] for s in narrow["series"]] == ["codex", "claude"]


def test_groups_past_seven_fold_into_other():
    data = rows([chat(f"claude:{i}", 23, models=[f"m{i}"], prompts=10 - i) for i in range(10)])
    out = stats.timeseries(data, by="model", metric="prompts", days=1, today=TODAY)
    assert len(out["series"]) == stats.MAX_SERIES
    other = out["series"][-1]
    assert other["key"] == stats.OTHER and other["values"] == [3 + 2 + 1]
    assert other["members"] == ["m7", "m8", "m9"]


def test_output_and_cost_include_agent_runs():
    top = chat("claude:a", 23, out=100, cost=1.0)
    agent = chat("claude:a-agent", 23, out=50, cost=0.5, is_subagent=True)
    data = rows([top], [top, agent])
    assert stats.timeseries(data, metric="output", days=1, today=TODAY)["total"] == 150
    assert stats.timeseries(data, metric="cost", days=1, today=TODAY)["total"] == 1.5
    assert stats.timeseries(data, metric="chats", days=1, today=TODAY)["total"] == 1


def test_projects_use_delta_then_the_folder_name(tmp_path, monkeypatch):
    delta_link = link(tmp_path, monkeypatch, PROJECTS)
    data = rows(
        [
            chat("claude:d", 23, cwd="C:\\Users\\F\\Repos\\delta\\src", prompts=4),
            chat(
                "claude:w",
                22,
                cwd="C:\\Users\\F\\Repos\\delta",
                activity=Activity(state="working"),
            ),
            chat("claude:x", 1, cwd="D:\\scratch\\Toys"),
            chat("claude:none", 23),
        ],
        delta_link=delta_link,
    )
    out = stats.projects(data, today=TODAY, delta_projects=delta_link.projects())
    assert [p["id"] for p in out] == ["delta", "folder:toys"]
    first = out[0]
    assert first["delta"] and first["chats"] == 2 and first["running"] == 1
    assert first["prompts_7d"] == 5 and first["branch"] == "rework/lean" and first["ahead"] == 3
    assert out[1]["name"] == "Toys" and out[1]["delta"] is False

    only = stats.timeseries(data, metric="prompts", days=30, project="delta", today=TODAY)
    assert only["total"] == 5


def test_overview_compares_today_with_the_week_before(tmp_path, monkeypatch):
    data = rows(
        [chat("claude:t", 23, prompts=7, cwd="D:\\Repos\\grove")]
        + [chat(f"claude:w{d}", d, prompts=1) for d in range(16, 23)]
    )
    out = stats.overview(data, today=TODAY)
    assert out["today"]["prompts"] == 7 and out["today"]["active_chats"] == 1
    assert out["week_avg"]["prompts"] == 1
    assert out["days"][0]["date"] == "2026-06-29"  # a Monday, 26 weeks back
    assert len(out["days"]) % 7 == 3  # this week so far: Monday to Wednesday
    assert out["busiest_projects"][0]["name"] == "grove"


def test_project_endpoints_answer_only_this_machine(monkeypatch):
    from fastapi.testclient import TestClient

    from ccsweb.api import app as app_module
    from ccsweb.api.app import create_app

    app = create_app()
    local = TestClient(app, client=("127.0.0.1", 50000))
    assert local.get("/api/projects").status_code == 200
    assert local.get("/api/stats/timeseries?by=source&days=7").status_code == 200
    monkeypatch.setattr(app_module, "allowed_clients", lambda: {"100.1.2.3"})
    remote = TestClient(app, client=("100.1.2.3", 50000))
    assert remote.get("/api/projects").status_code == 403
    assert remote.get("/api/stats/overview").status_code == 403
    assert remote.get("/api/stats/timeseries?by=project").status_code == 403
    assert remote.get("/api/stats/timeseries?by=source").status_code == 200


def test_one_machine_only():
    data = rows([chat("claude:a", 23), chat("@mba/claude:b", 23, device="mba")])
    assert stats.timeseries(data, days=1, device="MBA", today=TODAY)["total"] == 1
    assert stats.timeseries(data, days=1, device="fjora", today=TODAY)["total"] == 1
