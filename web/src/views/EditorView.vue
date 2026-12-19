<script setup>
/* 文档编辑器（原型 #scr-editor，路由 /editor/new 与 /editor/:id）：
   编辑/分栏/预览三态 + 标签增删 + 自动保存（新建先 POST 建档再 router.replace 到 /editor/:id，
   之后走 PUT；失败回「未保存」）+ 离开前脏数据确认。 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { createDocument, getDocument, updateDocument } from '../api/documents'
import { renderMarkdown } from '../utils/markdown'
import { confirmDanger } from '../utils/confirm'
import Icon from '../components/Icon.vue'
import SourceBadge from '../components/SourceBadge.vue'

const route = useRoute()
const router = useRouter()

/* 路由 /editor/:id 未开 props，直接从 params 取（new 时为 undefined） */
const docId = computed(() => (route.params.id != null ? String(route.params.id) : null))

/* ---------- 文档状态 ---------- */
const loading = ref(false)
const title = ref('')
const content = ref('')
const tags = ref([])
const source = ref('manual')
const mode = ref('split') // edit | split | preview

/* saveState：saved 已保存 / dirty 未保存(待自动保存) / saving 保存中 / error 保存失败 */
const saveState = ref('saved')
const savedAt = ref(null)
let saveTimer = null
let hydrating = false

const previewHtml = computed(() => renderMarkdown(content.value))

const estChunks = computed(() => (content.value.trim() ? Math.ceil(content.value.length / 180) : 0))
const wordCountText = computed(
  () => `${content.value.length.toLocaleString()} 字 · 约 ${estChunks.value} 分块`
)

/* "已自动保存 · 刚刚 / N 分钟前"：30s 心跳刷新 */
const tick = ref(0)
let tickTimer = null

const savedLabel = computed(() => {
  void tick.value
  if (!savedAt.value) return ''
  const sec = Math.floor((Date.now() - savedAt.value) / 1000)
  if (sec < 60) return '刚刚'
  return Math.floor(sec / 60) + ' 分钟前'
})

const statusText = computed(() => {
  if (saveState.value === 'saving') return '保存中…'
  if (saveState.value === 'saved') return `已自动保存 · ${savedLabel.value}`
  return '未保存'
})

/* ---------- 载入已有文档 ---------- */
onMounted(async () => {
  tickTimer = setInterval(() => tick.value++, 30 * 1000)
  window.addEventListener('beforeunload', onBeforeUnload)
  if (!docId.value) return
  loading.value = true
  try {
    const d = await getDocument(docId.value)
    hydrating = true
    title.value = d.title || ''
    content.value = d.content || ''
    tags.value = [...(d.tags || [])]
    source.value = d.source || 'manual'
    saveState.value = 'saved'
    savedAt.value = Date.now()
    nextTick(() => (hydrating = false))
  } catch (e) {
    /* 已 toast；回我的知识库 */
    router.replace('/mykb')
  } finally {
    loading.value = false
  }
})

onBeforeUnmount(() => {
  clearInterval(tickTimer)
  clearTimeout(saveTimer)
  window.removeEventListener('beforeunload', onBeforeUnload)
})

/* ---------- 自动保存：title/content/tags 任一变更 debounce 1.5s ---------- */
watch([title, content], onChange)
watch(tags, onChange, { deep: true })

function onChange() {
  if (hydrating) return
  saveState.value = 'dirty'
  clearTimeout(saveTimer)
  saveTimer = setTimeout(() => doSave(false), 1500)
}

async function doSave(manual) {
  if (saveState.value === 'saving') return
  if (!title.value.trim() && !content.value.trim()) {
    if (manual) message.warning('请先输入标题或内容')
    return
  }
  if (!title.value.trim()) {
    if (manual) message.warning('请输入文档标题')
    return
  }
  saveState.value = 'saving'
  const payload = { title: title.value.trim(), content: content.value, tags: [...tags.value] }
  try {
    let doc
    if (docId.value) {
      doc = await updateDocument(docId.value, payload)
    } else {
      doc = await createDocument({ ...payload, content_type: 'markdown' })
    }
    source.value = doc?.source || source.value
    /* 先置 saved 再跳转：避免 /editor/new → /editor/:id 的同组件替换触发离开确认 */
    saveState.value = 'saved'
    savedAt.value = Date.now()
    if (!docId.value && doc?.id != null) {
      router.replace(`/editor/${doc.id}`)
    }
    if (manual) message.success(`已保存并同步检索索引（${doc?.chunk_count ?? '—'} 分块）`)
  } catch (e) {
    /* 已 toast；状态回「未保存」等下次重试 */
    saveState.value = 'error'
    message.error('保存失败，修改尚未同步')
  }
}

function saveNow() {
  clearTimeout(saveTimer)
  doSave(true)
}

/* ---------- 离开确认（脏数据） ---------- */
function onBeforeUnload(e) {
  if (saveState.value !== 'saved') {
    e.preventDefault()
    e.returnValue = ''
  }
}

onBeforeRouteLeave(async () => {
  if (saveState.value === 'saved') return true
  return await confirmDanger('放弃未保存的修改？', '当前文档尚未保存，离开将丢失最近修改。')
})

/* ---------- 顶部操作 ---------- */
function goBack() {
  if (window.history.length > 1) router.back()
  else router.push('/mykb')
}

/* ---------- 标签增删（chip 内 x 删除 / 行内小输入回车添加） ---------- */
const tagInputOn = ref(false)
const tagDraft = ref('')
const tagInputRef = ref(null)

