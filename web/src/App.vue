<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { theme } from 'ant-design-vue'
import zhCN from 'ant-design-vue/es/locale/zh_CN'
import dayjs from 'dayjs'
import 'dayjs/locale/zh-cn'
import { useAuthStore } from './stores/auth'
import Icon from './components/Icon.vue'
import logoUrl from './assets/kb-logo.png'

dayjs.locale('zh-cn')

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const isBlank = computed(() => route.meta?.layout === 'blank')
const pageTitle = computed(() => route.meta?.title || 'PersonalKB')
const pageCrumb = computed(() => route.meta?.crumb || '')

/* 分组导航（原型 v2：发现/知识/数据/账户；成长体系入口在个人中心） */
const navGroups = [
  { sec: '发现', items: [{ path: '/search', label: '智能检索', icon: 'search' }] },
  {
    sec: '知识',
    items: [
      { path: '/mykb', label: '我的知识库', icon: 'book' },
      { path: '/team', label: '团队共享库', icon: 'users' },
      { path: '/projects', label: '项目协作', icon: 'folder' }
    ]
  },
  {
    sec: '数据',
    items: [
      { path: '/stats', label: '数据统计', icon: 'chart' },
      { path: '/board', label: '全局看板', icon: 'grid' }
    ]
  },
  { sec: '账户', items: [{ path: '/me', label: '个人中心', icon: 'user' }] }
]

function isActive(n) {
  return route.path === n.path || route.path.startsWith(n.path + '/')
}

const avatarChar = computed(() => [...(auth.displayName || '')][0] || '用')
const userPost = computed(() => auth.user?.post || '未设置岗位')

/* ≤960px 侧边栏抽屉化 */
const isNarrow = ref(false)
const drawerOpen = ref(false)

function checkNarrow() {
  isNarrow.value = window.innerWidth <= 960
}
onMounted(() => {
  checkNarrow()
  window.addEventListener('resize', checkNarrow)
})
onUnmounted(() => {
  window.removeEventListener('resize', checkNarrow)
})

/* Ctrl+K 全局快捷检索 */
function onKeydown(e) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault()
    router.push('/search')
  }
}
onMounted(() => window.addEventListener('keydown', onKeydown))
onUnmounted(() => window.removeEventListener('keydown', onKeydown))

function handleLogout() {
  auth.logout()
  router.push('/login')
}

/* antd 主题：主色与 styles/tokens.css 的 --brand-primary 保持一致 */
const themeConfig = {
  algorithm: theme.defaultAlgorithm,
  token: {
    colorPrimary: '#4C8130',
    colorLink: '#4C8130',
    borderRadius: 8,
    fontFamily: "system-ui, -apple-system, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif"
  }
}
</script>

<template>
  <a-config-provider :locale="zhCN" :theme="themeConfig">
    <a-app>
      <router-view v-if="isBlank" />
      <div v-else class="app">
        <aside v-if="!isNarrow" class="sidebar">
          <div class="logo">
            <div class="logo-plate"><img :src="logoUrl" alt="PersonalKB"></div>
            <div><b>PersonalKB</b><span>个人知识库</span></div>
          </div>
          <nav class="nav">
            <template v-for="g in navGroups" :key="g.sec">
              <div class="nav-sec">{{ g.sec }}</div>
              <router-link
                v-for="n in g.items"
                :key="n.path"
                :to="n.path"
                class="nav-item"
                :class="{ active: isActive(n) }"
              >
                <Icon :name="n.icon" /><span>{{ n.label }}</span>
              </router-link>
            </template>
          </nav>
          <div class="side-foot">v1.0</div>
        </aside>

        <a-drawer
          v-model:open="drawerOpen"
          placement="left"
          :closable="false"
          :width="224"
          :styles="{ body: { padding: 0, background: 'var(--sidebar)' } }"
        >
          <nav class="nav" style="padding-top: 14px">
            <template v-for="g in navGroups" :key="g.sec">
              <div class="nav-sec">{{ g.sec }}</div>
              <router-link
                v-for="n in g.items"
                :key="n.path"
                :to="n.path"
                class="nav-item"
                :class="{ active: isActive(n) }"
                @click="drawerOpen = false"
              >
                <Icon :name="n.icon" /><span>{{ n.label }}</span>
              </router-link>
            </template>
          </nav>
        </a-drawer>

        <div class="main">
          <header class="topbar">
            <button v-if="isNarrow" class="icon-btn" @click="drawerOpen = true">
              <Icon name="menu" :size="18" />
            </button>
            <div>
              <h2>{{ pageTitle }}</h2>
              <div class="crumb">{{ pageCrumb }}</div>
            </div>
            <div class="tb-spacer"></div>
            <button class="tb-kbd" @click="router.push('/search')">
              <Icon name="search" :size="14" />检索<span>Ctrl</span><kbd>K</kbd>
            </button>
            <a-dropdown placement="bottomRight">
              <div class="user-zone">
                <div class="avatar">{{ avatarChar }}</div>
                <div class="user-meta">
                  <b>{{ auth.displayName }}</b>
                  <span>{{ userPost }}</span>
                </div>
                <Icon name="chevron-d" :size="13" style="color: var(--faint)" />
              </div>
              <template #overlay>
                <a-menu>
                  <a-menu-item key="me" @click="router.push('/me')">
                    <Icon name="user" :size="14" style="margin-right: 6px" />个人中心
                  </a-menu-item>
                  <a-menu-item key="growth" @click="router.push('/growth')">
                    <Icon name="sprout" :size="14" style="margin-right: 6px" />成长体系
                  </a-menu-item>
                  <a-menu-divider />
                  <a-menu-item key="logout" @click="handleLogout">
                    <Icon name="logout" :size="14" style="margin-right: 6px" />退出登录
                  </a-menu-item>
                </a-menu>
              </template>
            </a-dropdown>
          </header>
          <main class="content">
            <router-view v-slot="{ Component }">
              <transition name="fade" mode="out-in">
                <component :is="Component" />
              </transition>
            </router-view>
          </main>
        </div>
      </div>
    </a-app>
  </a-config-provider>
</template>
