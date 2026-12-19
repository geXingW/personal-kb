"""演示账号、API Key、项目与成员的时间线脚本（全部以「运行时刻」倒推的天数表示）。"""
from __future__ import annotations

from dataclasses import dataclass, field

DEMO_PASSWORD = "demo1234"  # 占位密码：密码登录已下线，仅留哈希

# 内置演示密钥：明文固定且随项目公开，使用者不必自己建 Key 就能直接验证 MCP（只对运行过 seed.py 的演示库有效）。
# 属演示账号张三、名称「AI 助手」；库里与其它密钥一样只落前缀与哈希（writer._apply 的 key_create 分支）。
# 仅限本地演示——正式部署不要运行 seed.py，库里不会预置任何密钥。
BUILT_IN_DEMO_KEY = "kb_sk_FBRX60XKqTVTMMOFo0TDX4pwhGtDcre3znPPhHTvhy8"


@dataclass(frozen=True)
class UserSpec:
    username: str
    display_name: str
    post: str
    role: str
    registered_days_ago: int  # 150~400 天前注册
    night_ok: bool  # 是否允许凌晨 0~5 点的沉淀 / 检索事件（月下耕耘）
    login_via: str  # login 事件 detail.via：demo / dingtalk
    weekday_searches: float  # 工作日日均检索次数（周末约 0.4 倍）
    today_searches: int  # 「今天」的检索次数（固定，保证今日面板有数）
    run7: int | None = None  # 连续 7 天沉淀的起始日（天前）；None 表示不安排


USERS: list[UserSpec] = [
    UserSpec("zhangsan", "张三", "项目经理", "admin", 380, True, "demo", 11.0, 6),
    UserSpec("lisi", "李四", "前端工程师", "member", 330, True, "dingtalk", 7.0, 5, run7=12),
    UserSpec("wangwu", "王五", "后端工程师", "member", 300, False, "dingtalk", 5.5, 4, run7=15),
    UserSpec("zhaoliu", "赵六", "数据分析师", "member", 240, True, "dingtalk", 5.5, 3, run7=9),
    UserSpec("sunqi", "孙七", "测试工程师", "member", 190, False, "dingtalk", 5.0, 2, run7=18),
    UserSpec("zhouba", "周八", "运维工程师", "member", 150, False, "dingtalk", 2.5, 1),
]
USER_BY_NAME = {u.username: u for u in USERS}


@dataclass(frozen=True)
class KeySpec:
    username: str
    name: str
    created_day: int  # 天前创建
    last_used_day: int  # 最近使用（天前，晚于创建）
    revoked_day: int | None = None  # 天前吊销（晚于最近使用）
    plaintext: str | None = None  # 内置密钥的明文；None = 现场随机生成、明文即弃


KEYS: list[KeySpec] = [
    KeySpec("zhangsan", "Cursor", 118, 41, 40),
    KeySpec("zhangsan", "Claude Desktop", 96, 3),
    KeySpec("zhangsan", "AI 助手", 28, 0, plaintext=BUILT_IN_DEMO_KEY),
    KeySpec("lisi", "办公助手", 100, 1),
    KeySpec("lisi", "测试密钥", 55, 55, 54),
    KeySpec("wangwu", "Claude Desktop", 60, 6),
    KeySpec("zhaoliu", "办公助手", 85, 2),
    KeySpec("zhaoliu", "Cursor", 40, 12),
    KeySpec("sunqi", "办公助手", 50, 4),
    KeySpec("zhouba", "Cursor", 55, 9),
]


@dataclass
class ProjectSpec:
    pid: str  # 内部标识：P1~P6 存续，PX 为已解散的项目
    name: str
    description: str
    owner: str
    created_day: int
    joins: list[tuple[int, list[str]]] = field(default_factory=list)  # (天前, 加入的用户名)
    leaves: list[tuple[int, str, str]] = field(default_factory=list)  # (天前, 用户名, via: quit / remove)
    dissolved_day: int | None = None


PROJECTS: list[ProjectSpec] = [
    ProjectSpec(
        "P1", "交付效率提升专项",
        "跨职能专项：端到端交付效率提升的方案沉淀、数据口径与跟踪复盘。",
        "zhangsan", 114,
        joins=[(114, ["lisi", "wangwu"]), (108, ["zhaoliu"]), (90, ["sunqi"])],
    ),
    ProjectSpec(
        "PX", "旧版项目周报模板迁移专项",
        "把旧版项目周报模板迁移到新口径的临时专项，任务完成后已解散。",
        "zhangsan", 96,
        joins=[(96, ["lisi", "zhaoliu"])],
        dissolved_day=71,
    ),
    ProjectSpec(
        "P5", "指标口径治理",
        "统一各项交付指标的统计口径，沉淀指标字典与取数逻辑。",
        "zhaoliu", 82,
        joins=[(82, ["zhangsan", "wangwu"]), (60, ["sunqi", "zhouba"])],
        leaves=[(47, "zhouba", "remove")],
    ),
    ProjectSpec(
        "P3", "技术债治理协同",
        "开发、测试与运维之间的协同：依赖升级、发布计划与环境衔接。",
        "sunqi", 74,
        joins=[(74, ["zhangsan", "lisi"]), (52, ["wangwu", "zhouba"])],
    ),
    ProjectSpec(
        "P2", "发布流程可视化推进",
        "推进发布过程状态可视化：线上巡检、异常提醒与发布记录电子化。",
        "lisi", 46,
        joins=[(46, ["zhangsan", "wangwu"]), (30, ["zhaoliu"])],
    ),
    ProjectSpec(
        "P4", "生产环境安全提升",
        "生产环境安全相关的流程、记录与应急处置经验沉淀。",
        "zhouba", 38,
        joins=[(38, ["sunqi"]), (21, ["lisi"])],
    ),
    ProjectSpec(
        "P6", "数据管理标准化试点",
        "数据管理标准化的试点项目：对账、分层与导出流程的统一。",
        "wangwu", 24,
        joins=[(24, ["zhangsan", "lisi", "zhaoliu"])],
        leaves=[(12, "zhaoliu", "quit")],
    ),
]
PROJECT_BY_ID = {p.pid: p for p in PROJECTS}
