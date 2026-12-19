"""与AI 助手的对话精华（agent 来源）：模拟 kb_save_conversation 的存档格式（H1 标题 + 每条消息一个二级标题）。

两类来源：
- 知识库问答（grounded）：AI 助手的回答取自某一篇已有文档的要点（用户先有文档，后有对话）；
- 手写对话：问题与回答逐条写好。
两种都按「用户 / AI 助手」多轮组织，正文 300~1200 字。
"""
from __future__ import annotations

import re
from datetime import datetime

from ..spec import DocSpec, doc

_ITEM_RE = re.compile(r"^\s*(?:[-*+]\s+|\d+\.\s+|>\s?)")
_LEADS = (
    "我在知识库里找到了《{title}》，结合里面的内容，可以这样回答：",
    "这个问题在《{title}》里有比较完整的说明，我帮你把要点归纳一下：",
    "根据知识库里的《{title}》，主要有下面几点：",
)
_TAILS = (
    "如果需要，我可以把其中某一部分展开说明。",
    "以上内容来自你之前存入的文档，可以直接引用。",
    "你可以结合实际情况再做调整。",
)
_SECOND = (
    ("再帮我补充一下常见问题。",
     "last"),
    ("帮我把这次对话整理存档，并打上标签。",
     "save"),
    ("如果同事当面问我，我怎么简短地回答？",
     "short"),
)


def _message(lines: list[str]) -> str:
    """一条消息的正文：段落与列表之间空一行，读起来和真实回复一致。"""
    out: list[str] = []
    prev_item = False
    for raw in lines:
        ln = raw.rstrip()
        if not ln:
            continue
        is_item = ln.startswith("- ")
        if out and (is_item != prev_item):
            out.append("")
        out.append(ln)
        prev_item = is_item
    return "\n".join(out)


def conversation_md(title: str, turns: list[tuple[str, list[str]]]) -> str:
    """按 kb_save_conversation 的格式拼正文：# 标题 +（## 用户 / ## AI 助手）交替。"""
    parts = [f"# {title}"]
    for q, a_lines in turns:
        parts += ["", "## 用户", "", q.strip(), "", "## AI 助手", "", _message(a_lines)]
    return "\n".join(parts).rstrip() + "\n"


_TAIL_PUNCT = "；;。，,、"


def _core(text: str) -> str:
    """去掉条目末尾的标点（统一由调用方按位置补回）。"""
    return text.strip().rstrip(_TAIL_PUNCT).strip()


def _bullets(items: list[str]) -> list[str]:
    """要点列表：前面的条目以「；」结尾，最后一条以「。」结尾。"""
    out = []
    for i, x in enumerate(items):
        out.append(f"- {_core(x)}" + ("。" if i == len(items) - 1 else "；"))
    return out


def _shorten(text: str, limit: int = 72) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text.find("。", 24)
    if cut == -1:
        cut = text.find("；", 24)
    if cut != -1 and cut + 1 <= limit + 20:
        return text[: cut + 1]
    return text[:limit].rstrip("，、；") + "…"


def digest(content: str, want: int) -> list[str]:
    """取正文里的要点：优先取列表项（各小节均匀取），不足时补各小节的首句。"""
    bullets: list[str] = []
    paragraphs: list[str] = []
    in_code = False
    for raw in content.split("\n"):
        line = raw.rstrip()
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not line.strip() or line.startswith("#") or line.startswith("|"):
            continue
        if _ITEM_RE.match(line):
            text = _ITEM_RE.sub("", line).strip()
            if text:
                bullets.append(text)
        elif len(paragraphs) < 6 and not line.startswith("**时间**"):
            paragraphs.append(line.strip())

    def _spread(items: list[str], n: int) -> list[str]:
        if len(items) <= n:
            return list(items)
        picks, step = [], (len(items) - 1) / (n - 1)
        for i in range(n):
            picks.append(items[round(i * step)])
        return picks

    if len(bullets) >= want:
        return [_shorten(x) for x in _spread(bullets, want)]
    out = [_shorten(x) for x in bullets]
    for p in paragraphs:
        if len(out) >= want:
            break
        first = _shorten(p, 60)
        if first:
            out.append(first)
    return out[:want]


