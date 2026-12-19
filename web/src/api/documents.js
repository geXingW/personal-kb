import client from './client'

/** GET /documents?scope=&keyword=&tag=&source=&project_id=&page=&size= -> {items, total, page, size}（project_id 为项目文档筛选） */
export function listDocuments(params) {
  return client.get('/documents', { params }).then((r) => r.data)
}

/** GET /documents/{id} -> docOut（含 content） */
export function getDocument(id) {
  return client.get(`/documents/${id}`).then((r) => r.data)
}

/** POST /documents -> 201 docOut */
export function createDocument({ title, content, content_type, tags }) {
  return client.post('/documents', { title, content, content_type, tags }).then((r) => r.data)
}

/** PUT /documents/{id} -> docOut */
export function updateDocument(id, { title, content, tags }) {
  return client.put(`/documents/${id}`, { title, content, tags }).then((r) => r.data)
}

/** DELETE /documents/{id} -> {ok, id} */
export function deleteDocument(id) {
  return client.delete(`/documents/${id}`).then((r) => r.data)
}

/** POST /documents/{id}/contribute -> 201 {doc_id, shared_at} */
export function contributeDocument(id) {
  return client.post(`/documents/${id}/contribute`).then((r) => r.data)
}

/** DELETE /documents/{id}/contribute -> {ok, doc_id, shared_at} */
export function revokeContribution(id) {
  return client.delete(`/documents/${id}/contribute`).then((r) => r.data)
}

/** POST /documents/upload（FormData 字段名 file）-> docOut；onUploadProgress 可选（axios 进度回调，取 e.loaded/e.total） */
export function uploadDocument(file, onUploadProgress) {
  const fd = new FormData()
  fd.append('file', file)
  return client
    .post('/documents/upload', fd, {
      headers: { 'Content-Type': 'multipart/form-data' },
      ...(onUploadProgress ? { onUploadProgress } : {})
    })
    .then((r) => r.data)
}

/** POST /documents/{id}/like -> {liked:true, like_count}（幂等） */
export function likeDocument(id) {
  return client.post(`/documents/${id}/like`).then((r) => r.data)
}

/** DELETE /documents/{id}/like -> {liked:false, like_count}（幂等） */
export function unlikeDocument(id) {
  return client.delete(`/documents/${id}/like`).then((r) => r.data)
}

/** POST /documents/{id}/shares {"project_id":int} -> 分享文档到项目 */
export function shareDocument(id, projectId) {
  return client.post(`/documents/${id}/shares`, { project_id: projectId }).then((r) => r.data)
}

/** DELETE /documents/{id}/shares/{project_id} -> 204（取消项目分享） */
export function unshareDocument(id, projectId) {
  return client.delete(`/documents/${id}/shares/${projectId}`).then((r) => r.data)
}
