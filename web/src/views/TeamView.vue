<script setup>
/* 团队共享库（#scr-team）：全员可见的贡献文档网格
   - 分页追加加载（page+1，“加载更多”到底隐藏）
   - DocCard 点击 → DocDetailDrawer；@edit 跳编辑器 / @share 开 ShareModal / @delete 二次确认后删
   - LikePill 内置乐观点赞并回写条目对象，列表无需整页刷新 */
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { deleteDocument, listDocuments } from '../api/documents'
import { confirmDanger } from '../utils/confirm'
import Icon from '../components/Icon.vue'
import DocCard from '../components/DocCard.vue'
import EmptyState from '../components/EmptyState.vue'
import DocDetailDrawer from '../components/DocDetailDrawer.vue'
import ShareModal from '../components/ShareModal.vue'

const router = useRouter()

const PAGE_SIZE = 12
const docs = ref([])
const total = ref(0)
const weekNew = ref(0)
const page = ref(1)
const loading = ref(false)
const loadingMore = ref(false)
const loaded = ref(false) // 首屏是否完成（区分骨架与空态）

async function load(reset = true) {
  if (reset) {
    page.value = 1
    loading.value = true
  }
  try {
    const data = await listDocuments({ scope: 'shared', page: page.value, size: PAGE_SIZE })
    const items = data?.items || []
    docs.value = reset ? items : docs.value.concat(items)
    total.value = Number(data?.total ?? items.length) || 0
    weekNew.value = Number(data?.week_new ?? 0) || 0
    loaded.value = true
    return true
  } catch (e) {
    /* 拦截器已 toast */
    loaded.value = true
    return false
  } finally {
    loading.value = false
    loadingMore.value = false
  }
}

const hasMore = () => docs.value.length < total.value

async function loadMore() {
  if (loadingMore.value || !hasMore()) return
  loadingMore.value = true
  page.value += 1
  const ok = await load(false)
  if (!ok) page.value -= 1 // 失败回退页码，避免重试时跳页
}

/* ---------- 文档详情 / 分享 / 删除 ---------- */
const detailVisible = ref(false)
const detailId = ref(null)
const detailDoc = ref(null)

function openDetail(d) {
  detailDoc.value = d
  detailId.value = d.id
  detailVisible.value = true
}

/* 删除：抽屉 emit 后由本页确认执行；成功后本地移除并关闭抽屉 */
async function onDelete(d) {
  const ok = await confirmDanger('删除文档', `确定删除《${d.title}》吗？删除后其共享引用将一并失效，该操作不可恢复。`)
  if (!ok) return
  try {
    await deleteDocument(d.id)
    message.success(`已删除《${d.title}》`)
    docs.value = docs.value.filter((x) => x.id !== d.id)
    total.value = Math.max(0, total.value - 1)
    detailVisible.value = false
  } catch (e) {
    /* 已 toast */
  }
}

/* 抽屉内撤回贡献等变更 → 共享成员变化，整页回到第一页重拉 */
function onDetailChanged() {
  load(true)
}

/* ---------- 分享弹窗 ---------- */
const shareVisible = ref(false)
const shareDoc = ref(null)

function onShare(d) {
  shareDoc.value = d
  shareVisible.value = true
}

/* 分享弹窗变更（贡献开关/项目分享 diff）→ 刷新列表（贡献撤回需移出本列表） */
function onShareUpdated() {
  load(true)
}

load(true)
</script>

<template>
  <section class="view">
    <div class="view-head">
      <div>
        <h3>团队共享库</h3>
        <p>
          全员可见的贡献文档
          <template v-if="loaded">· 共 {{ total }} 篇 · 本周新增 {{ weekNew }} 篇</template>
        </p>
      </div>
      <div class="head-actions">
        <button class="btn" @click="router.push('/board')">
          <Icon name="trend" :size="14" />贡献榜
        </button>
      </div>
    </div>

    <!-- 首屏骨架 -->
    <div v-if="loading && !docs.length" class="grid-docs">
      <div v-for="i in 6" :key="i" class="card doc-card sk-card">
        <div class="sk sk-title"></div>
        <div class="sk sk-line"></div>
        <div class="sk sk-line" style="width: 72%"></div>
        <div class="sk sk-line" style="width: 44%; margin-top: auto"></div>
      </div>
    </div>

    <!-- 文档网格 -->
    <template v-else-if="docs.length">
      <div class="grid-docs">
        <DocCard v-for="d in docs" :key="d.id" :doc="d" @click="openDetail(d)" />
      </div>
      <div v-if="hasMore()" class="more-wrap">
        <button class="btn" :disabled="loadingMore" @click="loadMore">
          <template v-if="loadingMore">加载中…</template>
          <template v-else>
            加载更多（{{ total }} 篇中的前 {{ docs.length }} 篇）<Icon name="chevron-d" :size="13" />
          </template>
        </button>
      </div>
    </template>

    <!-- 空态 -->
    <div v-else-if="loaded" class="card">
      <EmptyState
        icon="users"
        title="还没有共享文档"
        desc="同事贡献的公开知识会出现在这里"
        action-text="去我的知识库贡献一篇"
        @action="router.push('/mykb')"
      />
    </div>

    <DocDetailDrawer
      v-model="detailVisible"
      :doc-id="detailId"
      @edit="(d) => router.push(`/editor/${d.id}`)"
      @share="onShare"
      @delete="onDelete"
      @changed="onDetailChanged"
    />

    <ShareModal v-model="shareVisible" :doc="shareDoc" @updated="onShareUpdated" />
  </section>
</template>

<style scoped>
.sk-card {
  gap: 10px;
  padding: 18px 20px;
  min-height: 180px;
}
.more-wrap {
  display: flex;
  justify-content: center;
  margin-top: 22px;
}
</style>
