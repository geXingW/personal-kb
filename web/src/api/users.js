import client from './client'

/** GET /users/search?keyword=&limit=20 -> {items:[{username,display_name,post}],total}（post 可 null） */
export function searchUsers(keyword, limit = 20) {
  return client.get('/users/search', { params: { keyword, limit } }).then((r) => r.data)
}