def _last_section_items(content: str, n: int, exclude: list[str]) -> list[str]:
    """取最后一个小节（常见是「常见问题 / 注意事项」）里还没用到的要点。"""
    sections, cur = [], []
    for line in content.split("\n"):
        if line.startswith("## "):
            if cur:
                sections.append(cur)
            cur = []
        else:
            cur.append(line)
    if cur:
        sections.append(cur)
    items = []
    for sec in reversed(sections):
        items = [_ITEM_RE.sub("", ln).strip() for ln in sec if _ITEM_RE.match(ln)]
        items = [x for x in items if x]
        if items:
            break
    used = {_core(x) for x in exclude}
    items = [x for x in items if _core(x) not in used]
    return [_shorten(x) for x in items[:n]]


def grounded_chat(
    key: str, owner: str, suffix: str, tags: list[str], topics: tuple[str, ...], slot: str,
    source_title: str, source_content: str, question: str, *, share: str = "", pop: int = 5,
    night: bool = False, variant: int = 0,
) -> DocSpec:
    """知识库问答型对话：回答取自 source 文档的要点。"""
    title = f"AI 助手对话精华：{suffix}"
    points = digest(source_content, 7)
    a1 = [_LEADS[variant % 3].format(title=source_title)] + _bullets(points) + [_TAILS[variant % 3]]
    q2, kind = _SECOND[variant % 3]
    if kind == "last":
        extra = _last_section_items(source_content, 4, points)
        if len(extra) < 3:  # 末节要点大多已用过：改取其余未用到的要点
            used = {_core(x) for x in points + extra}
            extra += [
                x for x in digest(source_content, 14) if _core(x) not in used
            ][: 4 - len(extra)]
        a2 = ["文档里还提到了这些容易遇到的情况，一并给你："] + _bullets(extra) + [
            "遇到类似情况可以对照处理。"
        ]
    elif kind == "save":
        a2 = [
            f"已经帮你把这次对话整理存档了，标题是《{title}》，标签是「{tags[0]}」「AI 对话」。",
            "你可以在「我的知识库」里查看；如果对同事有帮助，也可以贡献到团队共享库。",
        ]
    else:
        a2 = [f"可以先抓住最关键的一条回答：“{_core(points[0])}”。", "对方想了解更多，再补充下面几点："] + (
            _bullets(points[1:4])
        ) + ["这样既简短，也留下了深入的空间。"]
    content = conversation_md(title, [(question, a1), (q2, a2)])
    return doc(
        key, owner, title, content, tags=tags, source="agent", content_type="markdown",
        topics=topics, slot=slot, share=share, pop=pop, edits=0, night=night,
    )


def written_chat(
    key: str, owner: str, suffix: str, tags: list[str], topics: tuple[str, ...], slot: str,
    turns: list[tuple[str, list[str]]], *, share: str = "", pop: int = 5, night: bool = False,
    extra: list[str] | None = None,
) -> DocSpec:
    title = f"AI 助手对话精华：{suffix}"
    if extra:  # 追加到最后一条回答里
        q, a = turns[-1]
        turns = list(turns[:-1]) + [(q, list(a) + [x for x in extra])]
    return doc(
        key, owner, title, conversation_md(title, turns), tags=tags, source="agent",
        content_type="markdown", topics=topics, slot=slot, share=share, pop=pop, edits=0, night=night,
    )


def _turns(*pairs: tuple[str, list[str]]) -> list[tuple[str, list[str]]]:
    return [(q, [x for x in a if x]) for q, a in pairs]


