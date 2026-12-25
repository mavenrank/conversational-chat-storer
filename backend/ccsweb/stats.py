"""Statistics over the index: activity over time, the overview page, projects.

Everything here works on listing rows (``SessionSummary``), never on
transcripts, so a full pass over every chat on every machine takes
milliseconds. The cost of that is one simplification, stated in the UI: a
chat's prompts, tokens and cost count on **the day the chat started**. Rows
do not record when each prompt was typed, and opening every transcript to find
out would cost seconds per request.

Two row sets are used on purpose, as ``/api/stats`` does:

- *chats* and *prompts* count conversations, so agent runs are left out;
- *output tokens* and *cost* include agent runs (subagents, delegations,
  approval reviews), because those are real usage.

Projects are Delta's when Delta knows the folder (see ``delta.py``). Other
chats fall back to their folder name, as ``folder:<name>``, so the projects
page still works without Delta.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from ccsweb.delta import DeltaLink, machine_name
from ccsweb.models import SessionSummary

Bucket = Literal["day", "week"]
By = Literal["none", "source", "model", "device", "client", "project"]
Metric = Literal["chats", "prompts", "output", "cost"]

#: Eight categorical slots in the chart palette; the eighth becomes "Other".
MAX_SERIES = 8
OTHER = "__other__"

CostOf = Callable[[SessionSummary], float | None]


@dataclass(frozen=True)
class Project:
    id: str
    name: str
    delta: bool


def project_of(link: DeltaLink | None, summary: SessionSummary) -> Project | None:
    """Delta's project for the chat's folder, else the folder's own name."""
    if link is not None:
        found = link.match(summary.device, summary.cwd)
        if found:
            pid = found.project["id"]
            return Project(pid, found.project.get("name") or pid, True)
    # The name keeps its case; Delta's rule casefolds Windows paths.
    path = summary.cwd.replace("\\", "/").rstrip("/")
    name = path.rsplit("/", 1)[-1] if path else ""
    if not name and summary.project:
        name = summary.project.name
    if not name:
        return None
    return Project(f"folder:{name.casefold()}", name, False)


def main_model(summary: SessionSummary) -> str:
    for model in summary.models:
        if model and model != "<synthetic>":
            return model
    return "unknown"


def local_day(moment: datetime | None, offset: timedelta) -> date | None:
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return (moment.astimezone(UTC) + offset).date()


def started(summary: SessionSummary) -> datetime | None:
    return summary.created_at or summary.updated_at


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def metric_value(metric: Metric, summary: SessionSummary, cost_of: CostOf) -> float:
    if metric == "chats":
        return 1.0
    if metric == "prompts":
        return float(summary.user_message_count)
    if metric == "output":
        return float(summary.usage.output_tokens + summary.usage.thinking_tokens)
    return float(cost_of(summary) or 0.0)


def cost_from(estimate_of: Callable[[SessionSummary], object]) -> CostOf:
    """The tool's recorded cost, else the current API estimate."""

    def cost(summary: SessionSummary) -> float | None:
        if summary.usage.cost_usd is not None:
            return summary.usage.cost_usd
        estimate = estimate_of(summary)
        return getattr(estimate, "estimated_usd", None) if estimate else None

    return cost


@dataclass
class Rows:
    """The two row sets every statistic draws from."""

    chats: list[SessionSummary]
    billable: list[SessionSummary]
    link: DeltaLink | None = None
    local: str = ""
    cost_of: CostOf = field(default=lambda _s: None)

    def for_metric(self, metric: Metric) -> list[SessionSummary]:
        return self.billable if metric in ("output", "cost") else self.chats

    def key(self, by: By, summary: SessionSummary) -> tuple[str, str]:
        """(key, label) of the series a row belongs to."""
        if by == "none":
            return "all", "All"
        if by == "source":
            return summary.source, summary.source
        if by == "model":
            model = main_model(summary)
            return model, model
        if by == "device":
            name = machine_name(summary.device, self.local)
            return name, name
        if by == "client":
            client = summary.client or "unknown"
            return client.casefold(), client
        project = project_of(self.link, summary)
        return (project.id, project.name) if project else ("none", "No folder")


def _in_project(
    rows: Rows, project: str | None, device: str | None = None
) -> Callable[[SessionSummary], bool]:
    """Rows in one project and/or on one machine (by its lowercase name)."""

    def keep(summary: SessionSummary) -> bool:
        if device and machine_name(summary.device, rows.local) != device.lower():
            return False
        if not project:
            return True
        found = project_of(rows.link, summary)
        return found is not None and found.id == project

    return keep


