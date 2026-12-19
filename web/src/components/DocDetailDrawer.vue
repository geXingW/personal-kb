<script setup>
/* 文档详情抽屉（v2，替代 v1 DocDetailDialog）：
   v-model + docId 打开即拉取全文；底部操作栏仅 owner 可见（编辑/分享/删除 emit 给父级，删除先二次确认；取消贡献内置处理） */
import { computed, ref, watch } from 'vue'
import { message } from 'ant-design-vue'
import { getDocument, revokeContribution } from '../api/documents'
import { renderMarkdown } from '../utils/markdown'
import { fmtTime, relativeTime } from '../utils/format'
import { confirmDanger } from '../utils/confirm'
import { useAuthStore } from '../stores/auth'
import Icon from './Icon.vue'
import SourceBadge from './SourceBadge.vue'
import StatusBadge from './StatusBadge.vue'
import TagChip from './TagChip.vue'
import MetaGrid from './MetaGrid.vue'
import LikePill from './LikePill.vue'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  docId: { type: [String, Number], default: null }
})
const emit = defineEmits(['update:modelValue', 'edit', 'share', 'delete', 'changed'])

const auth = useAuthStore()
const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v)
})

const loading = ref(false)
const doc = ref(null)
const html = computed(() => renderMarkdown(doc.value?.content || ''))

const isMine = computed(() => !!doc.value && doc.value.owner_id === auth.user?.id)

const metaItems = computed(() => {
  const d = doc.value
  if (!d) return []
  return [
    { label: '作者', value: d.owner_post ? `${d.owner_name} · ${d.owner_post}` : d.owner_name || '—' },
    { label: '分块数', value: `${d.chunk_count ?? 0} chunks` },
    { label: '获赞', value: d.like_count ?? 0 },
    { label: '创建时间', value: fmtTime(d.created_at) },
    { label: '最近更新', value: relativeTime(d.updated_at || d.created_at) },
    { label: '分享项目', value: (d.shared_projects || []).map((p) => p.name).join('、') || '—' }
  ]
})

watch(
  () => [props.modelValue, props.docId],
  ([open]) => {
    if (open && props.docId) load()
  }
)

async function load() {
  loading.value = true
  try {
    doc.value = await getDocument(props.docId)
  } catch (e) {
    /* 已 toast；关闭抽屉避免空窗 */
    visible.value = false
  } finally {
    loading.value = false
  }
}

/* 取消贡献（owner 且已贡献时显示）：确认后撤回团队共享库 */
async function onRevoke() {
  const d = doc.value
  if (!d || revokeActing.value) return
  const ok = await confirmDanger('取消贡献', `确定将《${d.title}》撤出团队共享库吗？撤回后全员不可再检索到该文档。`)
  if (!ok) return
  revokeActing.value = true
  try {
    await revokeContribution(d.id)
    message.info(`已取消《${d.title}》的全员公开`)
    await load()
    emit('changed')
  } catch (e) {
    /* 已 toast */
  } finally {
    revokeActing.value = false
  }
}
const revokeActing = ref(false)

/* 删除：先确认，再交父级执行（父级调 deleteDocument 后自行刷新） */
async function askDelete() {
  const d = doc.value
  if (!d) return
  const ok = await confirmDanger('删除文档', `确定删除《${d.title}》吗？删除后其共享引用将一并失效，该操作不可恢复。`)
  if (ok) emit('delete', d)
}
</script>

<template>
  <a-drawer
    v-model:open="visible"
    placement="right"
    width="min(680px, 94vw)"
    :closable="false"
    :styles="{ body: { padding: 0, display: 'flex', flexDirection: 'column' } }"
    class="doc-detail-drawer"
  >
    <div v-if="doc" class="drawer-head">
      <div>
        <h3>{{ doc.title }}</h3>
        <div style="display: flex; gap: 7px; flex-wrap: wrap; margin-top: 10px">
          <SourceBadge :source="doc.source" />
          <StatusBadge :contributed="!!doc.contributed" />
          <TagChip v-for="t in doc.tags || []" :key="t" :tag="t" />
        </div>
      </div>
      <button class="icon-btn" title="关闭" @click="visible = false"><Icon name="x" :size="16" /></button>
    </div>

    <div class="drawer-body">
      <a-spin :spinning="loading" style="width: 100%">
        <template v-if="doc">
          <MetaGrid :items="metaItems" />
          <div class="md" v-html="html"></div>
        </template>
        <div v-else style="min-height: 240px"></div>
      </a-spin>
    </div>

    <div v-if="doc" class="drawer-foot">
      <LikePill :doc="doc" />
      <div class="spacer"></div>
      <template v-if="isMine">
        <button v-if="doc.contributed" class="btn ghost" :disabled="revokeActing" @click="onRevoke">
          <Icon name="share" :size="14" />{{ revokeActing ? '撤回中…' : '取消贡献' }}
        </button>
        <button v-else class="btn" @click="emit('share', doc)"><Icon name="share" :size="14" />分享</button>
        <button class="btn" @click="emit('edit', doc)"><Icon name="edit" :size="14" />编辑</button>
        <button class="btn danger" @click="askDelete"><Icon name="trash" :size="14" />删除</button>
      </template>
      <button v-else class="btn" @click="visible = false">关闭</button>
    </div>
  </a-drawer>
</template>
