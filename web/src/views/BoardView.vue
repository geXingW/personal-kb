<script setup>
/* 全局看板（#scr-board）：近 30/90 天切换
   - 4 张 StatCard + 平台检索趋势大图 + 今日检索 TOP5 + 贡献榜表 + 获赞文档 TOP5 + 高频检索词
   - 贡献榜「最近贡献时间」接口未提供 → 不展示该列，不造数据 */
import { computed, onMounted, ref } from 'vue'
import { getDashboard } from '../api/stats'
import { lineChartSVG } from '../utils/charts'
import Icon from '../components/Icon.vue'
import StatCard from '../components/StatCard.vue'
import LvChip from '../components/LvChip.vue'
import TagChip from '../components/TagChip.vue'
import DocDetailDrawer from '../components/DocDetailDrawer.vue'

const days = ref(30)
const loading = ref(true)
const data = ref(null)

onMounted(load)

async function load() {
  loading.value = true
  try {
    data.value = await getDashboard({ days: days.value })
  } catch (e) {
    /* 已 toast */
  } finally {
    loading.value = false
  }
}

function switchDays(d) {
  if (days.value === d || loading.value) return
  days.value = d
  load()
}

/* ---------- StatCard 四件套 ---------- */
const cards = computed(() => [
  { icon: 'users', color: 'c1', value: data.value?.members ?? 0, label: '注册成员' },
  { icon: 'doc', color: 'c2', value: data.value?.total_docs ?? 0, label: '文档总量' },
  { icon: 'share', color: 'c3', value: data.value?.total_contributions ?? 0, label: '累计贡献' },
  { icon: 'search', color: 'c4', value: data.value?.today_searches ?? 0, label: '今日检索' }
])

/* ---------- 平台检索趋势（单系列 + 渐变面积） ---------- */
const trendDays = computed(() => {
  const d = data.value?.trend?.days
  return Array.isArray(d) ? d : []
})

function alignSeries(arr) {
  const n = trendDays.value.length
  const src = Array.isArray(arr) ? arr : []
  return Array.from({ length: n }, (_, i) => Number(src[i]) || 0)
}

const searchSeries = computed(() => alignSeries(data.value?.trend?.search))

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

/* ---------- 今日检索 TOP5 ---------- */
const topActive = computed(() => {
  const list = data.value?.top_active
  return (Array.isArray(list) ? list : []).map((r) => ({
    name: r.display_name ?? r.name ?? '—',
    count: Number(r.count) || 0
  }))
})
const activeMax = computed(() => Math.max(1, ...topActive.value.map((r) => r.count)))

/* ---------- 贡献榜 ---------- */
const contribRank = computed(() => {
  const list = data.value?.contrib_rank
  return (Array.isArray(list) ? list : []).map((r) => ({
    name: r.display_name ?? r.name ?? '—',
    post: r.post || '',
    contributions: Number(r.contributions ?? r.contrib_count ?? 0) || 0,
    likes: Number(r.likes_received ?? 0) || 0,
    retrieved: Number(r.retrieved ?? 0) || 0,
    level: r.level || null
  }))
})

/* ---------- 获赞文档 TOP5 ---------- */
const topLiked = computed(() => {
  const list = data.value?.top_liked_docs
  return (Array.isArray(list) ? list : []).map((r) => ({
    doc_id: r.doc_id,
    title: r.title || '—',
    owner_name: r.owner_name || '—',
    like_count: Number(r.like_count ?? 0) || 0,
    retrieved: Number(r.retrieved ?? 0) || 0,
    tags: Array.isArray(r.tags) ? r.tags : []
  }))
})

/* ---------- 高频检索词 ---------- */
const queryRows = computed(() => {
  const list = data.value?.top_queries
  return (Array.isArray(list) ? list : []).map((r) => ({ query: r.query || '—', count: Number(r.count) || 0 }))
})
const queryMax = computed(() => Math.max(1, ...queryRows.value.map((r) => r.count)))

/* ---------- 头像取色（姓名哈希稳定） ---------- */
const GRADS = ['g2', 'g3', 'g4', 'g5']
function gradOf(name) {
  const n = String(name || '')
  if (!n) return ''
  return GRADS[[...n].reduce((a, c) => a + c.charCodeAt(0), 0) % GRADS.length]
}
function initialOf(name) {
  return [...String(name || '')][0] || '?'
}

/* ---------- 文档详情 ---------- */
const detailVisible = ref(false)
const detailId = ref(null)
function openDoc(row) {
  detailId.value = row.doc_id
  detailVisible.value = true
}
</script>