function removeTag(t) {
  tags.value = tags.value.filter((x) => x !== t)
}

async function openTagInput() {
  tagInputOn.value = true
  tagDraft.value = ''
  await nextTick()
  tagInputRef.value?.focus()
}

function addTag() {
  const t = tagDraft.value.trim()
  tagDraft.value = ''
  tagInputOn.value = false
  if (!t) return
  if (t.length > 24) {
    message.warning('标签最长 24 个字符')
    return
  }
  if (tags.value.includes(t)) {
    message.warning('该标签已存在')
    return
  }
  if (tags.value.length >= 10) {
    message.warning('标签最多 10 个')
    return
  }
  tags.value.push(t)
}
</script>

<template>
  <section class="view">
    <div class="editor-bar">
      <button class="icon-btn" title="返回" @click="goBack"><Icon name="chevron-l" :size="16" /></button>
      <span class="eb-title">{{ docId ? '编辑文档' : '新建文档' }}</span>
      <span class="eb-status" :class="{ unsaved: saveState !== 'saved' }">
        <span class="dot"></span>{{ statusText }}
      </span>
      <div class="seg">
        <button class="seg-item" :class="{ on: mode === 'edit' }" @click="mode = 'edit'">编辑</button>
        <button class="seg-item" :class="{ on: mode === 'split' }" @click="mode = 'split'">分栏</button>
        <button class="seg-item" :class="{ on: mode === 'preview' }" @click="mode = 'preview'">预览</button>
      </div>
      <button class="btn" @click="goBack">取消</button>
      <button class="btn primary" :disabled="saveState === 'saving'" @click="saveNow">
        <Icon name="check" :size="14" />{{ saveState === 'saving' ? '保存中…' : '保存' }}
      </button>
    </div>

    <!-- 载入骨架 -->
    <template v-if="loading">
      <div class="card card-pad" style="margin-bottom: 14px">
        <div class="sk sk-title" style="width: 38%"></div>
        <div class="sk sk-line" style="width: 90%"></div>
      </div>
      <div class="card card-pad">
        <div class="sk sk-line" v-for="i in 7" :key="i" :style="{ width: 60 + ((i * 7) % 35) + '%' }"></div>
      </div>
    </template>

    <template v-else>
      <div class="editor-head">
        <input v-model="title" class="editor-title-input" placeholder="输入文档标题…" maxlength="120" />
        <div class="editor-meta-row">
          <SourceBadge :source="source" />
          <span class="faint" style="font-size: 12px">标签：</span>
          <span v-for="t in tags" :key="t" class="tag chip on">
            {{ t }}
            <button class="tag-x" title="移除标签" @click="removeTag(t)"><Icon name="x" :size="10" /></button>
          </span>
          <input
            v-if="tagInputOn"
            ref="tagInputRef"
            v-model="tagDraft"
            class="tag-input"
            placeholder="回车添加"
            maxlength="24"
            @keydown.enter.prevent="addTag"
            @keydown.esc="tagInputOn = false"
            @blur="addTag"
          />
          <button v-else class="tag chip" @click="openTagInput">＋ 添加</button>
          <span class="ed-wordcount" style="margin-left: auto">{{ wordCountText }}</span>
        </div>
      </div>

      <div class="ed-body" :class="'mode-' + mode">
        <div v-if="mode !== 'preview'" class="ed-pane">
          <div class="ed-pane-head">
            <Icon name="edit" :size="12" />Markdown 编辑
            <span class="ph-spacer"></span>
            <span class="faint" style="font-size: 11px">支持标题 / 列表 / 表格 / 代码块 / 引用</span>
          </div>
          <div class="ed-pane-body">
            <textarea
              v-model="content"
              class="ed-textarea"
              spellcheck="false"
              placeholder="用 Markdown 记录知识，支持标题 / 列表 / 表格 / 代码块 / 引用"
            ></textarea>
          </div>
        </div>
        <div v-if="mode !== 'edit'" class="ed-pane">
          <div class="ed-pane-head">
            <Icon name="eye" :size="12" />实时预览
            <span class="ph-spacer"></span>
            <span class="faint" style="font-size: 11px">随输入即时刷新</span>
          </div>
          <div class="ed-pane-body">
            <div v-if="content.trim()" class="md ed-preview" v-html="previewHtml"></div>
            <div v-else class="ed-preview preview-empty">
              <Icon name="doc" :size="30" />
              <p>开始输入后，此处将实时渲染 Markdown 预览</p>
            </div>
          </div>
        </div>
      </div>
    </template>
  </section>
</template>

<style scoped>
/* 未保存/保存失败：灰点且停止呼吸动画 */
.eb-status.unsaved .dot {
  background: var(--faint);
  animation: none;
}

.tag-x {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 15px;
  height: 15px;
  margin-left: 3px;
  margin-right: -4px;
  border-radius: 4px;
  color: inherit;
  opacity: 0.65;
  transition: all 0.14s;
}
.tag-x:hover {
  opacity: 1;
  background: rgba(0, 0, 0, 0.08);
}

.tag-input {
  height: 24px;
  width: 96px;
  padding: 0 9px;
  border: 1px dashed var(--p300);
  border-radius: 99px;
  background: var(--card);
  font-size: 12px;
  outline: none;
}
.tag-input:focus {
  border-color: var(--p400);
  border-style: solid;
}
.tag-input::placeholder {
  color: var(--faint);
}

.preview-empty {
  height: 100%;
  min-height: 320px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  color: var(--faint);
  font-size: 12.5px;
}
</style>
