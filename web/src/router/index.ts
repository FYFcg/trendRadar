import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/auth/Login.vue'),
    meta: { requiresAuth: false, layout: 'auth' },
  },
  {
    path: '/register',
    name: 'register',
    component: () => import('@/views/auth/Register.vue'),
    meta: { requiresAuth: false, layout: 'auth' },
  },
  {
    path: '/',
    component: () => import('@/layouts/DefaultLayout.vue'),
    redirect: { name: 'dashboard' },
    meta: { requiresAuth: true },
    children: [
      {
        path: 'dashboard',
        name: 'dashboard',
        component: () => import('@/views/Dashboard.vue'),
        meta: { title: '仪表盘' },
      },
      {
        path: 'reports',
        name: 'reports',
        component: () => import('@/views/Reports.vue'),
        meta: { title: '报告中心' },
      },
      {
        path: 'reports/:id',
        name: 'report-detail',
        component: () => import('@/views/ReportDetail.vue'),
        meta: { title: '报告详情' },
      },
      {
        path: 'preferences',
        name: 'preferences',
        component: () => import('@/views/Preferences.vue'),
        meta: { title: '配置中心' },
      },
      {
        path: 'system',
        name: 'system',
        component: () => import('@/views/System.vue'),
        meta: { title: '系统状态' },
      },
    ],
  },
  {
    path: '/:pathMatch(.*)*',
    name: 'not-found',
    component: () => import('@/views/NotFound.vue'),
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

router.beforeEach((to) => {
  const title = (to.meta?.title as string) || 'SafeRadar'
  document.title = `${title} · SafeRadar`

  // 软守卫：访问需要鉴权的页面但既无 token 也无 mock user → 跳登录页
  // 后端 AUTH_REQUIRED=false 时其实可以直接通过，这里仍提供 UI 入口
  const requiresAuth = to.matched.some((r) => r.meta?.requiresAuth === true)
  if (requiresAuth) {
    const auth = useAuthStore()
    const authRequired = (import.meta.env.VITE_AUTH_REQUIRED || '') === 'true'
    if (authRequired && !auth.isAuthenticated) {
      return { name: 'login', query: { redirect: to.fullPath } }
    }
  }
})

export default router