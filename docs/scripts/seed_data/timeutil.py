"""时间工具：全部时间戳以「运行时刻」为基准倒推，统一按北京时区（与后端日聚合口径一致）。

- iso()：与 server.db.models.utcnow_iso 同构的毫秒精度 UTC ISO 文本（可按字符串排序）；
- Clock.anchor：所有生成时间的上界（运行时刻往前留 3 分钟余量，保证界面不会出现未来时间）；
- HOUR_WEIGHTS：一天 24 小时的活动权重，8~21 点为主，0~5 点占少量（凌晨行为）。
"""
from __future__ import annotations

import random
from datetime import date, datetime, timedelta, timezone

TZ_BJ = timezone(timedelta(hours=8))
NIGHT_HOUR_MAX = 6  # 与 growth.NIGHT_HOUR_MAX 同口径（北京 0~6 点，不含 6）

HOUR_WEIGHTS: tuple[float, ...] = (
    1.2, 0.6, 0.3, 0.2, 0.3, 0.6,  # 0~5 点：少量凌晨活动
    1.5, 4.0,                        # 6~7 点
    8.0, 10.0, 9.5, 6.0, 2.5, 6.5, 9.5, 10.0, 8.5, 6.0, 3.0, 2.5, 3.0, 3.5,  # 8~21 点为主
    1.2, 0.6,                        # 22~23 点
)
# 只在凌晨 0~5 点有值（强制落在凌晨的文档用）
NIGHT_WEIGHTS: tuple[float, ...] = tuple(
    w if h < NIGHT_HOUR_MAX else 0.0 for h, w in enumerate(HOUR_WEIGHTS)
)
# 只在晚间 18~23 点有值（「今天」没有可用时段时，事件整体后移到昨晚）
EVENING_WEIGHTS: tuple[float, ...] = tuple(w if h >= 18 else 0.0 for h, w in enumerate(HOUR_WEIGHTS))
# 只在 18~20 点有值：后面还有贡献 / 点赞等动作的文档退回昨晚时用，保证后续动作仍落在过去
EVENING_EARLY_WEIGHTS: tuple[float, ...] = tuple(w if 18 <= h < 21 else 0.0 for h, w in enumerate(HOUR_WEIGHTS))


def iso(dt: datetime) -> str:
    """任意时区 datetime → 毫秒精度 UTC ISO 文本（与 utcnow_iso 同构）。"""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def bj_date_of(iso_text: str) -> date:
    """UTC ISO 文本 → 北京日期（等价于 SQL 的 date(created_at, '+8 hours')）。"""
    return (
        datetime.strptime(iso_text, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
        + timedelta(hours=8)
    ).date()


def is_weekend(day: date) -> bool:
    return day.weekday() >= 5


def _pick_weighted(rng: random.Random, weights: list[float]) -> int:
    return rng.choices(range(len(weights)), weights=weights, k=1)[0]


class Clock:
    """以运行时刻为基准的倒推时钟。"""

    def __init__(self, now: datetime | None = None) -> None:
        self.now = (now or datetime.now(TZ_BJ)).astimezone(TZ_BJ).replace(microsecond=0)
        self.anchor = self.now - timedelta(minutes=3)  # 所有生成时间的上界
        self.today = self.now.date()

    # ---------- 取时刻 ----------
    def day_start(self, days_ago: int) -> datetime:
        return datetime.combine(self.today - timedelta(days=days_ago), datetime.min.time(), TZ_BJ)

    def at(self, days_ago: int, hour: int, minute: int = 0, second: int = 0) -> datetime:
        return self.day_start(days_ago) + timedelta(hours=hour, minutes=minute, seconds=second)

    def latest_past_weekday(self, weekday: int, hour: int, minute: int = 0) -> datetime:
        """最近一个已过去的「周 weekday 的 hour:minute」（weekday: 0=周一 … 6=周日）。"""
        offset = (self.today.weekday() - weekday) % 7
        candidate = self.at(offset, hour, minute)
        if candidate > self.anchor:
            candidate -= timedelta(days=7)
        return candidate

    def clamp_past(self, dt: datetime) -> datetime:
        """保证 dt 不晚于 anchor（超出的拉回到 anchor）。"""
        if dt > self.anchor:
            return self.anchor
        return dt

    # ---------- 抽样 ----------
    def sample_time(
        self,
        days_ago: int,
        rng: random.Random,
        *,
        night_ok: bool = True,
        weights: tuple[float, ...] | list[float] = HOUR_WEIGHTS,
    ) -> datetime:
        """days_ago 那天（整天）按小时权重抽一个时刻；night_ok=False 时 0~5 点的事件改到白天。"""
        day = self.day_start(days_ago)
        w = [float(x) for x in weights]
        if not night_ok:
            for h in range(NIGHT_HOUR_MAX):
                w[h] = 0.0
        hour = _pick_weighted(rng, w)
        dt = day + timedelta(hours=hour, minutes=rng.randint(0, 59), seconds=rng.randint(0, 59))
        if not night_ok and dt.hour < NIGHT_HOUR_MAX:  # 权重已清零仍抽到（理论不可达）时兜底
            dt = day + timedelta(hours=9, minutes=rng.randint(0, 59))
        return self.clamp_past(dt)

    def sample_today(
        self,
        rng: random.Random,
        *,
        night_ok: bool = True,
        weights: tuple[float, ...] | list[float] = HOUR_WEIGHTS,
        latest: datetime | None = None,
        fallback_weights: tuple[float, ...] | list[float] = EVENING_WEIGHTS,
    ) -> datetime:
        """今天「已经过去」的时间里抽一个时刻（不晚于 anchor，也不晚于 latest）。

        按小时权重抽样，窗口边缘的小时按落在窗口内的比例折算；night_ok=False 时 0~5 点权重为 0。
        今天几乎没有可用时间（刚过零点、或 latest 早于今天）、或可用时间全在凌晨（对不允许凌晨事件的
        用户）时，退回「昨晚」按 fallback_weights 抽一个时刻——结果仍在过去，只是落在了昨天。
        条数不随运行时刻变化（同一天任何时刻跑，行数一致），只是分布被压缩到已过时段。
        """
        base = self.day_start(0)
        lo = base + timedelta(seconds=1)
        hi = min(self.anchor, self.now - timedelta(seconds=1))
        if latest is not None:
            hi = min(hi, latest)
        if hi <= lo:
            return self.sample_time(1, rng, night_ok=True, weights=fallback_weights)
        w: list[float] = []
        for h in range(24):
            seg_lo = max(lo, base + timedelta(hours=h))
            seg_hi = min(hi, base + timedelta(hours=h + 1))
            frac = max(0.0, (seg_hi - seg_lo).total_seconds()) / 3600.0
            w.append(float(weights[h]) * frac if (night_ok or h >= NIGHT_HOUR_MAX) else 0.0)
        if sum(w) <= 0:
            return self.sample_time(1, rng, night_ok=True, weights=fallback_weights)
        hour = _pick_weighted(rng, w)
        seg_lo = max(lo, base + timedelta(hours=hour))
        seg_hi = min(hi, base + timedelta(hours=hour + 1))
        span = max(0.0, (seg_hi - seg_lo).total_seconds() - 1)
        return seg_lo + timedelta(seconds=rng.uniform(0, span))
