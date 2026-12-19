<script setup>
/* 空态：图标 + 标题 + 描述 + 可选操作按钮 */
import Icon from './Icon.vue'

defineProps({
  icon: { type: String, default: 'doc' },
  title: { type: String, required: true },
  desc: { type: String, default: '' },
  actionText: { type: String, default: '' }
})
defineEmits(['action'])
</script>

<template>
  <div class="empty">
    <div class="em-ico"><Icon :name="icon" :size="30" /></div>
    <h5>{{ title }}</h5>
    <p v-if="desc">{{ desc }}</p>
    <button v-if="actionText" class="btn" @click="$emit('action')">{{ actionText }}</button>
  </div>
</template>
