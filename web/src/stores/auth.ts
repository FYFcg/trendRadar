import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { authApi, userApi, type UserMe } from '@/api'

const TOKEN_KEY = 'access_token'
const USER_KEY = 'auth_user'

export const useAuthStore = defineStore('auth', () => {
  const token = ref<string | null>(localStorage.getItem(TOKEN_KEY))
  const user = ref<UserMe | null>(safeParse(localStorage.getItem(USER_KEY)))

  const isAuthenticated = computed(() => !!token.value)
  const isMockMode = computed(() => !token.value && !!user.value)

  function setToken(t: string | null) {
    token.value = t
    if (t) localStorage.setItem(TOKEN_KEY, t)
    else localStorage.removeItem(TOKEN_KEY)
  }

  function setUser(u: UserMe | null) {
    user.value = u
    if (u) localStorage.setItem(USER_KEY, JSON.stringify(u))
    else localStorage.removeItem(USER_KEY)
  }

  async function login(email: string, password: string) {
    const r = await authApi.login({ email, password })
    setToken(r.access_token)
    // 拉取自己信息
    try {
      const me = await userApi.me()
      setUser(me)
    } catch {
      // me 失败时仍然算登录成功，只是不缓存 user
    }
    return r
  }

  async function register(email: string, password: string, display_name?: string) {
    const r = await authApi.register({ email, password, display_name })
    // 注册成功不自动登录，让用户主动登录（也可以直接 login）
    return r
  }

  async function fetchMe() {
    if (!token.value && !user.value) {
      // 完全无身份：尝试拿一次 mock me（开发态后端会 fallback）
      try {
        const me = await userApi.me()
        setUser(me)
      } catch {
        /* 忽略 */
      }
      return user.value
    }
    try {
      const me = await userApi.me()
      setUser(me)
      return me
    } catch (e: any) {
      if (e?.status === 401) logout()
      return null
    }
  }

  async function logout() {
    try {
      await authApi.logout()
    } catch {
      /* 静默 */
    }
    setToken(null)
    setUser(null)
  }

  return {
    token,
    user,
    isAuthenticated,
    isMockMode,
    login,
    register,
    fetchMe,
    logout,
    setToken,
    setUser,
  }
})

function safeParse(s: string | null): UserMe | null {
  if (!s) return null
  try {
    return JSON.parse(s) as UserMe
  } catch {
    return null
  }
}