# 个别对话最后一条回答再补充的要点（针对该对话主题手写，保证每篇不少于 300 字）
CHAT_EXTRA: dict[str, list[str]] = {
    "zc09": ["如果顺延的需求较多，排下一期时优先补上"],
    "zc11": ["协商结果以书面形式确认"],
    "zc13": ["每次复盘时回头看看以前的纪要，待办是否都闭环了"],
    "lc01": ["交接记录写完后自己先通读一遍"],
    "lc03": ["核查结果当天同步给需求方", "值班记录每周汇总一次"],
    "lc04": ["调整后的计划及时通知需求方"],
    "wc01": ["原因查明后及时修正数据", "抽查时留意表名和分区的标注是否清晰"],
    "wc03": ["不同业务表的分层比例分开看更有意义", "口径变化时在报表里注明"],
    "rc01": ["口径文档写完后请业务方过目一遍", "公式里的字段名与取数脚本保持一致"],
    "rc03": ["检查发现的问题记成清单，逐项跟进", "重要的报表每次出数前都跑一遍检查", "检查脚本和报表放在同一个地方维护"],
    "rc04": ["改版后保留一段新旧并行的时间"],
    "rc05": ["规则上线后定期回看误报的情况"],
    "sc02": ["过渡期间尽量减少接入自动化测试以外的改动", "接入顺利的模块可以把记录留作参考"],
    "bc02": ["巡查记录每周汇总一次", "日志采集程序重复上报要及时处理"],
    "bc04": ["堡垒机的操作记录按账号归档保存"],
    "bc06": ["排期表更新后通知到相关岗位", "每次补丁上线后观察服务的运行情况", "记录保存到下一个补丁周期", "有重大漏洞披露时及时评估是否需要提前修复"],
    "bc07": ["备件的使用情况每月清点一次"],
}


def _append_extra(spec: DocSpec) -> DocSpec:
    """把 CHAT_EXTRA 里的要点追加到最后一条AI 助手的回答末尾（文档以AI 助手的回答收尾）。"""
    extra = CHAT_EXTRA.get(spec.key)
    if extra:
        assert spec.content.rstrip().endswith("。"), spec.key  # 确认末尾确实是回答正文
        spec.content = spec.content.rstrip("\n") + "\n\n" + "\n".join(_bullets(extra)) + "\n"
    return spec


