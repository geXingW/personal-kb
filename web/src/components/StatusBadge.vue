<script setup>
/* 贡献状态徽章：contributed→green 已贡献 / 私有→gray */
import Icon from './Icon.vue'

defineProps({
  contributed: { type: Boolean, default: false }
})
</script>

<template>
  <span v-if="contributed" class="badge green"><Icon name="check" :size="11" />已贡献</span>
  <span v-else class="badge gray">私有</span>
</template>
