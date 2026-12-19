<script setup>
/* 数据统计 · 个人统计（#scr-stats）
   - 4 张 StatCard + 检索活跃度折线（渐变面积）+ 来源构成环形 + 高频检索词横条 + 最近动态时间线
   - 事件 → 中文文案自研映射（标题加粗、内容转义防注入）
   - 「全局看板」分段切换 → /board */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { getMyStats } from '../api/stats'
import { lineChartSVG, donutSVG } from '../utils/charts'
import { eventLabel, relativeTime, srcLabel } from '../utils/format'
import Icon from '../components/Icon.vue'
import StatCard from '../components/StatCard.vue'

const router = useRouter()

const loading = ref(true)
const stats = ref(null)

onMounted(async () => {
  try {
    stats.value = await getMyStats()
  } catch (e) {
    /* 已 toast */
  } finally {
    loading.value = false
  }
})

/* ---------- StatCard 四件套 ---------- */
const cards = computed(() => [
  { icon: 'doc', color: 'c1', value: stats.value?.total_docs ?? 0, label: '总文档' },
  { icon: 'plus', color: 'c2', value: stats.value?.month_writes ?? 0, label: '本月新增' },
  { icon: 'share', color: 'c3', value: stats.value?.contributing ?? 0, label: '贡献文档' },
  { icon: 'search', color: 'c4', value: stats.value?.total_searches ?? 0, label: '累计检索' }
])

/* ---------- 检索活跃度趋势（近 30 天，单系列 + 渐变面积） ---------- */
const trendDays = computed(() => {
  const d = stats.value?.trend?.days
  return Array.isArray(d) ? d : []
})

function alignSeries(arr) {
  const n = trendDays.value.length
  const src = Array.isArray(arr) ? arr : []
  return Array.from({ length: n }, (_, i) => Number(src[i]) || 0)
}

const searchSeries = computed(() => alignSeries(stats.value?.trend?.search))

const trendSvg = computed(() => {
  if (loading.value || trendDays.value.length < 2) return ''
  const svg = lineChartSVG([{ name: '检索次数', data: searchSeries.value }], trendDays.value)
  return typeof svg === 'string' && !svg.includes('NaN') ? svg : ''
})

const dailyAvg = computed(() => {
  const s = searchSeries.value
  if (!s.length) return '0'
  return (s.reduce((a, v) => a + v, 0) / s.length).toFixed(1)
})

/* ---------- 来源构成环形 ---------- */
const SRC_COLORS = { manual: 'var(--p500)', upload: 'var(--info)', agent: 'var(--purple)' }

const sourceRows = computed(() => {
  const sb = stats.value?.source_breakdown
  const map = {}
  if (Array.isArray(sb)) sb.forEach((r) => (map[r.source] = Number(r.count) || 0))
  return ['manual', 'upload', 'agent'].map((k) => ({
    key: k,
    name: srcLabel[k] || k,
    color: SRC_COLORS[k],
    count: map[k] || 0
  }))
})

const docTotal = computed(() => {
  const t = Number(stats.value?.total_docs)
  if (Number.isFinite(t)) return t
  return sourceRows.value.reduce((a, s) => a + s.count, 0)
})

const donutSvg = computed(() => {
  if (loading.value) return ''
  const parts = sourceRows.value
    .filter((s) => s.count > 0)
    .map((s) => ({ name: s.name, val: s.count, color: s.color }))
  if (!parts.length) return '' // 无文档时不画环，模板显示空态
  const svg = donutSVG(parts, { num: docTotal.value, label: '篇文档' })
  return typeof svg === 'string' && !svg.includes('NaN') ? svg : ''
})

function pctOf(row) {
  return docTotal.value > 0 ? Math.round((row.count / docTotal.value) * 100) : 0
}

/* ---------- 高频检索词 TOP5 ---------- */
const queryRows = computed(() => {
  const list = stats.value?.top_queries
  return (Array.isArray(list) ? list : []).map((r) => ({ query: r.query || '—', count: Number(r.count) || 0 }))
})
const queryMax = computed(() => Math.max(1, ...queryRows.value.map((r) => r.count)))

/* ---------- 最近动态（事件 → 中文，标题加粗，内容转义） ---------- */
const events = computed(() => {
  const list = stats.value?.recent_events
  return Array.isArray(list) ? list : []
})

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
}
function b(s) {
  return '<b>' + esc(s) + '</b>'
}
const who = (d) => d.display_name || d.name || d.username || '…'

function evText(ev) {
  const t = ev?.type || ''
  const d = ev?.detail || {}
  switch (t) {
    case 'search':
      return '检索了「' + b(d.query || '…') + '」' + (d.hits != null ? ' · 命中 ' + esc(d.hits) + ' 条' : '')
    case 'doc_create':
      return '创建了文档 ' + b(d.title || '…')
    case 'doc_update':
      return '更新了文档 ' + b(d.title || '…')
    case 'doc_delete':
      return '删除了文档 ' + b(d.title || '…')
    case 'upload':
      return '上传了文档 ' + b(d.title || d.filename || '…')
    case 'contribute':
      return '贡献了 ' + b(d.title || '…') + ' 到团队共享库'
    case 'revoke':
      return '撤回了 ' + b(d.title || '…') + ' 的团队共享'
    case 'project_create':
      return '创建了项目「' + b(d.project || d.name || '…') + '」'
    case 'project_dissolve':
      return '解散了项目「' + b(d.project || d.name || '…') + '」'
    case 'like':
      return '点赞了 ' + b(d.title || '…')
    case 'unlike':
      return '取消点赞 ' + b(d.title || '…')
    case 'doc_share':
      return '分享 ' + b(d.title || '…') + ' 到项目'
    case 'doc_unshare':
      return '将 ' + b(d.title || '…') + ' 移出项目'
    case 'member_add':
      return '添加了成员 ' + b(who(d))
    case 'member_remove':
      return '移除了成员 ' + b(who(d))
    case 'key_create':
      return '生成了 API 密钥「' + b(d.name || '…') + '」'
    case 'key_revoke':
      return '吊销了 API 密钥 ' + esc(d.key_prefix || '') + '…'
    case 'login':
      return '登录了系统'
    case 'register':
      return '注册了账号'
    default:
      return esc(eventLabel[t] || t)
  }
}
</script>

