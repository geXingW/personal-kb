<script setup>
/* 等级小徽标：L{n}，title 显示等级名 */
defineProps({
  level: { type: Object, default: null } // { no, name }
})
</script>

<template>
  <span v-if="level" class="lv-chip" :title="level.name || ''">L{{ level.no }}</span>
</template>
