import client from './client'

/** GET /keys -> {items:[{id,name,key_prefix,created_at,last_used_at,revoked_at}]} */
export function listKeys() {
  return client.get('/keys').then((r) => r.data)
}

/** POST /keys -> 201 {...同上, key:「kb_sk_… 明文仅一次」} */
export function createKey(name) {
  return client.post('/keys', { name }).then((r) => r.data)
}

/** DELETE /keys/{id} */
export function revokeKey(id) {
  return client.delete(`/keys/${id}`).then((r) => r.data)
}
