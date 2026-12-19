import { createRouter, createWebHistory } from 'vue-router'

const routes = [
  {
    path: '/login',
    name: 'login',
    component: () => import('./views/LoginView.vue'),
    meta: { layout: 'blank', title: '登录' }
  },
  {
    path: '/search',
    name: 'search',
    component: () => import('./views/SearchView.vue'),
    meta: { title: '智能检索', crumb: 'Smart Search' }
  },
  {
    path: '/mykb',
    name: 'mykb',
    component: () => import('./views/MyKbView.vue'),
    meta: { title: '我的知识库', crumb: 'My Knowledge Base' }
  },
  {
    path: '/team',
    name: 'team',
    component: () => import('./views/TeamView.vue'),
    meta: { title: '团队共享库', crumb: 'Team Library' }
  },
  {
    path: '/projects',
    name: 'projects',
    component: () => import('./views/ProjectsView.vue'),
    meta: { title: '项目协作', crumb: 'Projects' }
  },
  {
    path: '/stats',
    name: 'stats',
    component: () => import('./views/StatsView.vue'),
    meta: { title: '数据统计', crumb: 'My Statistics' }
  },
  {
    path: '/board',
    name: 'board',
    component: () => import('./views/BoardView.vue'),
    meta: { title: '全局看板', crumb: 'Team Dashboard' }
  },
  {
    path: '/me',
    name: 'me',
    component: () => import('./views/MeView.vue'),
    meta: { title: '个人中心', crumb: 'Profile' }
  },
  {
    path: '/growth',
    name: 'growth',
    component: () => import('./views/GrowthView.vue'),
    meta: { title: '成长体系', crumb: 'Growth System' }
  },
  {
    path: '/editor/new',
    name: 'editor-new',
    component: () => import('./views/EditorView.vue'),
    meta: { title: '新建文档', crumb: 'New Document' }
  },
  {
    path: '/editor/:id',
    name: 'editor',
    component: () => import('./views/EditorView.vue'),
    meta: { title: '编辑文档', crumb: 'Edit Document' }
  },
  {
    path: '/:pathMatch(.*)*',
    name: 'not-found',
    component: () => import('./views/NotFoundView.vue'),
    meta: { title: '页面不存在', crumb: 'Not Found' }
  },
  { path: '/', redirect: '/search' },
]

const router = createRouter({
  history: createWebHistory(),
  routes
})

router.beforeEach((to) => {
  const token = localStorage.getItem('kb_token')
  if (!token && to.path !== '/login') return '/login'
  if (token && to.path === '/login') return '/search'
  document.title = to.meta?.title ? `${to.meta.title} · PersonalKB` : 'PersonalKB 个人知识库'
})

export default router
