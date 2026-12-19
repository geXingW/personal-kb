/* 点赞逻辑复用：乐观更新 + 失败回滚 + message.error
   source 支持：doc 对象 / () => doc 取值函数 / ref(doc)
   返回 { toggle, liked, count, loading }；同时把状态写回 doc 对象，父级列表刷新前保持一致 */
import { ref, unref, watch } from 'vue'
import { message } from 'ant-design-vue'
import { likeDocument, unlikeDocument } from '../api/documents'

export function useLike(source) {
  const getDoc = () => (typeof source === 'function' ? source() : unref(source))

  const liked = ref(false)
  const count = ref(0)
  const loading = ref(false)

  /* doc 引用变化时同步（请求进行中不回写，避免覆盖乐观态） */
  watch(
    () => getDoc(),
    (d) => {
      if (loading.value) return
      liked.value = !!(d && d.liked_by_me)
      count.value = Number((d && d.like_count) ?? 0)
    },
    { immediate: true }
  )

  function apply(d, l, c) {
    liked.value = l
    count.value = c
    if (d) {
      d.liked_by_me = l
      d.like_count = c
    }
  }

  async function toggle() {
    const d = getDoc()
    if (!d || loading.value) return
    loading.value = true
    const prevLiked = !!d.liked_by_me
    const prevCount = Number(d.like_count ?? 0)
    apply(d, !prevLiked, Math.max(0, prevCount + (prevLiked ? -1 : 1)))
    try {
      const res = prevLiked ? await unlikeDocument(d.id) : await likeDocument(d.id)
      apply(d, !!(res && res.liked), res && typeof res.like_count === 'number' ? res.like_count : count.value)
    } catch (e) {
      /* 拦截器已 toast 具体错误；此处回滚并提示 */
      apply(d, prevLiked, prevCount)
      message.error('点赞操作失败，已恢复')
    } finally {
      loading.value = false
    }
  }

  return { toggle, liked, count, loading }
}
