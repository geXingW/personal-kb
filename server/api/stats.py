"""数据统计：个人统计 /api/stats/me、全局看板 /api/stats/dashboard、全局热词 /api/stats/hot-queries。

共享口径（北京时区日聚合、日窗口参数化、日序列填桶、检索词 JSON 聚合）在
services/stats.py，与 MCP kb_stats 复用；本层保留两通道各自专属的聚合查询
与响应组装。贡献榜等级 / 被检索数派生自 point_ledger（成长体系流水）。

聚合走 SQLModel/SQLAlchemy（计算列查询用原生 text SQL，参数化绑定），
events 表有 (user_id, created_at) 索引，个人口径过滤无压力。
"""
import json
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, text
from sqlalchemy import select as sa_select
from sqlmodel import Session, select

from server.api.deps import get_current_user
from server.services.growth import level_of
from server.services.stats import bj_today, daily_event_counts, day_window, top_queries, trend
from server.db.models import Contribution, Document, Event, User
from server.db.session import get_session

router = APIRouter(prefix="/stats", tags=["stats"])


@router.get("/me")
def my_stats(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    uid = user.id

    total_docs = session.execute(
        sa_select(func.count()).select_from(Document).where(Document.owner_id == uid)
    ).scalar_one()
    total_searches = session.execute(
        sa_select(func.count()).select_from(Event).where(
            Event.user_id == uid, Event.type == "search"
        )
    ).scalar_one()

    # 本月写入：doc_create + upload，按北京日期 >= 本月 1 号
    month_start = bj_today().replace(day=1).strftime("%Y-%m-%d")
    month_writes = session.execute(
        text(
            "SELECT COUNT(*) FROM events WHERE user_id = :uid "
            "AND type IN ('doc_create', 'upload') "
            "AND date(created_at, '+8 hours') >= :m0"
        ),
        {"uid": uid, "m0": month_start},
    ).scalar_one()

    contributing = session.execute(
        sa_select(func.count()).select_from(Contribution).where(Contribution.owner_id == uid)
    ).scalar_one()

    distinct_tags = session.execute(
        text(
            "SELECT COUNT(DISTINCT je.value) "
            "FROM documents AS d, json_each(d.tags) AS je "
            "WHERE d.owner_id = :uid"
        ),
        {"uid": uid},
    ).scalar_one()

    days = day_window()
    user_trend = trend(daily_event_counts(session, days[0][0], days[-1][0], user_id=uid), days, "write")

    # 个人近 30 天检索词 TOP5（detail JSON 的 $.query 聚合，无 query 的跳过）
    my_top_queries = top_queries(session, days[0][0], days[-1][0], user_id=uid)

    # 固定三项顺序，缺项补 0
    src_counts = dict(
        session.execute(
            sa_select(Document.source, func.count())
            .where(Document.owner_id == uid)
            .group_by(Document.source)
        ).all()
    )
    source_breakdown = [
        {"source": s, "count": src_counts.get(s, 0)} for s in ("manual", "upload", "agent")
    ]

    events = session.exec(
        select(Event)
        .where(Event.user_id == uid)
        .order_by(Event.created_at.desc(), Event.id.desc())
        .limit(10)
    ).all()
    recent_events = [
        {"type": e.type, "detail": json.loads(e.detail), "created_at": e.created_at}
        for e in events
    ]

    return {
        "total_docs": total_docs,
        "total_searches": total_searches,
        "month_writes": month_writes,
        "contributing": contributing,
        "distinct_tags": distinct_tags,
        "trend": user_trend,
        "top_queries": my_top_queries,
        "source_breakdown": source_breakdown,
        "recent_events": recent_events,
    }


@router.get("/dashboard")
def dashboard(
    days: Literal["30", "90"] = "30",
    user: User = Depends(get_current_user),  # A9：全员可见，登录即可
    session: Session = Depends(get_session, scope="function"),
):
    window_days = int(days)
    today_str = bj_today().strftime("%Y-%m-%d")

    members = session.execute(
        sa_select(func.count()).select_from(User)
    ).scalar_one()
    total_docs = session.execute(
        sa_select(func.count()).select_from(Document)
    ).scalar_one()
    total_contributions = session.execute(
        sa_select(func.count()).select_from(Contribution)
    ).scalar_one()

    today_searches = session.execute(
        text(
            "SELECT COUNT(*) FROM events WHERE type = 'search' "
            "AND date(created_at, '+8 hours') = :d"
        ),
        {"d": today_str},
    ).scalar_one()

    window = day_window(window_days)
    global_trend = trend(daily_event_counts(session, window[0][0], window[-1][0]), window, "docs")

    # 窗口内检索词 TOP5（detail JSON 聚合，全局口径）
    dashboard_top_queries = top_queries(session, window[0][0], window[-1][0])

    # 今日 search TOP5（降序；count=0 天然不出现），并列按 id 稳定排序
    top_active = [
        {"display_name": name, "count": c}
        for name, c in session.execute(
            text(
                "SELECT u.display_name, COUNT(*) AS c FROM events e "
                "JOIN users u ON u.id = e.user_id "
                "WHERE e.type = 'search' AND date(e.created_at, '+8 hours') = :d "
                "GROUP BY u.id, u.display_name ORDER BY c DESC, u.id LIMIT 5"
            ),
            {"d": today_str},
        ).all()
    ]

    # 贡献榜：contributions 按 owner 聚合降序最多 5 条；被赞 / 被检索 / 等级均按
    # point_ledger 流水与 doc_likes 派生（likes_received 为其全部文档被赞总数）
    contrib_rank = []
    for name, post, c, likes, retrieved, pts in session.execute(
        text(
            "SELECT u.display_name, u.post, COUNT(*) AS c, "
            "(SELECT COUNT(*) FROM doc_likes dl JOIN documents d2 ON d2.id = dl.doc_id "
            " WHERE d2.owner_id = co.owner_id) AS likes, "
            "(SELECT COUNT(*) FROM point_ledger WHERE user_id = co.owner_id "
            " AND rule = 'searched') AS retrieved, "
            "(SELECT COALESCE(SUM(points), 0) FROM point_ledger "
            " WHERE user_id = co.owner_id) AS pts "
            "FROM contributions co JOIN users u ON u.id = co.owner_id "
            "GROUP BY co.owner_id ORDER BY c DESC, co.owner_id LIMIT 5"
        )
    ).all():
        lv = level_of(pts)[0]
        contrib_rank.append(
            {
                "display_name": name,
                "post": post or "",
                "contributions": c,
                "likes_received": likes,
                "retrieved": retrieved,
                "level": {"no": lv["no"], "name": lv["name"]},
            }
        )

    # 已贡献文档的点赞 TOP5：retrieved = 该文档 searched 流水行数
    top_liked_docs = [
        {
            "doc_id": doc_id,
            "title": title,
            "owner_name": owner_name,
            "like_count": like_count,
            "retrieved": retrieved,
            "tags": json.loads(tags or "[]"),
        }
        for doc_id, title, owner_name, tags, like_count, retrieved in session.execute(
            text(
                "SELECT d.id, d.title, u.display_name, d.tags, "
                "(SELECT COUNT(*) FROM doc_likes WHERE doc_id = d.id) AS like_count, "
                "(SELECT COUNT(*) FROM point_ledger "
                " WHERE rule = 'searched' AND doc_id = d.id) AS retrieved "
                "FROM documents d JOIN users u ON u.id = d.owner_id "
                "WHERE EXISTS (SELECT 1 FROM contributions WHERE doc_id = d.id) "
                "ORDER BY like_count DESC, d.id LIMIT 5"
            )
        ).all()
    ]

    return {
        "days": window_days,
        "members": members,
        "total_docs": total_docs,
        "total_contributions": total_contributions,
        "today_searches": today_searches,
        "trend": global_trend,
        "top_queries": dashboard_top_queries,
        "top_liked_docs": top_liked_docs,
        "top_active": top_active,
        "contrib_rank": contrib_rank,
    }


@router.get("/hot-queries")
def hot_queries(
    limit: int = Query(5, ge=1, le=10),
    days: Literal["7", "30"] = Query("7"),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    """全局热词（不含 user 过滤）：检索页「大家都在搜」chips 数据源。"""
    window_days = int(days)
    window = day_window(window_days)
    items = top_queries(session, window[0][0], window[-1][0], limit=limit)
    return {"days": window_days, "items": items}
