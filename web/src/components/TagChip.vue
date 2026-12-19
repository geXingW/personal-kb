<script setup>
/* 标签 chip：.tag.chip；未选中时按 TAG_COLORS（品牌绿/语义色系）循环着色，选中 .on 走品牌色 */
import { computed } from 'vue'
import { tagColor } from '../utils/format'

const props = defineProps({
  tag: { type: String, required: true },
  on: { type: Boolean, default: false } // 选中态（筛选场景）
})
defineEmits(['click'])

const color = computed(() => tagColor(props.tag))
const chipStyle = computed(() =>
  props.on
    ? undefined
    : { color: color.value, background: color.value + '14', borderColor: color.value + '30' }
)
</script>

<template>
  <span class="tag chip" :class="{ on }" :style="chipStyle" @click="$emit('click', tag)">{{ tag }}</span>
</template>
