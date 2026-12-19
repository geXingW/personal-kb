<script setup>
/* 三列元信息网格：items=[{label, value}] */
defineProps({
  items: { type: Array, default: () => [] }
})
</script>

<template>
  <div class="meta-grid">
    <div v-for="(it, i) in items" :key="i" class="meta-cell">
      <span>{{ it.label }}</span>
      <b>{{ it.value }}</b>
    </div>
  </div>
</template>
