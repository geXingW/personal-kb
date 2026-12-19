import client from './client'

/** GET /growth/me -> 成长体系（等级/知识分/勋章墙等，契约由后端阶段B定义） */
export function getGrowth() {
  return client.get('/growth/me').then((r) => r.data)
}
