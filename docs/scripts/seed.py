"""演示数据种子：6 个演示账号 + 贴近业务的文档语料 + 由同一条时间线推导的协作 / 成长 / 事件数据。

用法（仓库根目录）：
  python -X utf8 docs/scripts/seed.py            # 库里没有 zhangsan 时完整生成；已有则打印提示后退出 0
  python -X utf8 docs/scripts/seed.py --reset    # 清空重建（drop_all + init_db；两张虚表先 DROP）

说明：
- 所有时间以运行时刻为基准倒推（事件回填近 120 天，账号注册与更早的建档随实体回填到 150~400 天前），
  任何数据都不会落在未来；固定随机种子，同一天内两次 --reset 各表行数一致；
- 库路径由 KB_DB_PATH 指定（见 server/config.py），脚本不依赖当前工作目录与 sys.argv[0]，
  可被启动器用 runpy 以 run_name="__main__" 在进程内运行（此时需先设好 KB_DB_PATH）；
- 建档索引统一走 server.services.search.reindex_document（嵌入后端按 KB_EMBED_BACKEND，
  默认 auto 使用仓库内预置的 bge-small-zh-v1.5 真实向量）；
- 积分流水由事件推导（口径与 services 层各写流程一致，遵守日上限）；勋章不直接插表，
  由成长服务 growth_overview 判定落库；
- 末尾打印「页面 × 关键指标」自检表，任何一项不达标以非 0 状态退出。

内容与生成逻辑在 seed_data/ 包内：
  accounts.py 演示账号 / API Key / 项目时间线   content/ 文档语料（手写核心文档 + 模板化周报 / 纪要 / 对话精华）
  topics.py 检索词库   plan.py 排期与事件规划   writer.py 落库   selfcheck.py 自检
"""
import argparse
import random
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # docs/scripts/ → 仓库根
SCRIPTS_DIR = Path(__file__).resolve().parent
for _p in (str(ROOT), str(SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from sqlmodel import Session, SQLModel, select  # noqa: E402

from server.db.models import User  # noqa: E402
from server.db.session import engine, get_connection, init_db  # noqa: E402
from server.services.embeddings import get_embedder  # noqa: E402
from seed_data.accounts import DEMO_PASSWORD, KEYS, USERS, USER_BY_NAME  # noqa: E402
from seed_data.content import build_corpus  # noqa: E402
from seed_data.plan import Planner  # noqa: E402
from seed_data.selfcheck import print_table, run_checks  # noqa: E402
from seed_data.timeutil import Clock  # noqa: E402
from seed_data.writer import write_plan  # noqa: E402

RANDOM_SEED = 20261127


def log(message: str) -> None:
    print(message, flush=True)


def _reset() -> None:
    init_db()  # 幂等：确保目录与表存在（get_connection 才能连上）
    # 两张虚表不在 metadata 里（drop_all 删不掉），先显式 DROP：
    # 残留向量行会与重建后从头起的 chunk rowid 撞 UNIQUE
    conn = get_connection()
    try:
        conn.execute("DROP TABLE IF EXISTS chunks_fts")
        try:
            conn.execute("DROP TABLE IF EXISTS chunks_vec")
        except Exception:  # noqa: BLE001 —— vec0 不可用（降级）时该表本就不存在
            pass
        conn.commit()
    finally:
        conn.close()
    SQLModel.metadata.drop_all(engine)
    init_db()
    log("已清空数据库并重建表结构")


def _prewarm_embedder() -> None:
    """后台线程先加载嵌入模型（约十秒），与时间线生成、建用户等步骤并行，缩短总耗时。"""
    threading.Thread(target=get_embedder, daemon=True, name="seed-embedder-prewarm").start()


def main() -> int:
    parser = argparse.ArgumentParser(prog="seed.py", description="PersonalKB 演示数据种子")
    parser.add_argument("--reset", action="store_true", help="清空所有表后重建演示数据")
    # parse_known_args：被启动器在进程内运行时，sys.argv 可能是启动器自己的参数，不应因此中断
    args, unknown = parser.parse_known_args()
    if unknown:
        log(f"[seed] 提示：忽略无法识别的参数 {unknown}（本脚本只接受 --reset）")
    started = time.perf_counter()

    if args.reset:
        _reset()
    else:
        init_db()  # 幂等建表（库不存在时也能直接 seed）
        with Session(engine) as session:
            if session.exec(select(User).where(User.username == "zhangsan")).first():
                log("演示数据已存在（用户 zhangsan），跳过。如需重建请加 --reset")
                return 0

    _prewarm_embedder()
    clock = Clock()
    corpus = build_corpus()
    plan = Planner(corpus, clock, rng=random.Random(RANDOM_SEED)).build()
    live = sum(1 for d in plan.docs.values() if d.deleted is None)
    log(f"[seed] 时间线：文档 {live} 篇 · 事件 {len(plan.actions)} 条（以 {clock.now:%Y-%m-%d %H:%M} 为基准倒推）")

    with Session(engine) as session:
        counts = write_plan(session, plan, log=log)

    with Session(engine) as session:
        report = run_checks(session, plan)

    log(
        "seed 完成：用户 {users} · 文档 {documents} · 贡献 {contributions} · API Key {api_keys} · 事件 {events}"
        " · 项目 {projects} · 项目分享 {doc_shares} · 点赞 {doc_likes} · 积分流水 {point_ledger}"
        " · 勋章解锁 {medal_unlocks} · 分块 {chunks}".format(**counts)
    )
    log(f"演示账号：{'、'.join(u.username for u in USERS)}（演示登录免密；密码哈希为占位密码 {DEMO_PASSWORD}）")
    for k in KEYS:
        if k.plaintext:
            log(f"内置演示密钥（{USER_BY_NAME[k.username].display_name} · {k.name}）：{k.plaintext}"
                "  ｜ 明文固定且随项目公开，仅供在本地演示环境直接验证 MCP")
    log("")
    log("==== 页面 × 关键指标 自检 ====")
    print_table(report.rows)
    for note in report.notes:
        log(f"备注：{note}")
    if report.failures:
        log("")
        log(f"自检未通过 {len(report.failures)} 项：")
        for f in report.failures:
            log(f"  - {f}")
    log("")
    log(f"总耗时 {time.perf_counter() - started:.1f}s")
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
