<script setup>
/* 智能检索页（原型 #scr-search）：hero 检索栏 + 范围 seg + 热词 + 三态（空态/骨架/结果列表）。
   结果标题点击打开 DocDetailDrawer；摘要按 query 分词 mark 高亮。检索历史不做持久化。 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { deleteDocument, getDocument } from '@/api/documents'
import { searchKnowledge } from '@/api/search'
import { getHotQueries } from '@/api/stats'
import { relativeTime } from '@/utils/format'
import Icon from '@/components/Icon.vue'
import ScoreRing from '@/components/ScoreRing.vue'
import SourceBadge from '@/components/SourceBadge.vue'
import TagChip from '@/components/TagChip.vue'
import EmptyState from '@/components/EmptyState.vue'
import DocDetailDrawer from '@/components/DocDetailDrawer.vue'
import ShareModal from '@/components/ShareModal.vue'

const router = useRouter()

/* ---------- 检索表单 ---------- */
const q = ref('')
const scope = ref('all')
const SCOPES = [
  { value: 'all', label: '全部' },
  { value: 'private', label: '仅我的' },
  { value: 'shared', label: '仅共享' }
]
const scopeLabel = computed(() => SCOPES.find((o) => o.value === scope.value)?.label || '全部')
const inputRef = ref(null)

/* ---------- 热词（GET /stats/hot-queries） ---------- */
const hot = ref([])

async function loadHot() {
  try {
    const data = await getHotQueries({ limit: 5, days: 7 })
    hot.value = data?.items || []
  } catch (e) {
    /* 已 toast；热词缺失不影响主流程 */
  }
}

/* ---------- 检索状态（三态） ---------- */
const searched = ref(false)
const loading = ref(false)
const items = ref([])
const tookMs = ref(0)
const searchMode = ref('hybrid')

async function runSearch() {
  const kw = q.value.trim()
  if (!kw) {
    message.warning('请输入检索内容，或点击下方热词')
    return
  }
  loading.value = true
  searched.value = true
  try {
    const res = await searchKnowledge({ query: kw, scope: scope.value, top_k: 20 })
    items.value = res?.items || []
    tookMs.value = res?.took_ms ?? 0
    searchMode.value = res?.search_mode || 'keyword'
  } catch (e) {
    /* 已 toast */
    items.value = []
    tookMs.value = 0
  } finally {
    loading.value = false
  }
}

function runHot(query) {
  q.value = query
  runSearch()
}

/* 切换范围后，若已有查询词则自动重查 */
watch(scope, () => {
  if (q.value.trim()) runSearch()
})

/* ---------- "/" 快捷聚焦（输入框/文本域内不拦截） ---------- */
function onGlobalKeydown(e) {
  if (e.key !== '/') return
  const t = e.target
  const inField = t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)
  if (inField) return
  e.preventDefault()
  inputRef.value?.focus()
}
onMounted(() => {
  loadHot()
  window.addEventListener('keydown', onGlobalKeydown)
})
onBeforeUnmount(() => window.removeEventListener('keydown', onGlobalKeydown))

/* ---------- 摘要关键词高亮（先转义再一次性替换，大小写不敏感） ---------- */
function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
  ))
}

