<script setup>
/* 文档卡片（团队共享库等网格）：标题 2 行 / 摘要 2 行 / meta（来源 + 前 2 个标签）/ foot（作者 + 相对时间 + 点赞） */
import { computed } from 'vue'
import { firstPara, relativeTime, stripMd } from '../utils/format'
import SourceBadge from './SourceBadge.vue'
import TagChip from './TagChip.vue'
import LikePill from './LikePill.vue'

const props = defineProps({
  doc: { type: Object, required: true } // /api/documents 条目
})
defineEmits(['click'])

/* 摘要：接口的 summary 是正文前 120 字的原文（带 Markdown 标记），两条来源统一经 stripMd 净化后再展示 */
const summary = computed(() => {
  const d = props.doc
  return stripMd(d.summary || (d.content ? firstPara(d.content) : ''))
})

const tags = computed(() => (props.doc.tags || []).slice(0, 2))

/* 作者头像渐变色（g2-g5 按姓名哈希稳定取色） */
const GRADS = ['g2', 'g3', 'g4', 'g5']
const avatarGrad = computed(() => {
  const n = String(props.doc.owner_name || '')
  if (!n) return ''
  return GRADS[[...n].reduce((a, c) => a + c.charCodeAt(0), 0) % GRADS.length]
})
const initial = computed(() => [...(props.doc.owner_name || '')][0] || '?')
const timeText = computed(() => relativeTime(props.doc.updated_at || props.doc.created_at))
</script>

<template>
  <div class="card hoverable doc-card" @click="$emit('click', doc)">
    <div class="dc-title">{{ doc.title }}</div>
    <div class="dc-body">{{ summary }}</div>
    <div class="dc-meta">
      <SourceBadge :source="doc.source" />
      <TagChip v-for="t in tags" :key="t" :tag="t" />
    </div>
    <div class="dc-foot">
      <div class="dc-owner">
        <div v-if="doc.owner_name" class="avatar sm" :class="avatarGrad">{{ initial }}</div>
        <span>{{ doc.owner_name || '—' }} · {{ timeText }}</span>
      </div>
      <LikePill :doc="doc" />
    </div>
  </div>
</template>