<template>
  <section class="view">
    <div class="view-head">
      <div>
        <h3>数据统计</h3>
        <p>个人知识资产与平台活跃度</p>
      </div>
      <div class="head-actions">
        <div class="seg">
          <button class="seg-item on">个人统计</button>
          <button class="seg-item" @click="router.push('/board')">全局看板</button>
        </div>
      </div>
    </div>

    <!-- 四卡统计 -->
    <div v-if="loading" class="stat-grid">
      <div v-for="i in 4" :key="i" class="card stat-card">
        <div class="sk" style="width: 44px; height: 44px; border-radius: 11px"></div>
        <div style="flex: 1">
          <div class="sk sk-title" style="width: 54%; margin-bottom: 6px"></div>
          <div class="sk sk-line" style="width: 38%"></div>
        </div>
      </div>
    </div>
    <div v-else class="stat-grid">
      <StatCard v-for="c in cards" :key="c.label" :icon="c.icon" :color="c.color" :value="c.value" :label="c.label" />
    </div>

    <!-- 趋势 + 来源构成 -->
    <div class="stats-grid2 col-17">
      <div class="card">
        <div class="card-head">
          <h4><Icon name="trend" :size="15" />检索活跃度<span class="sub">近 30 天</span></h4>
          <span class="badge gray">日均 {{ dailyAvg }} 次</span>
        </div>
        <div class="chart-pad">
          <div v-if="loading" class="sk" style="height: 210px"></div>
          <div v-else-if="trendSvg" v-html="trendSvg"></div>
          <div v-else class="empty-sm">暂无检索记录</div>
        </div>
      </div>
      <div class="card">
        <div class="card-head">
          <h4><Icon name="layers" :size="15" />文档来源构成</h4>
        </div>
        <div class="donut-pad">
          <template v-if="loading">
            <div class="sk" style="width: 156px; height: 156px; border-radius: 50%"></div>
          </template>
          <template v-else-if="donutSvg">
            <div class="donut-box" v-html="donutSvg"></div>
            <div class="chart-legend lg-center">
              <span v-for="s in sourceRows" :key="s.key" class="lg">
                <span class="sw" :style="{ background: s.color }"></span>{{ s.name }} {{ pctOf(s) }}%
              </span>
            </div>
          </template>
          <div v-else class="empty-sm">还没有文档</div>
        </div>
      </div>
    </div>

    <!-- 高频检索词 + 最近动态 -->
    <div class="stats-grid2 col-11">
      <div class="card">
        <div class="card-head">
          <h4><Icon name="search" :size="15" />高频检索词 TOP5<span class="sub">近 30 天</span></h4>
        </div>
        <div class="bars-pad">
          <div v-if="loading">
            <div v-for="i in 5" :key="i" class="sk sk-line" style="margin: 12px 0"></div>
          </div>
          <template v-else-if="queryRows.length">
            <div v-for="r in queryRows" :key="r.query" class="bar-row">
              <span class="br-label">{{ r.query }}</span>
              <div class="br-track">
                <div class="br-fill" :style="{ width: Math.round((r.count / queryMax) * 100) + '%' }"></div>
              </div>
              <span class="br-val">{{ r.count }} 次</span>
            </div>
          </template>
          <div v-else class="empty-sm">暂无检索记录</div>
        </div>
      </div>
      <div class="card">
        <div class="card-head">
          <h4><Icon name="clock" :size="15" />最近动态</h4>
        </div>
        <div class="tl-pad">
          <div v-if="loading">
            <div v-for="i in 4" :key="i" class="sk sk-line" style="margin: 14px 0"></div>
          </div>
          <div v-else-if="events.length" class="tl">
            <div v-for="(ev, i) in events" :key="i" class="tl-item">
              <div class="tl-time">{{ relativeTime(ev.created_at) }}</div>
              <div class="tl-text" v-html="evText(ev)"></div>
            </div>
          </div>
          <div v-else class="empty-sm">暂无操作动态</div>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.stats-grid2 {
  display: grid;
  gap: 14px;
  margin-bottom: 14px;
}
.stats-grid2.col-17 {
  grid-template-columns: 1.7fr 1fr;
}
.stats-grid2.col-11 {
  grid-template-columns: 1fr 1fr;
}
@media (max-width: 1100px) {
  .stats-grid2.col-17,
  .stats-grid2.col-11 {
    grid-template-columns: 1fr;
  }
}
.chart-pad {
  padding: 18px 20px 8px;
}
.chart-pad :deep(.chart-svg) {
  width: 100%;
  height: auto;
  display: block;
}
.donut-pad {
  padding: 14px 18px;
  display: flex;
  flex-direction: column;
  align-items: center;
}
.donut-box {
  width: 156px;
  height: 156px;
}
.donut-box :deep(.donut-svg) {
  width: 100%;
  height: 100%;
  display: block;
}
.lg-center {
  justify-content: center;
}
.bars-pad {
  padding: 16px 22px 20px;
}
.tl-pad {
  padding: 18px 22px;
}
.empty-sm {
  padding: 34px 16px;
  text-align: center;
  font-size: 12.5px;
  color: var(--faint);
}
</style>