<template>
  <section class="view">
    <div class="view-head">
      <div>
        <h3>全局看板</h3>
        <p>团队知识资产与平台活跃度总览</p>
      </div>
      <div class="head-actions">
        <div class="seg">
          <button class="seg-item" :class="{ on: days === 30 }" @click="switchDays(30)">近 30 天</button>
          <button class="seg-item" :class="{ on: days === 90 }" @click="switchDays(90)">近 90 天</button>
        </div>
      </div>
    </div>

    <!-- 四卡统计 -->
    <div v-if="loading && !data" class="stat-grid">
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

    <!-- 平台检索趋势 -->
    <div class="card trend-card">
      <div class="card-head">
        <h4>
          <Icon name="trend" :size="15" />平台检索趋势
          <span class="sub">近 {{ days }} 天 · 全员</span>
        </h4>
        <span class="badge gray">日均 {{ dailyAvg }} 次</span>
      </div>
      <div class="chart-pad">
        <div v-if="loading" class="sk" style="height: 210px"></div>
        <div v-else-if="trendSvg" v-html="trendSvg"></div>
        <div v-else class="empty-sm">暂无检索数据</div>
      </div>
    </div>

    <!-- 今日检索 TOP5 + 贡献榜 -->
    <div class="stats-grid2 col-141">
      <div class="card">
        <div class="card-head">
          <h4><Icon name="zap" :size="15" />今日检索 TOP5</h4>
        </div>
        <div class="bars-pad">
          <div v-if="loading">
            <div v-for="i in 5" :key="i" class="sk sk-line" style="margin: 12px 0"></div>
          </div>
          <template v-else-if="topActive.length">
            <div v-for="r in topActive" :key="r.name" class="bar-row">
              <span class="br-label">{{ r.name }}</span>
              <div class="br-track">
                <div class="br-fill" :style="{ width: Math.round((r.count / activeMax) * 100) + '%' }"></div>
              </div>
              <span class="br-val">{{ r.count }} 次</span>
            </div>
          </template>
          <div v-else class="empty-sm">今日暂无检索</div>
        </div>
      </div>
      <div class="card">
        <div class="card-head">
          <h4><Icon name="share" :size="15" />贡献榜</h4>
          <span class="badge gray">按贡献文档数</span>
        </div>
        <div class="tbl-wrap tbl-pad">
          <table class="tbl">
            <thead>
              <tr>
                <th style="width: 52px">#</th>
                <th>成员</th>
                <th style="text-align: center">贡献</th>
                <th style="text-align: center">获赞</th>
                <th style="text-align: center">被检索</th>
              </tr>
            </thead>
            <tbody v-if="loading">
              <tr v-for="i in 5" :key="i">
                <td colspan="5" class="td-sk"><div class="sk sk-line" style="margin: 0"></div></td>
              </tr>
            </tbody>
            <tbody v-else-if="contribRank.length">
              <tr v-for="(r, i) in contribRank" :key="r.name + '-' + i">
                <td><span class="badge" :class="i < 3 ? 'brand' : 'gray'">{{ i + 1 }}</span></td>
                <td>
                  <div class="dc-owner">
                    <div class="avatar xs" :class="gradOf(r.name)">{{ initialOf(r.name) }}</div>
                    <b style="font-size: 13px">{{ r.name }}</b>
                    <LvChip :level="r.level" />
                    <span v-if="r.post" class="faint" style="font-size: 11.5px">{{ r.post }}</span>
                  </div>
                </td>
                <td class="mono" style="text-align: center">{{ r.contributions }}</td>
                <td class="mono" style="text-align: center">{{ r.likes }}</td>
                <td class="mono" style="text-align: center">{{ r.retrieved }}</td>
              </tr>
            </tbody>
            <tbody v-else>
              <tr>
                <td colspan="5" class="empty-sm">暂无贡献数据</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <!-- 获赞文档 TOP5 + 高频检索词 -->
    <div class="stats-grid2 col-141 gap-top">
      <div class="card">
        <div class="card-head">
          <h4>
            <Icon name="thumbs" :size="15" />获赞文档 TOP5
            <span class="sub">当前用户可见范围 · 按获赞数</span>
          </h4>
        </div>
        <div class="tbl-wrap tbl-pad">
          <table class="tbl">
            <thead>
              <tr>
                <th>文档</th>
                <th>作者</th>
                <th style="text-align: center">被检索</th>
                <th style="text-align: center">获赞</th>
                <th>标签</th>
              </tr>
            </thead>
            <tbody v-if="loading">
              <tr v-for="i in 5" :key="i">
                <td colspan="5" class="td-sk"><div class="sk sk-line" style="margin: 0"></div></td>
              </tr>
            </tbody>
            <tbody v-else-if="topLiked.length">
              <tr v-for="r in topLiked" :key="r.doc_id">
                <td><div class="doc-title" @click="openDoc(r)">{{ r.title }}</div></td>
                <td><span class="muted">{{ r.owner_name }}</span></td>
                <td class="mono" style="text-align: center">{{ r.retrieved }}</td>
                <td style="text-align: center"><b class="mono" style="color: var(--danger)">{{ r.like_count }}</b></td>
                <td>
                  <span v-for="t in r.tags.slice(0, 3)" :key="t" style="margin-right: 4px">
                    <TagChip :tag="t" />
                  </span>
                  <span v-if="!r.tags.length" class="faint" style="font-size: 11.5px">—</span>
                </td>
              </tr>
            </tbody>
            <tbody v-else>
              <tr>
                <td colspan="5" class="empty-sm">暂无获赞文档</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
      <div class="card">
        <div class="card-head">
          <h4>
            <Icon name="search" :size="15" />高频检索词 TOP5
            <span class="sub">全员 · 近 {{ days }} 天</span>
          </h4>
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
    </div>

    <DocDetailDrawer v-model="detailVisible" :doc-id="detailId" />
  </section>
</template>

<style scoped>
.stats-grid2 {
  display: grid;
  gap: 14px;
}
.stats-grid2.col-141 {
  grid-template-columns: 1.4fr 1fr;
}
.stats-grid2.gap-top {
  margin-top: 14px;
}
@media (max-width: 1100px) {
  .stats-grid2.col-141 {
    grid-template-columns: 1fr;
  }
}
.trend-card {
  margin-bottom: 14px;
}
.chart-pad {
  padding: 18px 20px 8px;
}
.chart-pad :deep(.chart-svg) {
  width: 100%;
  height: auto;
  display: block;
}
.bars-pad {
  padding: 16px 22px 20px;
}
.tbl-pad {
  padding: 6px 10px 10px;
}
.td-sk {
  padding: 14px;
}
.empty-sm {
  padding: 34px 16px;
  text-align: center;
  font-size: 12.5px;
  color: var(--faint);
}
</style>
