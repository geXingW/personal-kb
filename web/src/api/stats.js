import client from './client'

/** GET /stats/me -> 个人统计 */
export function getMyStats() {
  return client.get('/stats/me').then((r) => r.data)
}

/** GET /stats/dashboard?days= -> 全局看板（params 透传，如 {days: 30}） */
export function getDashboard(params = {}) {
  return client.get('/stats/dashboard', { params }).then((r) => r.data)
}

/** GET /stats/hot-queries?limit=&days= -> 热门检索词 */
export function getHotQueries(params = {}) {
  return client.get('/stats/hot-queries', { params }).then((r) => r.data)
}
