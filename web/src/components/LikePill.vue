<script setup>
/* 点赞胶囊：内部走 useLike 乐观更新；点击自带 stopPropagation，可安全嵌在可点击卡片内 */
import { useLike } from '../composables/useLike'
import Icon from './Icon.vue'

const props = defineProps({
  doc: { type: Object, required: true } // /api/documents 条目：含 id / liked_by_me / like_count
})

const { toggle, liked, count, loading } = useLike(() => props.doc)
</script>

<template>
  <button
    class="like-pill"
    :class="{ liked, acting: loading }"
    :title="liked ? '取消点赞' : '点赞'"
    @click.stop="toggle"
  >
    <Icon name="thumbs" :size="13" />{{ count }}
  </button>
</template>

<style scoped>
.like-pill.acting {
  opacity: 0.6;
  cursor: not-allowed;
}
</style>
