<script setup>
/* 我的知识库（原型 #scr-mykb）：统计卡 + 文档表格（关键词防抖 / 来源 / 贡献状态 / 标签 chips / 分页）。
   详情抽屉与上传/分享弹窗联动；编辑跳独立编辑器页。 */
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { deleteDocument, getDocument, listDocuments } from '../api/documents'
import { getMyStats } from '../api/stats'
import { relativeTime } from '../utils/format'
import { confirmDanger } from '../utils/confirm'
import Icon from '../components/Icon.vue'
import StatCard from '../components/StatCard.vue'
import TagChip from '../components/TagChip.vue'
import SourceBadge from '../components/SourceBadge.vue'
import StatusBadge from '../components/StatusBadge.vue'
import LikePill from '../components/LikePill.vue'
import EmptyState from '../components/EmptyState.vue'
import PagerBar from '../components/PagerBar.vue'
import DocDetailDrawer from '../components/DocDetailDrawer.vue'
import UploadModal from '../components/UploadModal.vue'
import ShareModal from '../components/ShareModal.vue'

const router = useRouter()

const SIZE = 10 // 原型口径：每页 10 条

/* ---------- 统计卡 ---------- */
const stats = ref(null)

/* ---------- 列表与筛选 ---------- */
const docs = ref([])
const total = ref(0)
const page = ref(1)
const loading = ref(false)
const filters = reactive({ keyword: '', source: 'all', status: 'all', tag: '' })

/* 'all' 为哨兵值：空条件不下发参数 */
const sourceOptions = [
  { value: 'all', label: '来源：全部' },
  { value: 'manual', label: '手动录入' },
  { value: 'upload', label: '文件上传' },
  { value: 'agent', label: 'Agent 写入' }
]
const statusOptions = [
  { value: 'all', label: '贡献状态：全部' },
  { value: 'contributed', label: '已贡献' },
  { value: 'private', label: '私有' }
]

/* 贡献状态为前端本地过滤（接口无该参数），分页总数仍以服务端为准 */
const shownDocs = computed(() => {
  if (filters.status === 'contributed') return docs.value.filter((d) => d.contributed)
  if (filters.status === 'private') return docs.value.filter((d) => !d.contributed)
  return docs.value
})

/* 标签 chips：聚合自当前页 items 的 tags 去重 */
const tagChips = computed(() => {
  const set = new Set()
  docs.value.forEach((d) => (d.tags || []).forEach((t) => set.add(t)))
  return [...set].sort()
})

const hasFilter = computed(() =>
  filters.keyword.trim() || filters.source !== 'all' || filters.status !== 'all' || filters.tag
)

/* 列表副标题：content_type · N 分块；无分块数时退化为摘要字数估算 */
function docSub(row) {
  const ct = row.content_type || 'markdown'
  if (row.chunk_count != null) return `${ct} · ${row.chunk_count} 分块`
  return `${ct} · 约 ${(row.summary || '').length} 字`
}

/* ---------- 数据加载 ---------- */
async function loadStats() {
  try {
    stats.value = await getMyStats()
  } catch (e) {
    /* 已 toast */
  }
}

async function loadDocs() {
  loading.value = true
  try {
    const data = await listDocuments({
      scope: 'mine',
      page: page.value,
      size: SIZE,
      keyword: filters.keyword.trim() || undefined,
      source: filters.source === 'all' ? undefined : filters.source,
      tag: filters.tag || undefined
    })
    docs.value = data.items || []
    total.value = data.total || 0
  } catch (e) {
    /* 已 toast */
  } finally {
    loading.value = false
  }
}

function refreshAll() {
  loadStats()
  loadDocs()
}

onMounted(refreshAll)

/* 关键词 300ms 防抖 */
let kwTimer = null
watch(
  () => filters.keyword,
  () => {
    clearTimeout(kwTimer)
    kwTimer = setTimeout(() => {
      page.value = 1
      loadDocs()
    }, 300)
  }
)
onBeforeUnmount(() => clearTimeout(kwTimer))

function onSourceChange() {
  page.value = 1
  loadDocs()
}

function toggleTag(t) {
  filters.tag = filters.tag === t ? '' : t
  page.value = 1
  loadDocs()
}

function setTagAll() {
  filters.tag = ''
  page.value = 1
  loadDocs()
}

/* ---------- 详情抽屉 / 上传 / 分享 ---------- */
const detailOpen = ref(false)
const detailId = ref(null)
const uploadOpen = ref(false)
const shareOpen = ref(false)
const shareDoc = ref(null)

function openDetail(row) {
  detailId.value = row.id
  detailOpen.value = true
}

function onDrawerEdit(doc) {
  router.push(`/editor/${doc.id}`)
}

/* 打开分享前拉全文，补齐 shared_projects 供差集保存 */
async function openShare(row) {
  try {
    shareDoc.value = await getDocument(row.id)
  } catch (e) {
    shareDoc.value = row
  }
  shareOpen.value = true
}

/* 行内删除按钮：先 confirmDanger 再执行 */
async function removeDoc(row) {
  const ok = await confirmDanger('删除文档', `确定删除《${row.title}》吗？删除后其共享引用将一并失效，该操作不可恢复。`)
  if (!ok) return
  try {
    await deleteDocument(row.id)
    message.warning(`已删除《${row.title}》`)
    refreshAll()
  } catch (e) {
    /* 已 toast */
  }
}

function onUploadSuccess(results) {
  const ok = (results || []).filter((r) => r.status === 'done').length
  if (ok) message.success(`已上传 ${ok} 个文件，解析分块后进入检索索引`)
  refreshAll()
}

