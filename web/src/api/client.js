import axios from 'axios'
import { message } from 'ant-design-vue'

const client = axios.create({ baseURL: '/api' })

client.interceptors.request.use((config) => {
  const token = localStorage.getItem('kb_token')
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

client.interceptors.response.use(
  (res) => res,
  (err) => {
    const detail = err.response?.data?.detail
    let msg
    if (detail && typeof detail === 'object' && detail.message) msg = detail.message
    else if (typeof detail === 'string' && detail) msg = detail
    if (err.response?.status !== 401) message.error(msg || '请求失败')
    if (err.response?.status === 401) {
      localStorage.removeItem('kb_token')
      localStorage.removeItem('kb_user')
      if (window.location.pathname !== '/login') window.location.href = '/login'
    }
    return Promise.reject(err)
  }
)

export default client
