<script setup>
/* 成长体系（#scr-growth）：{displayName}的知识农场
   - 等级路径 lvl-path（7 节点：done/cur/默认）
   - 成长概览 grow-hero（等级徽章 / 知识分 / 进度到 next）
   - 知识分规则表（行为 / 分值 / 每日上限；daily_cap null → 不限）
   - 勋章墙按 category 分 6 组（沉淀/共享/影响力/协作与极客/勤奋/隐藏彩蛋），MedalCard 网格 */
import { computed, onMounted, ref } from 'vue'
import { getGrowth } from '../api/growth'
import { useAuthStore } from '../stores/auth'
import Icon from '../components/Icon.vue'
import MedalCard from '../components/MedalCard.vue'

const auth = useAuthStore()

const loading = ref(true)
const data = ref(null)

onMounted(async () => {
  try {
    data.value = await getGrowth()
  } catch (e) {
    /* 已 toast */
  } finally {
    loading.value = false
  }
})

function fmtNum(n) {
  return Number(n || 0).toLocaleString('en-US')
}

/* ---------- 等级路径 ---------- */
const levels = computed(() => data.value?.levels || [])
const curLevel = computed(() => data.value?.level || null)

function lvlCls(lv) {
  if (!curLevel.value) return ''
  if (lv.no < curLevel.value.no) return 'done'
  if (lv.no === curLevel.value.no) return 'cur'
  return ''
}

/* ---------- 成长概览 ---------- */
const unlockedCount = computed(() => (data.value?.medals || []).filter((m) => m.unlocked).length)
const medalTotal = computed(() => (data.value?.medals || []).length)

const progressPct = computed(() => {
  const g = data.value
  if (!g) return 0
  if (!g.next) return 100
  const target = Number(g.next.min_points) || 1
  return Math.min(100, Math.round((Number(g.points) || 0) / target * 1000) / 10)
})
const nextGap = computed(() => {
  const g = data.value
  if (!g?.next) return 0
  return Math.max(0, Number(g.next.min_points) - Number(g.points || 0))
})

/* ---------- 知识分规则表 ---------- */
const rules = computed(() => data.value?.rules || [])

function capText(rule) {
  if (rule.daily_cap == null) return '不限'
  return `上限 ${rule.daily_cap} 分/天`
}

/* ---------- 勋章墙分组（已知 6 类按序，未知类兜底追加） ---------- */
const GROUP_ORDER = ['沉淀', '共享', '影响力', '协作与极客', '勤奋', '隐藏彩蛋']
const GROUP_TITLE = {
  沉淀: '🌱 沉淀类',
  共享: '🤝 共享类',
  影响力: '🔥 影响力类',
  协作与极客: '🚩 协作与极客类',
  勤奋: '📅 勤奋类',
  隐藏彩蛋: '🎁 隐藏彩蛋（获得前不显示条件）'
}

const medalGroups = computed(() => {
  const medals = data.value?.medals || []
  const byCat = {}
  medals.forEach((m) => {
    const c = m.category || '其他'
    ;(byCat[c] = byCat[c] || []).push(m)
  })
  const known = GROUP_ORDER.filter((c) => (byCat[c] || []).length)
  const extras = Object.keys(byCat).filter((c) => !GROUP_ORDER.includes(c))
  return [...known, ...extras].map((c) => ({
    key: c,
    title: GROUP_TITLE[c] || '🏅 ' + c,
    list: byCat[c],
    unlocked: byCat[c].filter((m) => m.unlocked).length
  }))
})

const hiddenCount = computed(
  () => (data.value?.medals || []).filter((m) => m.category === '隐藏彩蛋').length
)

const farmTitle = computed(() => `${auth.displayName || '我'}的知识农场`)
</script>

