"""统计口径共享层（REST /api/stats 与 MCP kb_stats 复用；无 HTTP / MCP 概念依赖）。

日聚合口径：Event.created_at 为 UTC ISO 文本，用 SQLite date(created_at, '+8 hours')
换算北京日期。趋势窗口默认近 30 天（含今天）：先在 Python 生成日期桶，
再把聚合结果填桶（缺日补 0），保证序列长度恒等于窗口天数（day_window 参数化，
看板 30/90 天窗口共用）。热门检索词聚合自 events(type='search') 的
detail JSON（json_extract('$.query')，无 query 的跳过）。

events 表有 (user_id, created_at) 索引，个人口径过滤无压力。
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, text
from sqlalchemy import select as sa_select
from sqlmodel import Session

from server.db.models import Contribution, Document

TZ_BEIJING = timezone(timedelta(hours=8))
TREND_DAYS = 30


def bj_today() -> datetime.date:
    return datetime.now(TZ_BEIJING).date()


def week_start(days: int = 7) -> str:
    """近 days 天窗口（含今天）的起点北京日期 YYYY-MM-DD（week_new 口径共用）。"""
    return (bj_today() - timedelta(days=days - 1)).strftime("%Y-%m-%d")


def day_window(days: int = TREND_DAYS) -> list[tuple[str, str]]:
    """近 days 天（含今天）的 [(YYYY-MM-DD, MM-DD), ...]，升序。"""
    today = bj_today()
    dates = [today - timedelta(days=days - 1 - i) for i in range(days)]
    return [(d.strftime("%Y-%m-%d"), d.strftime("%m-%d")) for d in dates]


def daily_event_counts(
    session: Session, day_from: str, day_to: str, user_id: int | None = None
) -> dict[str, dict[str, int]]:
    """窗口内 search/doc_create/upload 事件按（北京日期, 类型）计数：type -> {日期: 条数}。"""
    where = (
        "type IN ('search', 'doc_create', 'upload') "
        "AND date(created_at, '+8 hours') BETWEEN :d0 AND :d1"
    )
    params: dict = {"d0": day_from, "d1": day_to}
    if user_id is not None:
        where += " AND user_id = :uid"
        params["uid"] = user_id
    rows = session.execute(
        text(
            "SELECT date(created_at, '+8 hours') AS d, type, COUNT(*) AS c "
            f"FROM events WHERE {where} GROUP BY d, type"
        ),
        params,
    ).all()
    out: dict[str, dict[str, int]] = {}
    for d, t, c in rows:
        out.setdefault(t, {})[d] = c
    return out


def trend(counts: dict[str, dict[str, int]], days: list[tuple[str, str]], write_key: str) -> dict:
    """窗口内日序列（长度与 day_window 一致）；write_key 决定写入曲线的字段名（me=write / dashboard=docs）。"""
    return {
        "days": [mmdd for _, mmdd in days],
        "search": [counts.get("search", {}).get(ymd, 0) for ymd, _ in days],
        write_key: [
            counts.get("doc_create", {}).get(ymd, 0) + counts.get("upload", {}).get(ymd, 0)
            for ymd, _ in days
        ],
    }


def top_queries(
    session: Session,
    day_from: str,
    day_to: str,
    user_id: int | None = None,
    limit: int = 5,
) -> list[dict]:
    """窗口内 search 事件的检索词 TOP N（detail JSON 的 $.query 聚合，无 query 的跳过）。

    全局热词（user_id=None）与个人口径共用；count 并列按检索词字典序稳定排序。
    """
    where = (
        "type = 'search' AND date(created_at, '+8 hours') BETWEEN :d0 AND :d1 "
        "AND json_extract(detail, '$.query') IS NOT NULL "
        "AND json_extract(detail, '$.query') != ''"
    )
    params: dict = {"d0": day_from, "d1": day_to, "n": limit}
    if user_id is not None:
        where += " AND user_id = :uid"
        params["uid"] = user_id
    rows = session.execute(
        text(
            "SELECT json_extract(detail, '$.query') AS q, COUNT(*) AS c "
            f"FROM events WHERE {where} GROUP BY q ORDER BY c DESC, q LIMIT :n"
        ),
        params,
    ).all()
    return [{"query": q, "count": c} for q, c in rows]


def personal_overview(session: Session, uid: int) -> dict:
    """个人三指标（MCP kb_stats）：文档数 / 贡献数 / 近 30 天检索次数。

    与 api/stats.py 同库同口径：created_at 为 UTC ISO 文本，
    date(created_at, '+8 hours') 换北京日期，窗口近 30 天含今天。
    """
    since = (bj_today() - timedelta(days=TREND_DAYS - 1)).strftime("%Y-%m-%d")
    documents = session.execute(
        sa_select(func.count()).select_from(Document).where(Document.owner_id == uid)
    ).scalar_one()
    contributions = session.execute(
        sa_select(func.count()).select_from(Contribution).where(Contribution.owner_id == uid)
    ).scalar_one()
    searches_last_30d = session.execute(
        text(
            "SELECT COUNT(*) FROM events WHERE type = 'search' AND user_id = :uid "
            "AND date(created_at, '+8 hours') >= :d0"
        ),
        {"uid": uid, "d0": since},
    ).scalar_one()
    return {
        "documents": documents,
        "contributions": contributions,
        "searches_last_30d": searches_last_30d,
    }
