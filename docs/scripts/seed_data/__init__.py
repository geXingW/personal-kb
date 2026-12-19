"""演示数据内容与生成逻辑（入口仍是 docs/scripts/seed.py，本包只放数据与算法）。

模块分工：
- spec.py      DocSpec / 文档规格（内容模块的产出物）
- textutil.py  Markdown / 纯文本正文拼装、去标记、纯文本摘要
- timeutil.py  北京时区时钟、小时内分布、「此刻」倒推
- accounts.py  演示账号、API Key、项目与成员的时间线脚本
- topics.py    检索词库（主题 / 权重 / 相关文档）
- content/     文档语料（手写核心文档 + 模板化周报 / 纪要 / 对话精华）
- plan.py      排期与事件规划（一切写库数据由同一条时间线推导）
- writer.py    落库（建档走 reindex_document，积分由事件推导，勋章由成长服务判定）
- selfcheck.py 页面 × 关键指标自检
"""