<template>
  <section class="view">
    <div class="view-head">
      <div>
        <h3>{{ farmTitle }}</h3>
        <p>持续沉淀，让知识生长</p>
      </div>
    </div>

    <!-- 骨架 -->
    <template v-if="loading">
      <div class="card" style="padding: 22px 24px; margin-bottom: 14px">
        <div class="sk sk-title" style="width: 30%"></div>
        <div class="sk sk-line" style="width: 88%; margin-top: 12px"></div>
        <div class="sk sk-line" style="width: 55%"></div>
      </div>
      <div class="card" style="padding: 26px 10px 8px; margin-bottom: 14px">
        <div style="display: grid; grid-template-columns: repeat(7, 1fr); gap: 8px">
          <div v-for="i in 7" :key="i" style="text-align: center">
            <div class="sk" style="width: 54px; height: 54px; border-radius: 50%; margin: 0 auto 9px"></div>
            <div class="sk sk-line" style="width: 60%; margin: 0 auto"></div>
          </div>
        </div>
      </div>
      <div class="card" style="padding: 20px">
        <div v-for="i in 5" :key="i" class="sk sk-line" style="margin: 12px 0"></div>
      </div>
    </template>

    <template v-else-if="data">
      <!-- 成长概览 hero -->
      <div class="card grow-hero hero-gap">
        <div class="grow-level">
          <div class="grow-lv-badge">
            <b>L{{ data.level?.no ?? 1 }}</b>
            <span>{{ data.level?.name || '' }}</span>
          </div>
          <div>
            <div style="font-size: 16px; font-weight: 700">{{ farmTitle }}</div>
            <div class="muted" style="font-size: 12.5px; margin-top: 2px">
              已解锁 <b style="color: var(--p600)">{{ unlockedCount }}</b> / {{ medalTotal }} 枚勋章 · 知识分
              <b style="color: var(--p600)">{{ fmtNum(data.points) }}</b>
            </div>
          </div>
        </div>
        <div class="grow-progress">
          <div style="display: flex; justify-content: space-between; font-size: 12.5px">
            <span class="muted">
              <template v-if="data.next">距下一级 <b style="color: var(--ink)">L{{ data.next.no }} {{ data.next.name }}</b></template>
              <template v-else>已达最高等级 <b style="color: var(--ink)">L{{ data.level?.no }} {{ data.level?.name }}</b></template>
            </span>
            <b class="mono" style="color: var(--p600)">
              {{ fmtNum(data.points) }}<template v-if="data.next"> / {{ fmtNum(data.next.min_points) }}</template>
            </b>
          </div>
          <div class="gp-track">
            <div class="gp-fill" :style="{ width: progressPct + '%' }"></div>
          </div>
          <div class="gp-meta">
            <span>知识分 {{ fmtNum(data.points) }}</span>
            <span>{{ data.next ? '还差 ' + fmtNum(nextGap) + ' 分' : '继续沉淀，保持领先' }}</span>
          </div>
        </div>
      </div>

      <!-- 成长等级路径 -->
      <div class="card hero-gap">
        <div class="card-head">
          <h4>
            <Icon name="sprout" :size="15" />成长等级
            <span class="sub">按累计知识分自动晋级 · 农场生长隐喻</span>
          </h4>
        </div>
        <div class="lvl-path">
          <div v-for="lv in levels" :key="lv.no" class="lvl" :class="lvlCls(lv)">
            <div class="lvl-badge">L{{ lv.no }}</div>
            <div class="lvl-name">{{ lv.name }}</div>
            <div class="lvl-pts">{{ fmtNum(lv.min_points) }} 分</div>
          </div>
        </div>
      </div>

      <!-- 知识分规则 -->
      <div class="card hero-gap">
        <div class="card-head">
          <h4>
            <Icon name="zap" :size="15" />知识分规则
            <span class="sub">全部由行为事件自动计算，实时到账</span>
          </h4>
        </div>
        <div class="tbl-wrap" style="padding: 6px 10px 10px">
          <table class="tbl">
            <thead>
              <tr><th>行为</th><th>分值</th><th>每日上限</th></tr>
            </thead>
            <tbody>
              <tr v-for="r in rules" :key="r.rule">
                <td><b style="font-size: 13px">{{ r.action }}</b></td>
                <td class="mono" style="color: var(--p600); font-weight: 700">+{{ r.points }}</td>
                <td class="muted">{{ capText(r) }}</td>
              </tr>
              <tr v-if="!rules.length">
                <td colspan="3" class="empty-sm">暂无规则数据</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- 勋章墙 -->
      <div class="card">
        <div class="card-head">
          <h4>
            <Icon name="award" :size="15" />勋章墙
            <span class="sub">{{ medalTotal }} 枚 · 4 档稀有度<template v-if="hiddenCount"> · 含 {{ hiddenCount }} 枚隐藏彩蛋</template></span>
          </h4>
          <div style="display: flex; gap: 6px; align-items: center">
            <span class="rar-tag common">铜 · 普通</span>
            <span class="rar-tag rare">蓝 · 稀有</span>
            <span class="rar-tag epic">紫 · 史诗</span>
            <span class="rar-tag gold">金 · 传奇</span>
          </div>
        </div>
        <div style="padding: 16px 18px 18px">
          <div v-for="g in medalGroups" :key="g.key" class="medal-group">
            <div class="group-head">
              <span class="group-title">{{ g.title }}</span>
              <span class="faint" style="font-size: 11.5px; font-variant-numeric: tabular-nums">{{ g.unlocked }}/{{ g.list.length }}</span>
            </div>
            <div class="medal-grid">
              <MedalCard v-for="m in g.list" :key="m.key" :medal="m" />
            </div>
          </div>
          <div v-if="!medalGroups.length" class="empty-sm">暂无勋章数据</div>
        </div>
      </div>
    </template>

    <!-- 加载失败兜底 -->
    <div v-else class="card">
      <div class="empty">
        <div class="em-ico"><Icon name="sprout" :size="30" /></div>
        <h5>成长数据加载失败</h5>
        <p>稍后刷新重试</p>
      </div>
    </div>
  </section>
</template>

<style scoped>
.hero-gap {
  margin-bottom: 14px;
}
.medal-group {
  margin-bottom: 18px;
}
.medal-group:last-child {
  margin-bottom: 0;
}
.group-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}
.group-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--muted);
}
.empty-sm {
  padding: 34px 16px;
  text-align: center;
  font-size: 12.5px;
  color: var(--faint);
}
</style>
