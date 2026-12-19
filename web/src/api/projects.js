import client from './client'

/** POST /projects {"name","description"?} -> 201 item={id,name,description,owner_id,owner_name,is_owner,member_count,doc_count,created_at} */
export function createProject({ name, description }) {
  return client.post('/projects', { name, description }).then((r) => r.data)
}

/** GET /projects -> {items:[item...],total}（我创建与我加入的项目） */
export function listProjects() {
  return client.get('/projects').then((r) => r.data)
}

/** GET /projects/{id} -> {id,name,description,owner_id,owner_name,is_owner,created_at,doc_count,members:[{user_id,username,display_name,post,is_owner,joined_at}]} */
export function getProject(id) {
  return client.get(`/projects/${id}`).then((r) => r.data)
}

/** PUT /projects/{id} {"name"?,"description"?} -> 200 item */
export function updateProject(id, { name, description }) {
  return client.put(`/projects/${id}`, { name, description }).then((r) => r.data)
}

/** DELETE /projects/{id} -> 204（解散） */
export function dissolveProject(id) {
  return client.delete(`/projects/${id}`).then((r) => r.data)
}

/** POST /projects/{id}/members {"usernames":[...]} -> 200 {added:n} */
export function addProjectMembers(id, usernames) {
  return client.post(`/projects/${id}/members`, { usernames }).then((r) => r.data)
}

/** DELETE /projects/{id}/members/me -> 204（退出项目） */
export function leaveProject(id) {
  return client.delete(`/projects/${id}/members/me`).then((r) => r.data)
}

/** DELETE /projects/{id}/members/{user_id} -> 204（移除成员，仅项目 owner） */
export function removeProjectMember(id, userId) {
  return client.delete(`/projects/${id}/members/${userId}`).then((r) => r.data)
}

/** GET /projects/{id}/documents -> {items:[doc...],total} */
export function listProjectDocuments(id) {
  return client.get(`/projects/${id}/documents`).then((r) => r.data)
}
