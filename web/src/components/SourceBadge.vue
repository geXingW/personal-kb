<script setup>
/* 来源徽章（v2 配色走 base.css badge 语义类）：
   manual→brand 手动录入 / upload→blue 文件上传 / agent→purple Agent 写入 */
import { computed } from 'vue'
import { srcLabel } from '../utils/format'
import Icon from './Icon.vue'

const props = defineProps({
  source: { type: String, default: '' }
})

/* manual 用品牌圆点，upload/agent 用小图标（对齐原型 scr-mykb 表格） */
const CONF = {
  manual: { cls: 'brand', ico: null },
  upload: { cls: 'blue', ico: 'upload' },
  agent: { cls: 'purple', ico: 'zap' }
}
const conf = computed(() => CONF[props.source] || { cls: 'gray', ico: null })
const label = computed(() => srcLabel[props.source] || props.source || '—')
</script>

<template>
  <span class="badge" :class="conf.cls">
    <span v-if="source === 'manual'" class="dot" style="background: var(--p500)"></span>
    <Icon v-else-if="conf.ico" :name="conf.ico" :size="11" />
    {{ label }}
  </span>
</template>
