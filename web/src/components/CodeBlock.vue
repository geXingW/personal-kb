<script setup>
/* 深底代码块 + 右上复制按钮（复制成功 2s 内变绿） */
import { onBeforeUnmount, ref } from 'vue'
import { copyText } from '../utils/format'
import Icon from './Icon.vue'

const props = defineProps({
  code: { type: String, default: '' },
  lang: { type: String, default: '' }
})

const copied = ref(false)
let timer = null

async function copy() {
  const ok = await copyText(props.code)
  if (ok) {
    copied.value = true
    clearTimeout(timer)
    timer = setTimeout(() => (copied.value = false), 2000)
  }
}

onBeforeUnmount(() => clearTimeout(timer))
</script>

<template>
  <div class="codebox-wrap">
    <button class="cb-copy" :class="{ done: copied }" @click="copy">
      <Icon :name="copied ? 'check' : 'copy'" :size="12" />
      <span>{{ copied ? '已复制' : '复制' }}</span>
    </button>
    <div class="md">
      <div class="codeblock">
        <code>{{ code }}</code>
      </div>
    </div>
  </div>
</template>
