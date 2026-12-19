"""演示账号名册：演示登录通道放行哪些账号（服务端唯一的白名单来源）。

这些账号由 docs/scripts/seed.py 预置，可经 POST /api/auth/demo/login 免凭证登录，
仅用于本地演示环境。正式部署若不需要演示通道，应移除该端点或清空本元组。
"""

# 用户名须与 seed.py 预置的演示账号一致；新增演示账号时两处一起改
DEMO_USERNAMES: tuple[str, ...] = (
    "zhangsan",  # 张三 · 项目经理 · admin（默认演示身份）
    "lisi",      # 李四 · 前端工程师
    "wangwu",    # 王五 · 后端工程师
    "zhaoliu",   # 赵六 · 数据分析师
    "sunqi",     # 孙七 · 测试工程师
    "zhouba",    # 周八 · 运维工程师
)
DEMO_DEFAULT_USERNAME = "zhangsan"