def timeseries(
    rows: Rows,
    *,
    bucket: Bucket = "day",
    by: By = "none",
    metric: Metric = "chats",
    days: int = 30,
    project: str | None = None,
    device: str | None = None,
    tz_minutes: int = 0,
    today: date | None = None,
) -> dict:
    """Values per day or week for the last ``days`` days, one series per group.

    Series keep one slot each across ranges: their order (and so their colour)
    comes from all-time totals, not from the range shown, so changing the
    range never repaints a series. Groups beyond the seventh fold into Other.
    """
    offset = timedelta(minutes=tz_minutes)
    today = today or (datetime.now(UTC) + offset).date()
    first = today - timedelta(days=days - 1)
    if bucket == "week":
        first = week_start(first)
        starts = []
        cursor = first
        while cursor <= today:
            starts.append(cursor)
            cursor += timedelta(days=7)
    else:
        starts = [first + timedelta(days=i) for i in range((today - first).days + 1)]
    position = {d: i for i, d in enumerate(starts)}

    keep = _in_project(rows, project, device)
    all_time: Counter[str] = Counter()
    labels: dict[str, str] = {}
    values: dict[str, list[float]] = {}
    for summary in rows.for_metric(metric):
        if not keep(summary):
            continue
        key, label = rows.key(by, summary)
        value = metric_value(metric, summary, rows.cost_of)
        all_time[key] += value or 0.0
        labels.setdefault(key, label)
        day = local_day(started(summary), offset)
        if day is None or day < first or day > today:
            continue
        slot = position[week_start(day) if bucket == "week" else day]
        values.setdefault(key, [0.0] * len(starts))[slot] += value

    ranked = [k for k, _ in sorted(all_time.items(), key=lambda kv: (-kv[1], kv[0]))]
    kept = ranked if len(ranked) <= MAX_SERIES else ranked[: MAX_SERIES - 1]
    series = []
    for slot, key in enumerate(kept):
        series.append(
            {
                "key": key,
                "label": labels[key],
                "slot": slot,
                "values": values.get(key, [0.0] * len(starts)),
            }
        )
    rest = [k for k in ranked if k not in set(kept)]
    if rest:
        folded = [0.0] * len(starts)
        for key in rest:
            for i, v in enumerate(values.get(key, ())):
                folded[i] += v
        series.append(
            {
                "key": OTHER,
                "label": f"Other ({len(rest)})",
                "slot": MAX_SERIES - 1,
                "values": folded,
                "members": [labels[k] for k in rest],
            }
        )
    for entry in series:
        entry["values"] = [round(v, 4) for v in entry["values"]]
        entry["total"] = round(sum(entry["values"]), 4)
    # Series with nothing in range stay listed (their slot is reserved) but last.
    series.sort(key=lambda s: (s["total"] == 0, s["slot"]))
    return {
        "bucket": bucket,
        "by": by,
        "metric": metric,
        "days": days,
        "project": project,
        "device": device,
        "buckets": [d.isoformat() for d in starts],
        "series": series,
        "total": round(sum(s["total"] for s in series), 4),
    }


def _day_totals(rows: Rows, offset: timedelta, first: date, keep) -> dict[date, dict]:
    days: dict[date, dict] = {}

    def entry(day: date) -> dict:
        return days.setdefault(
            day, {"chats": 0, "prompts": 0, "output_tokens": 0, "cost_usd": 0.0, "agents": 0}
        )

    for summary in rows.chats:
        day = local_day(started(summary), offset)
        if day and day >= first and keep(summary):
            e = entry(day)
            e["chats"] += 1
            e["prompts"] += summary.user_message_count
    for summary in rows.billable:
        day = local_day(started(summary), offset)
        if day and day >= first and keep(summary):
            e = entry(day)
            e["output_tokens"] += summary.usage.output_tokens + summary.usage.thinking_tokens
            e["cost_usd"] += rows.cost_of(summary) or 0.0
            e["agents"] += int(summary.is_subagent)
    return days


def daily(
    rows: Rows,
    *,
    days: int,
    tz_minutes: int = 0,
    project: str | None = None,
    today: date | None = None,
) -> list[dict]:
    """One entry per day, oldest first, zeros included (for heatmaps and sparklines)."""
    offset = timedelta(minutes=tz_minutes)
    today = today or (datetime.now(UTC) + offset).date()
    first = today - timedelta(days=days - 1)
    totals = _day_totals(rows, offset, first, _in_project(rows, project))
    out = []
    for i in range(days):
        day = first + timedelta(days=i)
        e = totals.get(day) or {
            "chats": 0,
            "prompts": 0,
            "output_tokens": 0,
            "cost_usd": 0.0,
            "agents": 0,
        }
        out.append({"date": day.isoformat(), **e, "cost_usd": round(e["cost_usd"], 4)})
    return out


