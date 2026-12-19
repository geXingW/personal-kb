<script setup>
/* 检索相关度圆环：score 0-100；>=60 主色 p500，否则 p400 */
import { computed } from 'vue'

const props = defineProps({
  score: { type: [Number, String], default: 0 }
})

const R = 17
const C = 2 * Math.PI * R
const clamped = computed(() => Math.max(0, Math.min(100, Number(props.score) || 0)))
const dasharray = computed(() => ((C * clamped.value) / 100).toFixed(1) + ' ' + C.toFixed(1))
const stroke = computed(() => (clamped.value >= 60 ? 'var(--p500)' : 'var(--p400)'))
</script>

<template>
  <div class="score-ring">
    <svg width="42" height="42">
      <circle cx="21" cy="21" :r="R" fill="none" stroke="var(--line)" stroke-width="4" />
      <circle
        cx="21"
        cy="21"
        :r="R"
        fill="none"
        :stroke="stroke"
        stroke-width="4"
        stroke-linecap="round"
        :stroke-dasharray="dasharray"
      />
    </svg>
    <span class="num">{{ Math.round(clamped) }}</span>
  </div>
</template>
