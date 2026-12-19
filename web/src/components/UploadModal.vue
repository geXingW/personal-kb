<script setup>
/* 上传模态（v2，替代 v1 UploadDialog）：点击/拖拽多选 → 校验 → 逐文件带进度上传 → 完成态显示分块数；全部结束后 emit success */
import { computed, ref, watch } from 'vue'
import { message } from 'ant-design-vue'
import { uploadDocument } from '../api/documents'
import { fmtSize } from '../utils/format'
import Icon from './Icon.vue'

const props = defineProps({
  modelValue: { type: Boolean, default: false }
})
const emit = defineEmits(['update:modelValue', 'success'])

const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v)
})

const ALLOWED_EXT = ['txt', 'md', 'markdown', 'pdf', 'docx']
const MAX_SIZE = 10 * 1024 * 1024

const fileInput = ref(null)
const dragOver = ref(false)
/* items: {key, file, name, sizeText, pct, status: 'wait'|'uploading'|'done'|'error', chunkCount} */
const items = ref([])
let keySeq = 0
let finishedNotified = false

const uploading = computed(() => items.value.some((it) => it.status === 'uploading'))

watch(visible, (open) => {
  if (open) {
    items.value = []
    dragOver.value = false
    finishedNotified = false
  }
})

function pick() {
  if (!uploading.value) fileInput.value?.click()
}

function onFileChange(e) {
  const files = Array.from(e.target.files || [])
  e.target.value = ''
  acceptFiles(files)
}

function onDrop(e) {
  dragOver.value = false
  acceptFiles(Array.from(e.dataTransfer?.files || []))
}

function acceptFiles(files) {
  if (!files.length) return
  const valid = []
  for (const f of files) {
    const ext = (f.name.split('.').pop() || '').toLowerCase()
    if (!ALLOWED_EXT.includes(ext)) {
      message.error(`《${f.name}》格式不支持，仅支持 txt / md / markdown / pdf / docx`)
      continue
    }
    if (f.size > MAX_SIZE) {
      message.error(`《${f.name}》超过 10MB 大小限制`)
      continue
    }
    valid.push(f)
  }
  if (!valid.length) return
  const added = valid.map((f) => ({
    key: ++keySeq,
    file: f,
    name: f.name,
    sizeText: fmtSize(f.size),
    pct: 0,
    status: 'wait',
    chunkCount: 0
  }))
  items.value.push(...added)
  runQueue()
}

/* 逐文件顺序上传；全部落定后 emit success（带结果数组） */
let running = false
async function runQueue() {
  if (running) return
  running = true
  try {
    while (true) {
      const it = items.value.find((x) => x.status === 'wait')
      if (!it) break
      it.status = 'uploading'
      try {
        const doc = await uploadDocument(it.file, (e) => {
          if (e && e.total) it.pct = Math.min(99, Math.round((e.loaded / e.total) * 100))
        })
        it.pct = 100
        it.status = 'done'
        it.chunkCount = doc?.chunk_count ?? 0
      } catch (e) {
        /* 拦截器已 toast */
        it.status = 'error'
        it.pct = 0
      }
    }
  } finally {
    running = false
    if (!finishedNotified && items.value.length) {
      finishedNotified = true
      emit('success', items.value.map(({ name, status, chunkCount }) => ({ name, status, chunkCount })))
    }
  }
}
</script>

<template>
  <a-modal
    v-model:open="visible"
    title="上传文档"
    :width="560"
    :mask-closable="false"
    :keyboard="!uploading"
    :closable="!uploading"
  >
    <div
      class="dropzone"
      :class="{ over: dragOver }"
      @click="pick"
      @dragover.prevent="dragOver = true"
      @dragleave.prevent="dragOver = false"
      @drop.prevent="onDrop"
    >
      <div class="dz-ico"><Icon name="upload" :size="22" /></div>
      <div style="font-weight: 600; font-size: 14px; margin-bottom: 4px">点击或拖拽文件到此处</div>
      <div class="muted" style="font-size: 12.5px">支持 txt / md / pdf / docx · 单文件 ≤ 10MB · 可多选</div>
    </div>
    <input
      ref="fileInput"
      type="file"
      multiple
      accept=".txt,.md,.markdown,.pdf,.docx"
      style="display: none"
      @change="onFileChange"
    />

    <div v-if="items.length">
      <div v-for="it in items" :key="it.key" class="up-item">
        <div class="fi" :class="{ ok: it.status === 'done' }">
          <Icon :name="it.status === 'done' ? 'check' : it.status === 'error' ? 'x' : 'file'" :size="16" />
        </div>
        <div style="flex: 1; min-width: 0">
          <div style="display: flex; align-items: center; gap: 8px">
            <span class="up-name">{{ it.name }}</span>
            <span class="up-size" style="flex-shrink: 0">{{ it.sizeText }}</span>
          </div>
          <div v-if="it.status !== 'error'" class="up-progress" :class="{ done: it.status === 'done' }">
            <i :style="{ width: it.pct + '%' }"></i>
          </div>
        </div>
        <span class="up-state" :class="it.status">
          <template v-if="it.status === 'uploading'">{{ it.pct >= 99 ? '解析入库中…' : it.pct + '%' }}</template>
          <template v-else-if="it.status === 'done'">已完成 · {{ it.chunkCount }} 分块</template>
          <template v-else-if="it.status === 'error'">上传失败</template>
          <template v-else>等待中</template>
        </span>
      </div>
    </div>

    <template #footer>
      <div class="modal-foot" style="padding: 0; border: none">
        <span class="muted" style="margin-right: auto; font-size: 12px">上传后自动解析分块并进入检索索引</span>
        <button class="btn" :disabled="uploading" @click="visible = false">关闭</button>
        <button class="btn primary" :disabled="uploading" @click="pick">
          {{ uploading ? '上传中…' : '选择文件' }}
        </button>
      </div>
    </template>
  </a-modal>
</template>

<style scoped>
.up-state.error {
  color: var(--danger);
}
.up-state.done {
  color: var(--success);
  font-weight: 600;
}
</style>
