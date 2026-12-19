"""文档语料入口：build_corpus() 返回全部 DocSpec（含创建后会被删除的幽灵文档）。"""
from __future__ import annotations

from ..spec import DocSpec
from . import chats, extras, logistics, minutes, team, weekly


def build_corpus() -> list[DocSpec]:
    core = logistics.core_docs() + team.core_docs()  # 其余五人的幽灵文档直接在各自主函数里
    extras.apply_extras(core)  # 手写文档按补充要点表补足篇幅
    templated = weekly.weekly_docs() + minutes.minute_docs()
    ghosts = logistics.ghost_docs()
    by_key = {d.key: d for d in core + templated}
    conv = chats.chat_docs(by_key)
    everything = core + templated + conv + ghosts
    keys = [d.key for d in everything]
    dupes = sorted({k for k in keys if keys.count(k) > 1})
    assert not dupes, f"文档 key 重复: {dupes}"
    return everything


__all__ = ["build_corpus", "DocSpec"]
