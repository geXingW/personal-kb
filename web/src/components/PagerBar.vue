<script setup>
/* 分页条：左侧「共 X 条」，右侧 antdv 小号分页（不展示每页条数切换） */
import { computed } from 'vue'

const props = defineProps({
  total: { type: Number, default: 0 },
  current: { type: Number, default: 1 },
  pageSize: { type: Number, default: 10 }
})
const emit = defineEmits(['update:current', 'change'])

const inner = computed({
  get: () => props.current,
  set: (p) => {
    emit('update:current', p)
    emit('change', p)
  }
})
</script>

<template>
  <div class="pager">
    <span>共 {{ total }} 条</span>
    <a-pagination
      v-model:current="inner"
      size="small"
      :total="total"
      :page-size="pageSize"
      :show-size-changer="false"
      :hide-on-single-page="false"
    />
  </div>
</template>