function escRegExp(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function highlight(text) {
  const safe = esc(text)
  const terms = [...new Set(
    q.value.trim().split(/[\s,，、;；。．!！?？]+/).filter(Boolean)
  )].slice(0, 8)
  if (!terms.length) return safe
  const pat = terms.map((t) => escRegExp(esc(t))).join('|')
  // 一次性替换，避免后一个词匹配到前一步插入的 <mark> 标签
  return safe.replace(new RegExp('(' + pat + ')', 'gi'), '<mark>$1</mark>')
}

/* ---------- 归属徽章：contributed → 共享 · owner_name，否则 私有 · 我 ---------- */
function ownBadge(d) {
  return d.contributed
    ? { cls: 'green', text: '共享' + (d.owner_name ? ' · ' + d.owner_name : '') }
    : { cls: 'gray', text: '私有 · 我' }
}

/* ---------- 文档详情抽屉（编辑/分享/删除仅 owner 可见） ---------- */
const detailOpen = ref(false)
const detailId = ref(null)

function openDetail(d) {
  detailId.value = d.doc_id ?? d.id
  detailOpen.value = true
}

function refresh() {
  if (searched.value) runSearch()
}

function onDrawerEdit(doc) {
  router.push(`/editor/${doc.id}`)
}

/* 打开分享前拉全文，补齐 shared_projects 供差集保存 */
const shareOpen = ref(false)
const shareDoc = ref(null)

async function openShare(doc) {
  try {
    shareDoc.value = await getDocument(doc.id)
  } catch (e) {
    shareDoc.value = doc
  }
  shareOpen.value = true
}

/* 抽屉内部已做过 confirmDanger 二次确认，此处直接执行删除 */
async function onDrawerDelete(doc) {
  try {
    await deleteDocument(doc.id)
    message.warning(`已删除《${doc.title}》`)
    detailOpen.value = false
    refresh()
  } catch (e) {
    /* 已 toast */
  }
}
</script>

<template>
  <section class="view">
    <div class="hero">
      <h2>智能语义检索</h2>
      <p class="sub">向量 + 关键词混合召回 · 秒级定位沉睡的知识</p>
      <div class="hero-bar">
        <Icon name="search" :size="18" />
        <input
          ref="inputRef"
          v-model="q"
          placeholder="用自然语言描述你想找的知识，如：迭代计划怎么排"
          @keydown.enter="runSearch"
        />
        <button class="btn primary" :disabled="loading" @click="runSearch">
          <Icon name="zap" :size="14" />{{ loading ? '检索中…' : '检索' }}
        </button>
      </div>
      <div class="hero-ctrl">
        <div class="seg">
          <button
            v-for="o in SCOPES"
            :key="o.value"
            class="seg-item"
            :class="{ on: scope === o.value }"
            @click="scope = o.value"
          >{{ o.label }}</button>
        </div>
        <span class="faint" style="font-size: 12px">
          按 <kbd class="kbd">/</kbd> 快速聚焦
        </span>
      </div>
      <div v-if="hot.length" class="hero-ex">
        大家都在搜：
        <span v-for="(h, i) in hot" :key="h.query + i" class="tag chip" @click="runHot(h.query)">
          {{ h.query }}<span class="ex-cnt">{{ h.count }} 次</span>
        </span>
      </div>
    </div>

    <!-- 态一：加载骨架 -->
    <div v-if="loading" style="max-width: 860px; margin: 0 auto">
      <div v-for="i in 4" :key="i" class="card" style="padding: 24px 26px; margin-bottom: 12px">
        <div class="sk sk-title" :style="{ width: 36 + i * 5 + '%' }"></div>
        <div class="sk sk-line"></div>
        <div class="sk sk-line" style="width: 78%"></div>
      </div>
    </div>

    <!-- 态二：初始空态卡 -->
    <div v-else-if="!searched" style="max-width: 860px; margin: 0 auto">
      <div class="card" style="padding: 64px 20px">
        <div class="empty" style="padding: 0">
          <div class="em-ico" style="width: 84px; height: 84px; border-radius: 24px">
            <Icon name="search" :size="34" />
          </div>
          <h5 style="font-size: 15px">输入自然语言或关键词开始检索</h5>
          <p>支持语义理解 —— 不必记住标题原文，描述场景也能找到</p>
        </div>
      </div>
    </div>

    <!-- 态三：结果列表 -->
    <template v-else>
      <div class="search-summary">
        <span class="badge" :class="searchMode === 'hybrid' ? 'brand' : 'gray'">
          <Icon :name="searchMode === 'hybrid' ? 'zap' : 'search'" :size="11" />
          {{ searchMode === 'hybrid' ? '混合检索' : '关键词检索' }}
        </span>
        <span>
          命中 <b>{{ items.length }}</b> 条 · 范围：{{ scopeLabel }} · 耗时 <b>{{ tookMs }}</b> ms ·
          {{ searchMode === 'hybrid' ? '向量 + 关键词 RRF 融合排序' : '向量引擎未启用，已降级为关键词检索' }}
        </span>
      </div>

      <div v-if="items.length" class="result-list">
        <div v-for="d in items" :key="d.doc_id ?? d.id" class="card result-item">
          <div class="result-top">
            <div class="result-title" @click="openDetail(d)">{{ d.title }}</div>
            <div class="score-badge">
              <ScoreRing :score="d.score" />
              <span class="faint" style="font-size: 10.5px">相关度</span>
            </div>
          </div>
          <div class="result-snippet" v-html="highlight(d.snippet || '暂无摘要')"></div>
          <div class="result-meta">
            <SourceBadge :source="d.source" />
            <span class="badge" :class="ownBadge(d).cls">{{ ownBadge(d).text }}</span>
            <TagChip v-for="t in d.tags || []" :key="t" :tag="t" />
            <span class="faint" style="margin-left: auto; font-size: 11.5px">
              更新于 {{ relativeTime(d.updated_at) }}
            </span>
          </div>
        </div>
      </div>
      <div v-else class="card" style="max-width: 860px; margin: 0 auto">
        <EmptyState
          icon="search"
          title="当前范围内没有匹配结果"
          desc="可切换检索范围，或换个说法再试一次"
        />
      </div>
    </template>

    <!-- 详情抽屉 + 分享弹窗 -->
    <DocDetailDrawer
      v-model="detailOpen"
      :doc-id="detailId"
      @edit="onDrawerEdit"
      @share="openShare"
      @delete="onDrawerDelete"
      @changed="refresh"
    />
    <ShareModal v-model="shareOpen" :doc="shareDoc" @updated="refresh" />
  </section>
</template>

<style scoped>
.kbd {
  font-family: var(--mono);
  font-size: 10px;
  border: 1px solid var(--line-strong);
  border-radius: 4px;
  padding: 1px 5px;
}
</style>