/* 抽屉内已 confirmDanger 过，直接执行删除并刷新 */
async function deleteDrawerDoc(doc) {
  try {
    await deleteDocument(doc.id)
    message.warning(`已删除《${doc.title}》`)
    detailOpen.value = false
    refreshAll()
  } catch (e) {
    /* 已 toast */
  }
}
</script>

<template>
  <section class="view">
    <div class="view-head">
      <div>
        <h3>我的知识库</h3>
        <p>私有文档与贡献状态一览</p>
      </div>
      <div class="head-actions">
        <button class="btn" @click="uploadOpen = true"><Icon name="upload" :size="14" />上传文件</button>
        <button class="btn primary" @click="router.push('/editor/new')"><Icon name="plus" :size="14" />新建文档</button>
      </div>
    </div>

    <div class="stat-grid">
      <StatCard icon="book" color="c1" :value="stats?.total_docs ?? '—'" label="文档总数" />
      <StatCard icon="share" color="c2" :value="stats?.contributing ?? '—'" label="已贡献共享" />
      <StatCard icon="search" color="c3" :value="stats?.total_searches ?? '—'" label="累计检索次数" />
      <StatCard icon="tag" color="c4" :value="stats?.distinct_tags ?? '—'" label="标签数" />
    </div>

    <div class="card">
      <div class="toolbar">
        <div class="search-input">
          <Icon name="search" :size="15" />
          <input v-model="filters.keyword" class="input" placeholder="搜索标题 / 内容关键词" />
        </div>
        <a-select
          v-model:value="filters.source"
          :options="sourceOptions"
          style="width: 148px"
          @change="onSourceChange"
        />
        <a-select v-model:value="filters.status" :options="statusOptions" style="width: 148px" />
        <div class="spacer"></div>
      </div>

      <div v-if="tagChips.length || filters.tag" class="chips-row">
        标签：
        <TagChip tag="全部" :on="!filters.tag" @click="setTagAll" />
        <TagChip v-for="t in tagChips" :key="t" :tag="t" :on="filters.tag === t" @click="toggleTag(t)" />
      </div>

      <!-- 加载中：整表换骨架行 -->
      <div v-if="loading" class="sk-table">
        <div v-for="i in 6" :key="i" class="sk-row">
          <div class="sk sk-line" :style="{ width: 34 + (i % 3) * 8 + '%' }"></div>
          <div class="sk sk-line" style="width: 62%; margin-bottom: 0"></div>
        </div>
      </div>

      <template v-else>
        <div v-if="shownDocs.length" class="tbl-wrap">
          <table class="tbl">
            <thead>
              <tr>
                <th>文档标题</th>
                <th>来源</th>
                <th>标签</th>
                <th>分块</th>
                <th>贡献状态</th>
                <th style="text-align: center">获赞</th>
                <th>更新时间</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in shownDocs" :key="row.id">
                <td>
                  <div class="doc-title" title="点击查看详情" @click="openDetail(row)">{{ row.title }}</div>
                  <div class="doc-sub">{{ docSub(row) }}</div>
                </td>
                <td><SourceBadge :source="row.source" /></td>
                <td>
                  <div class="tag-cell">
                    <TagChip v-for="t in row.tags || []" :key="t" :tag="t" @click="toggleTag(t)" />
                  </div>
                </td>
                <td class="mono">{{ row.chunk_count ?? 0 }}</td>
                <td><StatusBadge :contributed="!!row.contributed" /></td>
                <td style="text-align: center"><LikePill :doc="row" /></td>
                <td><span class="muted" style="white-space: nowrap">{{ relativeTime(row.updated_at) }}</span></td>
                <td>
                  <div class="cell-actions">
                    <button class="row-btn" title="编辑" @click="router.push(`/editor/${row.id}`)">
                      <Icon name="edit" :size="14" />
                    </button>
                    <button class="row-btn" title="分享" @click="openShare(row)">
                      <Icon name="share" :size="14" />
                    </button>
                    <button class="row-btn danger" title="删除" @click="removeDoc(row)">
                      <Icon name="trash" :size="14" />
                    </button>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <EmptyState
          v-else
          :icon="hasFilter ? 'search' : 'doc'"
          :title="hasFilter ? '没有匹配的文档' : '暂无文档'"
          :desc="hasFilter ? '试试调整筛选条件或清空关键词' : '点击右上角「新建文档」或「上传文件」开始沉淀知识'"
          :action-text="hasFilter ? '' : '新建文档'"
          @action="router.push('/editor/new')"
        />

        <PagerBar
          v-if="total > 0"
          v-model:current="page"
          :total="total"
          :page-size="SIZE"
          @change="loadDocs"
        />
      </template>
    </div>

    <!-- 详情抽屉 + 上传 / 分享弹窗 -->
    <DocDetailDrawer
      v-model="detailOpen"
      :doc-id="detailId"
      @edit="onDrawerEdit"
      @share="openShare"
      @delete="deleteDrawerDoc"
      @changed="refreshAll"
    />
    <UploadModal v-model="uploadOpen" @success="onUploadSuccess" />
    <ShareModal v-model="shareOpen" :doc="shareDoc" @updated="refreshAll" />
  </section>
</template>

<style scoped>
.sk-table {
  padding: 8px 18px 16px;
}
.sk-row {
  padding: 14px 0;
  border-bottom: 1px solid var(--line);
}
.sk-row:last-child {
  border-bottom: none;
}
.tag-cell {
  display: flex;
  gap: 5px;
  flex-wrap: wrap;
  max-width: 220px;
}
</style>
