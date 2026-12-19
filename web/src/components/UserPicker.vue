<script setup>
/* 成员选择器（v2 antdv 实现）：a-select multiple + label-in-value + 远程搜索。
   - 300ms 防抖调 /users/search，空关键字不发请求
   - 对外 v-model 仍为 usernames 数组（内部维护 username→label 缓存，避免 options 更新后选中项丢标签） */
import { onBeforeUnmount, ref, watch } from 'vue'
import { searchUsers } from '../api/users'

const props = defineProps({
  modelValue: { type: Array, default: () => [] },
  placeholder: { type: String, default: '输入姓名 / 用户名搜索成员' }
})
const emit = defineEmits(['update:modelValue'])

const options = ref([]) // [{ value: username, label: '姓名（用户名）· 岗位' }]
const loading = ref(false)
const inner = ref([]) // label-in-value：[{ value: username, label }]
const labelCache = new Map()

function optionLabel(u) {
  const name = u.display_name || u.username
  return `${name}（${u.username}）· ${u.post || '—'}`
}

/* 外部 -> 内部（仅在外部值实际变化时同步，避免回环） */
watch(
  () => props.modelValue,
  (v) => {
    const arr = Array.isArray(v) ? v : []
    const cur = inner.value.map((x) => x.value)
    if (arr.join('\u0000') === cur.join('\u0000')) return
    inner.value = arr.map((u) => ({ value: u, label: labelCache.get(u) || u }))
  },
  { immediate: true }
)

/* 内部 -> 外部 */
watch(inner, (v) => {
  const arr = (v || []).map((x) => x.value)
  const cur = Array.isArray(props.modelValue) ? props.modelValue : []
  if (arr.join('\u0000') !== cur.join('\u0000')) emit('update:modelValue', arr)
})

let timer = null
onBeforeUnmount(() => clearTimeout(timer))

function onSearch(kw) {
  clearTimeout(timer)
  const keyword = String(kw || '').trim()
  if (!keyword) {
    loading.value = false
    return
  }
  loading.value = true
  timer = setTimeout(async () => {
    try {
      const data = await searchUsers(keyword)
      const items = data?.items || []
      items.forEach((u) => labelCache.set(u.username, optionLabel(u)))
      options.value = items.map((u) => ({ value: u.username, label: optionLabel(u) }))
    } catch (e) {
      /* 已 toast */
      options.value = []
    } finally {
      loading.value = false
    }
  }, 300)
}
</script>

<template>
  <a-select
    v-model:value="inner"
    mode="multiple"
    label-in-value
    show-search
    allow-clear
    :filter-option="false"
    :options="options"
    :loading="loading"
    :placeholder="placeholder"
    style="width: 100%"
    @search="onSearch"
  />
</template>
