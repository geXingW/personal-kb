import client from './client'

/** POST /search 混合检索 -> {query, scope, search_mode, took_ms, total, items} */
export function searchKnowledge({ query, scope, top_k = 20 }) {
  return client.post('/search', { query, scope, top_k }).then((r) => r.data)
}
