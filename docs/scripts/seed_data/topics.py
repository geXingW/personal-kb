"""检索词库：每个检索词属于一个主题、带权重和「相关文档」的优先级列表（模拟混合检索的命中结果）。

- hot：近 7 天只使用这 10 个词（保证「近 7 天有 8~10 个不同查询词、次数有梯度」）；
- lean：该词的命中结果偏向谁的文档（发布值班类词偏李四，其余迭代计划类词偏张三），用于控制各人的被检索积分；
- docs：按相关度排列的文档 key；检索时只在「当时对该检索者可见」的文档里取前几个。
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Query:
    text: str
    topic: str
    weight: float  # 日常权重
    docs: tuple[str, ...]
    lean: str = ""
    hot: int | None = None  # 近 7 天热词的档位（0 最高）
    hot_weight: float = 0.0


def _Q(text, topic, weight, docs, lean="", hot=None, hot_weight=0.0) -> Query:
    return Query(text, topic, weight, tuple(docs), lean, hot, hot_weight)


QUERIES: list[Query] = [
    # ============ 近 7 天热词 TOP10（日常权重同样靠前） ============
    _Q("迭代计划怎么排", "delivery", 14, ["zs01", "zc09", "zs12", "zs30", "zsw15", "zsw00"], "zhangsan", 0, 26),
    _Q("外包费用对账口径", "cost", 12, ["zs02", "zs14", "zs15", "zsw00", "zsw14", "zc11"], "zhangsan", 1, 20),
    _Q("测试策略怎么调整", "testing", 11, ["sq01", "sq06", "zs20", "sq02", "zc06", "sc01", "sqw00"], "", 2, 17),
    _Q("评审预约时间窗", "delivery", 9, ["zs05", "ls03", "ls02", "zsw02", "ls11"], "", 3, 13),
    _Q("交付异常分级", "risk", 7, ["zs04", "zc03", "ls07", "zsm03"], "zhangsan", 4, 10),
    _Q("值班交接班记录怎么写", "delivery", 7, ["ls01", "lc01", "ls04", "lc06"], "lisi", 5, 8),
    _Q("准时交付率口径", "metrics", 6, ["zs09", "rl03", "zs23", "rl01", "zsm05"], "", 6, 6),
    _Q("数据对账标准和差异处理", "data", 5, ["ww01", "ww08", "wc01", "ww10", "ww11"], "", 7, 5),
    _Q("人力空档怎么补位", "cost", 5, ["zs07", "zc10", "zsw01"], "zhangsan", 8, 3),
    _Q("技术债清理期间交付", "techdebt", 5, ["zs22", "zc05", "sq05", "zs06"], "zhangsan", 9, 2),
    # ============ 日常长尾：迭代计划 / 发布值班 ============
    _Q("需求优先级怎么定", "delivery", 6, ["zs11", "zs01", "zs30", "zsw15"], "zhangsan"),
    _Q("任务拆解 多项目并行", "delivery", 5, ["zs01", "zsw10", "ls09", "zs08"], "zhangsan"),
    _Q("节假日人力储备", "delivery", 5, ["zs12", "zsw06", "ls06", "lsw05"], "zhangsan"),
    _Q("跨代码仓重构发布", "delivery", 4, ["zs29", "ls08", "zs01"], "zhangsan"),
    _Q("需求排队 联调环境", "delivery", 5, ["zs06", "zsw05", "ls03", "ls02"], "zhangsan"),
    _Q("上线前检查清单", "delivery", 7, ["ls02", "ls03", "ls10", "ls11"], "lisi"),
    _Q("合并请求评审排队", "delivery", 7, ["ls03", "ls02", "zs05", "zsw02"], "lisi"),
    _Q("夜间发布值班", "delivery", 7, ["ls04", "lc06", "ls01", "lsw02"], "lisi"),
    _Q("线上巡检异常核查", "delivery", 5, ["ls05", "ls11", "ls01", "ls12"], "lisi"),
    _Q("人力紧张临时调整", "delivery", 5, ["ls06", "ls04", "ls02", "lsw05"], "lisi"),
    _Q("全量发布 灰度发布", "delivery", 4, ["ls09", "zs08", "ls02"], "lisi"),
    _Q("值班日报模板", "delivery", 4, ["ls11", "ls12", "ls01"], "lisi"),
    _Q("值班沟通话术", "delivery", 4, ["ls10", "ls01", "ls11"], "lisi"),
    # ============ 外包费用 / 外包供应商 ============
    _Q("外包供应商考核指标", "cost", 7, ["zs03", "ls07", "ls08", "zsw09"], "zhangsan"),
    _Q("人力闲置率怎么算", "cost", 5, ["zs07", "zsw01", "zs24"], "zhangsan"),
    _Q("外包费用差异原因", "cost", 6, ["zs14", "zs02", "zsw14", "zs15"], "zhangsan"),
    _Q("验收单结算单核对", "cost", 6, ["zs15", "zs02", "zsw10", "zsm01"], "zhangsan"),
    _Q("外包单价调整怎么沟通", "cost", 4, ["zs16", "zs02", "zsw14"], "zhangsan"),
    _Q("发布账号权限核对", "cost", 4, ["ls08", "zs03", "ls07"], "lisi"),
    _Q("效率专项复盘", "project", 5, ["zs24", "zs07", "zsw04", "zsm04"], "zhangsan"),
    # ============ 异常处理 ============
    _Q("交付质量问题怎么处理", "risk", 6, ["zs17", "zc03", "zsm01", "zs04"], "zhangsan"),
    _Q("进度延期怎么沟通", "risk", 6, ["zs18", "zs04", "ls10", "ls05"], "zhangsan"),
    _Q("共享环境故障怎么办", "risk", 6, ["zs19", "ls07", "zsm03", "zc01"], "zhangsan"),
    _Q("关键成员缺岗预案", "risk", 5, ["zs13", "zc04", "zsm03", "zs18"], "zhangsan"),
    _Q("核心链路日志抽查", "risk", 5, ["ls07", "zs19", "lsw04"], "lisi"),
    # ============ 技术债 / 测试 ============
    _Q("多项目并行 上下文隔离", "techdebt", 6, ["zs21", "zs06", "zc05", "zsw05"], "zhangsan"),
    _Q("新依赖版本过渡期怎么排期", "techdebt", 6, ["zs20", "zc06", "zs22", "zsm02"], "zhangsan"),
    _Q("备份介质防潮防损", "techdebt", 5, ["ww06", "ww02", "sq05"], "wangwu"),
    _Q("新模块怎么接入自动化测试", "testing", 7, ["sq02", "sc02", "sq01", "sqw01"], "sunqi"),
    _Q("Mock 数据替换注意什么", "testing", 6, ["sq03", "sq09", "sq02", "sqw02"], "sunqi"),
    _Q("缺陷版本追溯", "testing", 5, ["sq04", "sq07", "sq03"], "sunqi"),
    _Q("测试成本和覆盖率平衡", "testing", 5, ["sq08", "sq01", "sqw02"], "sunqi"),
    _Q("缺陷逃逸率上升 测试原因", "testing", 5, ["sq10", "sq01", "sq06", "sqw01"], "sunqi"),
    # ============ 数据分析 / 指标口径 ============
    _Q("指标口径文档怎么写", "metrics", 7, ["rl01", "rl03", "zs23", "zs09", "zsm05"], "zhaoliu"),
    _Q("项目看板指标口径", "metrics", 6, ["zs23", "zs09", "rl03", "rl05"], "zhangsan"),
    _Q("SQL 窗口函数", "metrics", 6, ["rl02", "zs25", "rc02"], "zhaoliu"),
    _Q("数据质量检查", "metrics", 6, ["rl07", "rl05", "rl06", "rlw02"], "zhaoliu"),
    _Q("数据看板设计", "metrics", 5, ["rl08", "rl11", "rl01", "rlw01"], "zhaoliu"),
    _Q("冷热分层比例怎么算", "metrics", 5, ["ww07", "wc03", "ww04"], "wangwu"),
    # ============ AI 工具 / 知识管理 ============
    _Q("AI 助手整理周报", "ai", 6, ["zs10", "zc12", "zc02", "zsw12"], "zhangsan"),
    _Q("AI 会议纪要", "ai", 5, ["zs27", "zc13", "zsm07"], "zhangsan"),
    _Q("文档命名和标签规范", "ai", 5, ["zs26", "zs28", "zs31", "zsw12"], "zhangsan"),
    _Q("知识库冷启动", "ai", 5, ["zs28", "zc08", "zc14", "zs26"], "zhangsan"),
    # ============ 数据管理 ============
    _Q("数据分层 冷热归档", "data", 7, ["ww02", "ww04", "ww08", "www02"], "wangwu"),
    _Q("数据导出核对", "data", 5, ["ww04", "ww08", "ww05"], "wangwu"),
    _Q("生产库操作安全", "data", 4, ["ww09", "ww12", "wwm01"], "wangwu"),
    # ============ 机房环境 / 安全准入（周八的领域：其他人很少检索） ============
    _Q("机房散热温控参数", "infra", 3, ["zb01", "bc01", "bc07"], "zhouba"),
    _Q("日志膨胀怎么控制", "infra", 3, ["zb01", "zb02", "bc02"], "zhouba"),
    _Q("生产环境访问准入流程", "security", 3, ["zb03", "zb04", "zb05", "bc03"], "zhouba"),
    _Q("堡垒机操作", "security", 3, ["zb04", "zb03", "bc04"], "zhouba"),
    _Q("安全事件隔离处置", "security", 3, ["zb05", "zb04", "bc05"], "zhouba"),
    _Q("补丁修复排期表", "security", 3, ["zb06", "zb05", "bc06"], "zhouba"),
]

HOT_QUERIES: list[Query] = sorted((q for q in QUERIES if q.hot is not None), key=lambda q: q.hot)  # type: ignore[arg-type]

# 各人的检索主题偏好（权重）—— 决定谁的文档更容易被谁检索到
AFFINITY: dict[str, dict[str, float]] = {
    "zhangsan": {"delivery": 30, "cost": 15, "risk": 10, "techdebt": 8, "testing": 8,
                 "metrics": 18, "ai": 9, "data": 5, "project": 2},
    "lisi": {"delivery": 60, "risk": 15, "cost": 15, "data": 10},
    "wangwu": {"delivery": 30, "data": 35, "risk": 15, "techdebt": 15, "cost": 5, "infra": 2},
    "zhaoliu": {"metrics": 40, "cost": 30, "delivery": 15, "ai": 15},
    "sunqi": {"testing": 50, "techdebt": 25, "data": 20, "infra": 1},
    "zhouba": {"infra": 55, "security": 45},
}

# 某些人检索时更偏向「别人的专业文档」的倍率（如张三常查发布值班类的文档 → 李四的文档被检索更多）
LEAN_BIAS: dict[str, dict[str, float]] = {
    "zhangsan": {"lisi": 2.2, "zhaoliu": 1.6},
    "wangwu": {"lisi": 1.6},
    "zhaoliu": {"zhangsan": 1.2},
}