def chat_docs(by_key: dict[str, DocSpec]) -> list[DocSpec]:
    zs = "zhangsan"
    docs: list[DocSpec] = []

    def g(key, owner, suffix, tag, topics, slot, src, question, **kw):
        s = by_key[src]
        v = kw.pop("variant", len(docs))
        docs.append(grounded_chat(
            key, owner, suffix, [tag, "AI 对话"], topics, slot, s.title, s.content, question, **kw, variant=v
        ))

    # ---------- 张三：13 篇（streak 池内排在手写核心文档之前，保证「先有文档、后有问答」） ----------
    g("zc03", zs, "交付异常的分级标准怎么定", "异常处理", ("risk",), "streak", "zs04",
      "交付异常要怎么分级？响应时限一般怎么定比较合理？", pop=2, share="contrib")
    g("zc04", zs, "关键成员缺岗时要不要暂停发布", "应急预案", ("risk",), "streak", "zs13",
      "核心成员临时请假，明天的发布计划要不要先暂停一部分？", pop=3)
    g("zc05", zs, "技术债清理期间需求交付怎么安排", "技术债管理", ("techdebt",), "today", "zs22",
      "下周两个核心模块要清理技术债，需求交付怎么安排？", pop=1, variant=2)
    g("zc06", zs, "新依赖版本过渡期怎么排期", "技术债管理", ("techdebt", "testing"), "streak", "zs20",
      "核心依赖要升级大版本，过渡期的迭代计划应该怎么排？", pop=2)
    g("zc07", zs, "准时交付率怎么算才公平", "指标口径", ("metrics",), "streak", "zs09",
      "准时交付率有好几种算法，评价外包供应商用哪一种更公平？", pop=2, share="contrib")
    g("zc08", zs, "怎么让同事愿意用知识库", "知识管理", ("ai",), "streak", "zs28",
      "团队里只有几个人在用知识库，怎么让更多同事愿意把资料存进来？", pop=3)
    docs.append(written_chat(
        "zc01", zs, "夜班发布后服务失联怎么排查", ["异常处理", "AI 对话"], ("risk", "delivery"), "today", _turns(
            ("晚上十一点，夜班发布刚做完，有一个服务实例超过两个小时没有上报心跳，我该怎么排查？", [
                "可以按下面的顺序排查，先排除主机和网络原因：",
                "- 先看监控里实例的最后上线时间，判断是宕机、网络不通还是进程退出；",
                "- 登录主机确认进程状态和操作记录，看是否有人手工重启过；",
                "- 联系运维值班人员，核实机房网络和主机的情况；",
                "- 对照发布记录，看失联时间是否落在发布或重启的时间点。",
            ]),
            ("如果确认是有人为了赶进度，私自改了线上配置呢？", [
                "这属于不按约定流程操作的情况，建议这样处理：",
                "- 记录实例名称、时间和核实过程，形成书面记录；",
                "- 按发布值班的相关约定处理，并要求责任人整改；",
                "- 把这类情况补充到交接班记录里，提醒后续班次关注。",
                "如果情况反复出现，可以考虑在发布流程里约定配置变更的责任。",
                "类似情况在交接时重点说明。",
            ]),
        ), pop=4,
    ))
    docs.append(written_chat(
        "zc02", zs, "把今天的迭代记录整理成周报素材", ["周报", "AI 对话"], ("ai",), "yesterday", _turns(
            ("帮我把今天的迭代记录整理成周报素材：上午完成了 12 个需求的排入，联调环境 2 临时故障导致 3 个需求顺延，"
             "下午和两家外包供应商确认了节假日的人力。", [
                "已按周报的结构整理如下：",
                "- 本周完成：完成 12 个需求的排入；与两家外包供应商确认节假日人力。",
                "- 问题与风险：联调环境 2 临时故障，3 个需求顺延，已通知需求方。",
                "- 下周计划：复盘故障期间的排期调整；继续确认其余外包供应商的节假日人力。",
                "需要的话，我可以直接把这段内容合并到你的周报初稿里。",
            ]),
            ("先这样，周五再合并。", [
                "好的，我已经把这段素材单独存下来了，标题是《周报素材：排期与人力确认》，周五写周报时可以直接调用。",
                "到时候我会提醒你补充周三之后的进展。",
                "周报定稿前，我可以再帮你把数据核对一遍。",
            ]),
        ), pop=4,
    ))
    docs.append(written_chat(
        "zc09", zs, "迭代计划被临时打乱怎么办", ["迭代计划", "AI 对话"], ("delivery",), "streak", _turns(
            ("这一期迭代计划已经发出去了，现在有两个同事临时请假，我应该怎么调整？", [
                "可以按下面的思路处理：",
                "- 先看预留的缓冲和备用人力，能直接补上的优先补上；",
                "- 补不上的，按上线时间窗把待做需求排个先后，先保最紧的；",
                "- 看有没有可以合并的任务线，把小需求并到一起；",
                "- 调整后逐个通知外包供应商、开发和需求方，并更新计划版本。",
            ]),
            ("被顺延的需求方不满意怎么办？", [
                "先说明原因和新的时间点，再给出一个可以跟踪的承诺：",
                "- 告知具体原因，不回避问题；",
                "- 给出预计的上线时间和下一次同步的时间点；",
                "- 如果对方仍然不接受，就升级到双方负责人一起协调，看能否调用其他资源。",
                "关键是让对方感到事情有人在跟。",
                "调整结果同步给做排期的同事，并更新计划版本。",
            ]),
        ), pop=3,
    ))
    docs.append(written_chat(
        "zc10", zs, "人力空档怎么找补位", ["人力补位", "AI 对话"], ("cost",), "streak", _turns(
            ("我们组最近空档期比较多，经常有人在等任务，有什么办法找到补位的任务？", [
                "可以从几个方向入手：",
                "- 梳理近期排期，找出时间要求不高、可以拆出来的任务，主动去对接；",
                "- 和其他小组交换任务信息，互相补位；",
                "- 把主任务和补位任务打包，和外包供应商一起谈人力安排；",
                "- 先在一两个成员身上做小范围试点，跑通后再推广；",
                "- 让外包供应商也一起找，他们对人员的空闲时段更熟悉。",
            ]),
            ("补位任务需要注意什么？", [
                "主要有三点：",
                "- 技能要匹配：接手核心模块前要评估权限和数据安全的风险；",
                "- 时间要匹配：补位任务不能挤占本人主任务的交付节奏；",
                "- 方向要相近：偏离本人主职方向太远，反而得不偿失；",
                "- 任务清单定期更新，避免用到过时的任务信息；",
                "- 先算清楚闲置的人时成本，再决定投入多少精力。",
            ]),
        ), pop=1,
    ))
    docs.append(written_chat(
        "zc11", zs, "外包供应商说等待时间太长要加钱", ["费用对账", "AI 对话"], ("cost",), "streak", _turns(
            ("有外包供应商反映他们的人等待安排的时间太长，希望补偿，我应该怎么核实和处理？", [
                "建议分三步处理：",
                "- 核实：调取任务分派和工时记录，看实际到岗、开始投入的时间；",
                "- 判断：区分是我方任务和环境没准备好，还是人员未按约定时间到岗；",
                "- 处理：属于我方原因的，按约定协商；属于人员原因的，说明计费口径；",
                "- 把处理结果记入台账，下次遇到同类情况可以参考。",
            ]),
            ("以后怎么减少这类争议？", [
                "可以从制度和数据两方面入手：",
                "- 把等待时长的计算方式和补偿条件写进合作协议；",
                "- 完善到岗和离场时间的登记，让数据可查；",
                "- 通过任务排期和联调环境的预约，从源头减少等待；",
                "- 对等待时长较长的环节单独分析原因；",
                "- 定期把等待时长的数据同步给外包供应商。",
            ]),
        ), pop=2,
    ))
    docs.append(written_chat(
        "zc12", zs, "周报提示词怎么写", ["提示词", "AI 对话"], ("ai",), "streak", _turns(
            ("帮我写一个用 AI 整理周报的提示词，要求它不要自己编数据。", [
                "可以用下面这个模板：",
                "> 请根据下面的工作记录整理一份周报初稿，分为本周完成、数据观察、问题与风险、下周计划四部分。"
                "每部分用条目列出，数据保持原样，没有提到的内容不要补充。",
                "使用时有几个小技巧：",
                "- 素材按日期顺序粘贴，效果更好；",
                "- 数据让它原样引用，不要估算；",
                "- 生成后自己核对一遍数字和事项。",
            ]),
            ("如果我本周还没有整理素材呢？", [
                "可以先把散落的记录按日期粘给我，例如迭代记录、异常台账和对账进度，我来帮你按周报的结构归类。",
                "归类之后的版本你再补充缺少的信息，会比从零开始写快很多。",
                "另外，素材越完整，初稿的质量越高，建议当天的记录当天整理。",
            ]),
        ), pop=3, night=True,
    ))
    docs.append(written_chat(
        "zc13", zs, "会议纪要提示词", ["提示词", "会议纪要"], ("ai",), "streak", _turns(
            ("帮我写一个整理会议纪要的提示词，要求待办事项有负责人和时间。", [
                "可以用下面这个模板：",
                "> 请把下面的会议笔记整理成纪要，分为议题、讨论要点、决议事项、遗留问题四部分。"
                "决议事项用表格列出，包含事项、负责人、完成时间三列。只整理笔记里出现的内容，没有提到的不要补充。",
                "模板里的四个部分可以按会议类型增减，例如例会可以去掉「遗留问题」。",
            ]),
            ("整理完之后我还需要做什么？", [
                "建议做三件事：",
                "- 核对：补充 AI 没有听到的背景，确认负责人和时间没有写错；",
                "- 确认：把待办事项发给相关责任人确认；",
                "- 归档：存入知识库并打上「会议纪要」标签，标题带上日期，方便以后检索；",
                "- 纪要存档后，把待办事项加进自己的任务清单。",
            ]),
        ), pop=4,
    ))
    docs.append(written_chat(
        "zc14", zs, "给新同事讲迭代计划，怎么讲更清楚", ["迭代计划", "AI 对话"], ("delivery",), "streak", _turns(
            ("下周要给新来的同事讲迭代计划怎么编制，我应该怎么组织内容？", [
                "建议按“为什么、怎么做、常见坑”的顺序来讲：",
                "- 先说明迭代计划在排期里的作用，让新人明白为什么要认真做；",
                "- 再按信息准备、编制步骤、优先级判定、常见问题四步讲；",
                "- 每一步配一个当期的真实例子，比讲概念更容易懂；",
                "- 最后留出提问时间。",
            ]),
            ("有什么资料可以直接发给他们吗？", [
                "知识库里有几篇很适合新人入门：",
                "- 《迭代计划编制指南（示例）》：完整的编制思路和步骤；",
                "- 《需求优先级判定：线上问题、重点需求与常规迭代》：人力不够用时的取舍规则；",
                "- 《迭代计划自检清单》：每期发计划前的检查项。",
                "建议先看第一篇，再结合实际计划练习一遍。",
                "讲完之后留一个小练习，让他们试着自己排一期的计划，你在旁边看。",
            ]),
        ), pop=4,
    ))

    # ---------- 李四：6 篇 ----------
    ls = "lisi"
    g("lc01", ls, "值班交接班记录怎么写才不漏", "发布值班", ("delivery",), "run7", "ls01",
      "我刚接手发布值班，交接班记录应该怎么写才不会漏事情？", variant=0)
    g("lc02", ls, "评审排队太久大家有情绪怎么办", "上线检查", ("delivery",), "run7", "ls03",
      "评审排队时间长、大家有情绪，流程上有什么可以优化的地方？", variant=1)
    g("lc03", ls, "发布后线上异常怎么核查", "线上巡检", ("delivery", "risk"), "run7", "ls05",
      "发布后巡检发现接口耗时明显高于基线，应该按什么步骤核查？", variant=2)
    g("lc04", ls, "人力紧张先保哪个需求", "资源管理", ("delivery",), "run7", "ls06",
      "明天人手不够用，临时调整应该按什么顺序安排？", variant=0)
    g("lc05", ls, "核心链路日志怎么看", "链路监控", ("risk",), "run7", "ls07",
      "抽查核心链路的日志时，主要看哪几个方面？", variant=1)
    g("lc06", ls, "夜间值班要注意什么", "夜间值班", ("delivery",), "day:40", "ls04",
      "下周轮到我值夜班，需要提前准备什么？", variant=2)

    # ---------- 王五：3 篇 ----------
    ww = "wangwu"
    g("wc01", ww, "数据对账差异怎么查原因", "数据对账", ("data",), "run7", "ww08",
      "这次对账出了好几笔差异，应该从哪里开始查原因？", variant=0)
    g("wc02", ww, "备份介质受潮风险高怎么办", "数据管理", ("data", "techdebt"), "run7", "ww06",
      "连续下雨，存放备份磁带的房间湿度偏高，应该怎么处理？", variant=1)
    g("wc03", ww, "冷热分层比例怎么算", "冷热分层", ("data", "metrics"), "run7", "ww07",
      "冷热分层比例的公式是什么？口径上要注意什么？", variant=2)

    # ---------- 赵六：5 篇 ----------
    rl = "zhaoliu"
    g("rc01", rl, "指标口径文档要写什么", "指标口径", ("metrics",), "run7", "rl01",
      "领导让我写一份指标口径文档，应该包含哪些内容？", variant=0)
    docs.append(written_chat(
        "rc02", rl, "窗口函数和分组聚合有什么区别", ["SQL", "AI 对话"], ("metrics",), "run7", _turns(
            ("窗口函数和 GROUP BY 有什么区别？什么时候该用窗口函数？", [
                "两者的区别主要在于行数是否被合并：",
                "- GROUP BY 会把多行合并成一行，每个分组只剩一条结果；",
                "- 窗口函数保留原来的每一行，只是在每行上附加一个计算结果；",
                "- 想看明细的同时看到排名、占比或与上一行的差值时，用窗口函数更合适。",
            ]),
            ("能举个业务上的例子吗？", [
                "比如分析各评审环节的等待时长：",
                "- 用 GROUP BY 可以算出每个评审环节的平均等待时长；",
                "- 用窗口函数可以在保留每条记录的同时，标出它在所属区域内按等待时长的排名；",
                "- 还能算出每个评审环节等待时长占全体的比例，直接看出问题集中在哪里；",
                "- 取数脚本里可以先把窗口函数的结果放进子查询，再加筛选条件。",
            ]),
        ), pop=3, night=True,
    ))
    g("rc03", rl, "数据质量要检查哪些", "数据质量", ("metrics",), "run7", "rl07",
      "做分析之前，数据质量一般要检查哪几个方面？", variant=2)
    g("rc04", rl, "看板放多少图表合适", "数据看板", ("metrics",), "run7", "rl04",
      "做一个给管理层看的看板，图表数量和布局上有什么建议？", variant=0)
    g("rc05", rl, "异常检测的阈值怎么定", "异常检测", ("metrics",), "run7", "rl06",
      "想用简单的规则发现数据异常，阈值应该怎么定？", variant=1)

    # ---------- 孙七：3 篇 ----------
    sq = "sunqi"
    g("sc01", sq, "核心模块测试策略什么时候要调", "核心模块", ("testing",), "run7", "sq01",
      "核心模块的测试策略，一般出现哪些情况时需要调整？", variant=0)
    g("sc02", sq, "新模块接入自动化测试要几天", "新模块接入", ("testing",), "run7", "sq02",
      "新模块接入自动化测试一般要几天？各阶段比例怎么定？", variant=1)
    g("sc03", sq, "换 Mock 数据要注意什么", "测试数据", ("testing",), "run7", "sq03",
      "测试时想用 Mock 数据替换真实数据，需要注意哪些方面？", variant=2)

    # ---------- 周八：8 篇（间隔排期，不形成连续 7 天） ----------
    zb = "zhouba"
    g("bc01", zb, "机房温控参数怎么设", "机房环境", ("infra",), "day:48", "zb01",
      "机房不同季节的参考温度大概设多少？散热上要注意什么？", variant=0)
    g("bc02", zb, "夏季日志量暴涨怎么控制", "日志治理", ("infra",), "day:44", "zb02",
      "夏天机房里日志量涨得特别快，和降温有冲突，应该怎么处理？", variant=1)
    g("bc03", zb, "生产环境访问申请的步骤", "准入流程", ("security",), "day:38", "zb03",
      "申请生产环境访问权限，需要走哪些步骤？", variant=2)
    g("bc04", zb, "堡垒机操作的注意事项", "堡垒机", ("security",), "day:33", "zb04",
      "堡垒机操作生产环境时，最容易漏掉哪些环节？", variant=0)
    g("bc05", zb, "发现可疑登录怎么处理", "应急处置", ("security",), "day:27", "zb05",
      "发现有账号异地登录了生产环境，现场应该先做什么？", variant=1)
    g("bc06", zb, "补丁修复排期表多久更新一次", "补丁管理", ("security",), "day:20", "zb06",
      "补丁修复排期表一般什么情况下需要更新？", variant=2)
    docs.append(written_chat(
        "bc07", zb, "空调和新风系统怎么维护", ["机房环境", "AI 对话"], ("infra",), "day:12", _turns(
            ("夏天快到了，机房的空调和新风系统需要做哪些维护？", [
                "建议在高温来临前完成一次全面检查：",
                "- 空调：清洗滤网和冷凝器，检查制冷剂压力和压缩机运转情况；",
                "- 新风系统：清理新风口和过滤网，检查皮带松紧和水管是否漏水；",
                "- 控制系统：核对温湿度传感器读数，测试告警和切换是否正常；",
                "- 备件：准备好常用的滤网、皮带和传感器；",
                "- 冷凝水管路清洗并确认排水通畅。",
            ]),
            ("日常巡检要看哪些？", [
                "日常巡检主要关注运行状态：",
                "- 听声音有无异常，看压缩机运转是否平稳；",
                "- 看滤网是否脏堵，有无结露和漏水；",
                "- 比较机柜前后的温度差，判断送风是否均匀；",
                "- 把异常情况记入巡检记录；",
                "- 巡检结果与上周对比，看是否有变差的趋势；",
                "- 维护记录写进设备档案，方便下次对比；",
                "- 发现磨损严重的部件及时更换。",
            ]),
        ), pop=2,
    ))
    docs.append(written_chat(
        "bc08", zb, "环境监控报警怎么处理", ["机房环境", "AI 对话"], ("infra",), "day:4", _turns(
            ("半夜机房温度报警了，我到现场应该先看什么？", [
                "到现场后可以按这个顺序检查：",
                "- 先看服务器状态：有无过热告警、降频或宕机的机器；",
                "- 再看监控系统：当前的温度读数、空调运行状态和报警类型；",
                "- 然后看设备：空调是否运转、送风是否正常、有无停电；",
                "- 最后看外界：夜间温湿度和大风情况；",
                "- 查看其他机柜或机房是否有类似情况。",
            ]),
            ("如果暂时找不到原因呢？", [
                "先把环境恢复到安全状态，再排查原因：",
                "- 手动调整到合适的制冷状态，避免机房过热或过冷；",
                "- 记录报警时间、读数和处理过程；",
                "- 通知值班负责人，必要时请设备维修人员到场；",
                "- 天亮后复盘，看是否需要调整报警阈值；",
                "- 处理过程完整记入值班记录；",
                "- 报警阈值根据季节适当调整；",
                "- 每周回看一次报警记录，找出高频原因。",
            ]),
        ), pop=2,
    ))
    return [_append_extra(d) for d in docs]