def projects(
    rows: Rows,
    *,
    tz_minutes: int = 0,
    today: date | None = None,
    delta_projects: dict[str, dict] | None = None,
) -> list[dict]:
    """One row per project with chats, busiest-recent first.

    ``rows.chats`` must carry ``activity`` (see ``activity.annotate``) for the
    running and waiting counts.
    """
    offset = timedelta(minutes=tz_minutes)
    today = today or (datetime.now(UTC) + offset).date()
    week = today - timedelta(days=6)
    month = today - timedelta(days=29)
    out: dict[str, dict] = {}

    def entry(project: Project) -> dict:
        row = out.get(project.id)
        if row is None:
            meta = (delta_projects or {}).get(project.id, {}) if project.delta else {}
            row = out[project.id] = {
                "id": project.id,
                "name": project.name,
                "delta": project.delta,
                "status": meta.get("status"),
                "url": meta.get("url"),
                "chats": 0,
                "automated": 0,
                "prompts": 0,
                "chats_7d": 0,
                "prompts_7d": 0,
                "output_tokens_30d": 0,
                "cost_30d": 0.0,
                "last_at": None,
                "running": 0,
                "waiting": 0,
                "machines": Counter(),
                "sources": Counter(),
                "_checkout": None,
            }
        return row

    for summary in rows.chats:
        project = project_of(rows.link, summary)
        if project is None:
            continue
        row = entry(project)
        day = local_day(started(summary), offset)
        row["chats"] += 1
        row["automated"] += int(summary.is_automated)
        row["prompts"] += summary.user_message_count
        if day and day >= week:
            row["chats_7d"] += 1
            row["prompts_7d"] += summary.user_message_count
        updated = summary.updated_at.isoformat() if summary.updated_at else None
        if updated and (row["last_at"] is None or updated > row["last_at"]):
            row["last_at"] = updated
            if project.delta and rows.link is not None:
                found = rows.link.match(summary.device, summary.cwd)
                if found:
                    row["_checkout"] = found.root
        state = summary.activity.state if summary.activity else None
        if state == "working":
            row["running"] += 1
        elif state in ("waiting_on_you", "waiting_background", "delegated"):
            row["waiting"] += 1
        row["machines"][machine_name(summary.device, rows.local)] += 1
        row["sources"][summary.source] += 1

    for summary in rows.billable:
        day = local_day(started(summary), offset)
        if not day or day < month:
            continue
        project = project_of(rows.link, summary)
        if project is None or project.id not in out:
            continue
        row = out[project.id]
        row["output_tokens_30d"] += summary.usage.output_tokens + summary.usage.thinking_tokens
        row["cost_30d"] += rows.cost_of(summary) or 0.0

    result = []
    for row in out.values():
        checkout = row.pop("_checkout") or {}
        row["branch"] = checkout.get("branch")
        row["dirty"] = checkout.get("dirty") or 0
        row["ahead"] = checkout.get("ahead") or 0
        row["machines"] = [m for m, _ in row["machines"].most_common()]
        row["sources"] = dict(row["sources"])
        row["cost_30d"] = round(row["cost_30d"], 4)
        result.append(row)
    # Newest activity first, with anything running or waiting above the rest.
    result.sort(key=lambda r: r["last_at"] or "", reverse=True)
    result.sort(key=lambda r: r["running"] + r["waiting"] > 0, reverse=True)
    return result


def overview(rows: Rows, *, tz_minutes: int = 0, today: date | None = None) -> dict:
    """Today against the week before it, 26 weeks of days, the week's busiest projects."""
    offset = timedelta(minutes=tz_minutes)
    today = today or (datetime.now(UTC) + offset).date()
    # Whole weeks, Monday first, ending this week, so the heatmap is a clean grid.
    first = week_start(today) - timedelta(weeks=25)
    span = (today - first).days + 1
    days = daily(rows, days=span, tz_minutes=tz_minutes, today=today)
    by_date = {d["date"]: d for d in days}
    now = by_date[today.isoformat()]
    previous = [by_date[(today - timedelta(days=i)).isoformat()] for i in range(1, 8)]
    keys = ("chats", "prompts", "output_tokens", "cost_usd", "agents")
    week_avg = {k: round(sum(d[k] for d in previous) / 7, 4) for k in keys}
    active_today = sum(1 for s in rows.chats if local_day(s.updated_at, offset) == today)
    busiest = sorted(
        (p for p in projects(rows, tz_minutes=tz_minutes, today=today) if p["prompts_7d"]),
        key=lambda p: -p["prompts_7d"],
    )[:6]
    return {
        "today": {**now, "active_chats": active_today},
        "week_avg": week_avg,
        "days": days,
        "busiest_projects": [
            {k: p[k] for k in ("id", "name", "delta", "chats_7d", "prompts_7d", "last_at")}
            for p in busiest
        ],
    }
