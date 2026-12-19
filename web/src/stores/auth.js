import { defineStore } from 'pinia'

function readUser() {
  try {
    const raw = localStorage.getItem('kb_user')
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}

export const useAuthStore = defineStore('auth', {
  state: () => ({
    token: localStorage.getItem('kb_token') || '',
    user: readUser()
  }),
  getters: {
    displayName: (state) => state.user?.display_name || state.user?.username || ''
  },
  actions: {
    setAuth(token, user) {
      this.token = token || ''
      this.user = user || null
      if (this.token) localStorage.setItem('kb_token', this.token)
      else localStorage.removeItem('kb_token')
      if (this.user) localStorage.setItem('kb_user', JSON.stringify(this.user))
      else localStorage.removeItem('kb_user')
    },
    logout() {
      this.token = ''
      this.user = null
      localStorage.removeItem('kb_token')
      localStorage.removeItem('kb_user')
    }
  }
})
